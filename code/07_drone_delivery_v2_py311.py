# -*- coding: utf-8 -*-
r"""
07 无人机兜底配送分析 v2

功能：
1. 读取第五步 demand_access_class_v2，提取 III 类地面无路径需求点；
2. 读取第四步 selected_hubs_k3，作为无人机起飞点；
3. 可选加入主仓库作为无人机起飞点；
4. 计算起飞点到 III 类需求点的直线距离、飞行时间、往返架次时间；
5. 按航程和续航判断无人机可达性；
6. 为每个 III 类点分配最近 / 最快无人机起飞点；
7. 输出 shapefile、Excel 表格和 PPT 用 PNG 图片。

运行环境：
Python 3.11 / geo311

运行方式：
C:\pyenvs\geo311\Scripts\activate
python C:\Users\sunsh\Desktop\07_drone_delivery_v2_py311.py
"""

from pathlib import Path
import math
import warnings

import numpy as np
import pandas as pd
import geopandas as gpd
import matplotlib.pyplot as plt
from shapely.geometry import LineString, Point

warnings.filterwarnings("ignore")


# =========================================================
# 0. 路径参数
# =========================================================

BASE_DIR = Path(r"C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\4")

# 第五步输出：全部需求点分类结果
DEMAND_ACCESS = (
    BASE_DIR
    / "05_od_classify_outputs_v2"
    / "od_classify_v2.gdb"
)

DEMAND_ACCESS_LAYER = "demand_access_class_v2"

# 如果 geopandas 不能直接读取 GDB，可使用下面这个 shp 备用路径
DEMAND_ACCESS_SHP_FALLBACK = (
    BASE_DIR
    / "06_service_route_outputs_v2"
    / "ppt_exports"
    / "shp"
    / "demand_access_class_v2.shp"
)

# 第四步输出：K=3 分发点
SELECTED_HUBS = (
    BASE_DIR
    / "04_location_allocation_outputs_v2"
    / "location_allocation_v2.gdb"
)

SELECTED_HUBS_LAYER = "selected_hubs_k3"

SELECTED_HUBS_SHP_FALLBACK = (
    BASE_DIR
    / "06_service_route_outputs_v2"
    / "ppt_exports"
    / "shp"
    / "selected_hubs_k3_v2.shp"
)

# 主仓库
MAIN_WAREHOUSE = (
    BASE_DIR
    / "01_prepare_outputs"
    / "vector"
    / "main_warehouse.shp"
)

# 边界与道路，用于制图
BOUNDARY = (
    BASE_DIR
    / "01_prepare_outputs"
    / "vector"
    / "county_boundary_projected.shp"
)

ROADS_ACCESSIBLE = (
    BASE_DIR
    / "02_postquake_outputs_v2"
    / "vector"
    / "roads_accessible.shp"
)

ROADS_CLOSED = (
    BASE_DIR
    / "02_postquake_outputs_v2"
    / "vector"
    / "roads_closed.shp"
)

# 输出
OUT_DIR = BASE_DIR / "07_drone_delivery_outputs_v2"
SHP_DIR = OUT_DIR / "shp"
TABLE_DIR = OUT_DIR / "tables"
FIG_DIR = OUT_DIR / "figures"

for p in [OUT_DIR, SHP_DIR, TABLE_DIR, FIG_DIR]:
    p.mkdir(parents=True, exist_ok=True)


# =========================================================
# 1. 无人机参数
# =========================================================

# 是否把主仓库也作为无人机起飞点
# 如果严格按“地面分发点兼作无人机起飞点，即 K=3”，这里保持 False。
INCLUDE_WAREHOUSE_AS_LAUNCH = False

# 无人机参数，可按课程作业说明调整
DRONE_SPEED_KMH = 50.0          # 平均飞行速度
DRONE_MAX_ONEWAY_KM = 15.0      # 单程安全服务半径
DRONE_ENDURANCE_MIN = 40.0      # 最大安全任务时间，含往返
LOAD_UNLOAD_MIN = 6.0           # 装卸、起降、交接时间
SAFETY_RESERVE_MIN = 5.0        # 安全冗余时间

# 实际可用任务时间
MAX_SORTIE_TIME_MIN = DRONE_ENDURANCE_MIN - SAFETY_RESERVE_MIN

# 优先级权重
# 人口越大，优先级越高；距离越短，越适合快速配送。
W_POP = 0.75
W_DISTANCE = 0.25


# =========================================================
# 2. 通用函数
# =========================================================

def set_cn_font():
    plt.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "Arial Unicode MS",
        "DejaVu Sans"
    ]
    plt.rcParams["axes.unicode_minus"] = False


def read_gdf_from_gdb_or_shp(gdb_path, layer_name, fallback_shp, name):
    """
    优先读取 GDB 图层；如果失败，再读 shp 备用。
    """
    gdb_path = Path(gdb_path)
    fallback_shp = Path(fallback_shp)

    if gdb_path.exists():
        try:
            gdf = gpd.read_file(gdb_path, layer=layer_name)
            print(f"[OK] {name} from GDB: {gdb_path} | layer={layer_name} | rows={len(gdf)}")
            return gdf
        except Exception as e:
            print(f"[WARN] 无法从 GDB 读取 {name}: {e}")

    if fallback_shp.exists():
        gdf = gpd.read_file(fallback_shp)
        print(f"[OK] {name} from SHP fallback: {fallback_shp} | rows={len(gdf)}")
        return gdf

    raise FileNotFoundError(f"[ERROR] 找不到 {name}: GDB={gdb_path}, fallback={fallback_shp}")


def read_gdf(path, name, required=True):
    path = Path(path)

    if not path.exists():
        if required:
            raise FileNotFoundError(f"[ERROR] {name} 不存在：{path}")
        print(f"[WARN] {name} 不存在，跳过：{path}")
        return None

    gdf = gpd.read_file(path)
    print(f"[OK] {name}: {path} | rows={len(gdf)}")
    return gdf


def to_crs_like(gdf, base_gdf):
    if gdf is None:
        return None

    if gdf.crs is None:
        raise ValueError("[ERROR] 图层缺少 CRS，无法计算距离。")

    if base_gdf.crs is None:
        raise ValueError("[ERROR] 基准图层缺少 CRS。")

    if gdf.crs != base_gdf.crs:
        return gdf.to_crs(base_gdf.crs)

    return gdf


def get_first_col(gdf, candidates):
    lower = {c.lower(): c for c in gdf.columns}

    for c in candidates:
        if c.lower() in lower:
            return lower[c.lower()]

    return None


def safe_export(gdf, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # 删除旧 shp 相关文件
    for ext in [".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx"]:
        p = path.with_suffix(ext)
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass

    # shapefile 字段名长度有限，输出前尽量压缩字段名
    gdf.to_file(path, driver="ESRI Shapefile", encoding="utf-8")
    print(f"[OUT SHP] {path}")


def add_title(ax, title, subtitle=None):
    ax.set_title(title, fontsize=18, fontweight="bold", pad=14)

    if subtitle:
        ax.text(
            0.5,
            1.01,
            subtitle,
            transform=ax.transAxes,
            ha="center",
            va="bottom",
            fontsize=10
        )


def save_fig(fig, path):
    path = Path(path)
    fig.savefig(path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"[OUT FIG] {path}")


def label_points(ax, gdf, name_col, fontsize=8):
    if gdf is None or len(gdf) == 0 or name_col is None:
        return

    for _, row in gdf.iterrows():
        geom = row.geometry

        if geom is None or geom.is_empty:
            continue

        try:
            x, y = geom.x, geom.y
        except Exception:
            c = geom.centroid
            x, y = c.x, c.y

        text = str(row[name_col])

        if text and text.lower() != "nan":
            ax.text(x, y, text, fontsize=fontsize, ha="left", va="bottom")


def normalize_series(s):
    s = pd.to_numeric(s, errors="coerce").fillna(0)

    min_v = s.min()
    max_v = s.max()

    if abs(max_v - min_v) < 1e-9:
        return pd.Series(np.ones(len(s)), index=s.index)

    return (s - min_v) / (max_v - min_v)


# =========================================================
# 3. 读取输入数据
# =========================================================

def load_inputs():
    print("==========================================")
    print("07 无人机兜底配送分析 v2")
    print("==========================================")

    boundary = read_gdf(BOUNDARY, "县域边界")
    roads_access = read_gdf(ROADS_ACCESSIBLE, "可通行道路", required=False)
    roads_closed = read_gdf(ROADS_CLOSED, "中断道路", required=False)

    demand = read_gdf_from_gdb_or_shp(
        DEMAND_ACCESS,
        DEMAND_ACCESS_LAYER,
        DEMAND_ACCESS_SHP_FALLBACK,
        "需求点分类 demand_access_class_v2"
    )

    hubs = read_gdf_from_gdb_or_shp(
        SELECTED_HUBS,
        SELECTED_HUBS_LAYER,
        SELECTED_HUBS_SHP_FALLBACK,
        "选中分发点 selected_hubs_k3"
    )

    warehouse = read_gdf(MAIN_WAREHOUSE, "主仓库", required=True)

    # 统一 CRS
    demand = to_crs_like(demand, boundary)
    hubs = to_crs_like(hubs, boundary)
    warehouse = to_crs_like(warehouse, boundary)
    roads_access = to_crs_like(roads_access, boundary) if roads_access is not None else None
    roads_closed = to_crs_like(roads_closed, boundary) if roads_closed is not None else None

    return {
        "boundary": boundary,
        "roads_access": roads_access,
        "roads_closed": roads_closed,
        "demand": demand,
        "hubs": hubs,
        "warehouse": warehouse
    }


# =========================================================
# 4. 构造无人机起飞点和 III 类接收点
# =========================================================

def build_launch_sites(hubs, warehouse):
    print("\n[PREP] 构造无人机起飞点")

    name_col = get_first_col(
        hubs,
        ["Name", "hub_name", "town_name", "NAME", "名称"]
    )

    launch_records = []

    for idx, row in hubs.iterrows():
        name = str(row[name_col]) if name_col else f"hub_{idx+1}"

        launch_records.append({
            "launch_id": len(launch_records) + 1,
            "launch_nm": name,
            "launch_tp": "hub",
            "geometry": row.geometry
        })

    if INCLUDE_WAREHOUSE_AS_LAUNCH:
        wh_name_col = get_first_col(
            warehouse,
            ["wh_name", "Name", "NAME", "名称"]
        )

        for idx, row in warehouse.iterrows():
            name = str(row[wh_name_col]) if wh_name_col else "main_warehouse"

            launch_records.append({
                "launch_id": len(launch_records) + 1,
                "launch_nm": name,
                "launch_tp": "warehouse",
                "geometry": row.geometry
            })

    launch_gdf = gpd.GeoDataFrame(
        launch_records,
        geometry="geometry",
        crs=hubs.crs
    )

    print(f"[CHECK] 无人机起飞点数量：{len(launch_gdf)}")
    print(launch_gdf[["launch_id", "launch_nm", "launch_tp"]])

    return launch_gdf


def extract_iii_receivers(demand):
    print("\n[PREP] 提取 III 类需求点作为无人机接收点")

    access_col = get_first_col(demand, ["access_cls", "ACCESS_CLS"])
    pop_col = get_first_col(demand, ["pop", "POP", "Pop"])
    id_col = get_first_col(demand, ["demand_id", "DEMAND_ID", "id", "ID"])

    if access_col is None:
        raise ValueError("[ERROR] demand_access_class_v2 中找不到 access_cls 字段。")

    if pop_col is None:
        raise ValueError("[ERROR] demand_access_class_v2 中找不到 pop 字段。")

    if id_col is None:
        print("[WARN] 未找到 demand_id 字段，将使用索引作为 demand_id。")
        demand = demand.copy()
        demand["demand_id"] = demand.index.astype(str)
        id_col = "demand_id"

    iii = demand[demand[access_col].astype(str) == "III"].copy()

    if len(iii) == 0:
        raise ValueError("[ERROR] 没有 III 类需求点，无法进行无人机兜底分析。")

    iii["recv_id"] = iii[id_col].astype(str)
    iii["pop_val"] = pd.to_numeric(iii[pop_col], errors="coerce").fillna(0)

    print(f"[CHECK] III 类无人机接收点数量：{len(iii)}")
    print(f"[CHECK] III 类人口权重合计：{iii['pop_val'].sum():.2f}")

    return iii


# =========================================================
# 5. 计算无人机可达矩阵
# =========================================================

def compute_drone_matrix(launch_gdf, receivers_gdf):
    print("\n[MATRIX] 计算无人机起飞点—III 类需求点可达矩阵")

    rows = []

    for _, lrow in launch_gdf.iterrows():
        lgeom = lrow.geometry

        for _, rrow in receivers_gdf.iterrows():
            rgeom = rrow.geometry

            dist_m = lgeom.distance(rgeom)
            dist_km = dist_m / 1000.0

            one_way_min = dist_km / DRONE_SPEED_KMH * 60.0
            round_trip_min = 2.0 * one_way_min
            sortie_min = round_trip_min + LOAD_UNLOAD_MIN

            range_ok = dist_km <= DRONE_MAX_ONEWAY_KM
            endurance_ok = sortie_min <= MAX_SORTIE_TIME_MIN
            drone_ok = bool(range_ok and endurance_ok)

            rows.append({
                "launch_id": int(lrow["launch_id"]),
                "launch_nm": str(lrow["launch_nm"]),
                "launch_tp": str(lrow["launch_tp"]),
                "recv_id": str(rrow["recv_id"]),
                "pop_val": float(rrow["pop_val"]),
                "dist_km": dist_km,
                "oneway_min": one_way_min,
                "sortie_min": sortie_min,
                "range_ok": int(range_ok),
                "end_ok": int(endurance_ok),
                "drone_ok": int(drone_ok)
            })

    df = pd.DataFrame(rows)

    print(f"[CHECK] 可达矩阵记录数：{len(df)}")
    print(f"[CHECK] 可达组合数：{int(df['drone_ok'].sum())}")

    return df


def assign_receivers(matrix_df, receivers_gdf):
    print("\n[ASSIGN] 为每个 III 类需求点分配无人机起飞点")

    assigned_rows = []

    for recv_id, group in matrix_df.groupby("recv_id"):
        reachable = group[group["drone_ok"] == 1].copy()

        if len(reachable) > 0:
            best = reachable.sort_values(["sortie_min", "dist_km"]).iloc[0]

            assigned_rows.append({
                "recv_id": recv_id,
                "pop_val": float(best["pop_val"]),
                "launch_id": int(best["launch_id"]),
                "launch_nm": str(best["launch_nm"]),
                "launch_tp": str(best["launch_tp"]),
                "dist_km": float(best["dist_km"]),
                "oneway_min": float(best["oneway_min"]),
                "sortie_min": float(best["sortie_min"]),
                "drone_ok": 1,
                "drone_cls": "DRONE_REACH"
            })
        else:
            # 不可达点，保留最近起飞点作为参考
            nearest = group.sort_values(["dist_km"]).iloc[0]

            assigned_rows.append({
                "recv_id": recv_id,
                "pop_val": float(nearest["pop_val"]),
                "launch_id": int(nearest["launch_id"]),
                "launch_nm": str(nearest["launch_nm"]),
                "launch_tp": str(nearest["launch_tp"]),
                "dist_km": float(nearest["dist_km"]),
                "oneway_min": float(nearest["oneway_min"]),
                "sortie_min": float(nearest["sortie_min"]),
                "drone_ok": 0,
                "drone_cls": "OUT_OF_RANGE"
            })

    assign_df = pd.DataFrame(assigned_rows)

    # 优先级评分
    pop_norm = normalize_series(assign_df["pop_val"])
    dist_norm = normalize_series(assign_df["dist_km"])
    distance_score = 1.0 - dist_norm

    assign_df["priority"] = W_POP * pop_norm + W_DISTANCE * distance_score

    # 不可达点不参与常规架次排序，但保留较高风险标识
    assign_df.loc[assign_df["drone_ok"] == 0, "priority"] = (
        W_POP * pop_norm[assign_df["drone_ok"] == 0]
    )

    assign_df["rank_all"] = assign_df["priority"].rank(
        method="first",
        ascending=False
    ).astype(int)

    assign_df["rank_launch"] = assign_df.groupby("launch_id")["priority"].rank(
        method="first",
        ascending=False
    ).astype(int)

    print(f"[CHECK] III 接收点数量：{len(assign_df)}")
    print(f"[CHECK] 无人机可达接收点：{int(assign_df['drone_ok'].sum())}")
    print(f"[CHECK] 超出无人机航程接收点：{int((assign_df['drone_ok'] == 0).sum())}")

    return assign_df


# =========================================================
# 6. 输出空间结果
# =========================================================

def export_spatial_outputs(launch_gdf, receivers_gdf, assign_df):
    print("\n[EXPORT] 输出无人机空间结果")

    # 起飞点
    launch_out = launch_gdf.copy()
    safe_export(
        launch_out[["launch_id", "launch_nm", "launch_tp", "geometry"]],
        SHP_DIR / "drone_launch_sites_v2.shp"
    )

    # 接收点：把分配结果 join 回 III 点
    receivers = receivers_gdf.copy()
    receivers["recv_id"] = receivers["recv_id"].astype(str)

    assign_df["recv_id"] = assign_df["recv_id"].astype(str)

    keep_cols = [
        "recv_id",
        "launch_id",
        "launch_nm",
        "launch_tp",
        "dist_km",
        "oneway_min",
        "sortie_min",
        "drone_ok",
        "drone_cls",
        "priority",
        "rank_all",
        "rank_launch"
    ]

    receivers = receivers.merge(
        assign_df[keep_cols],
        on="recv_id",
        how="left"
    )

    # 压缩字段名，避免 shp 截断不可控
    out_receivers = receivers.copy()
    rename_map = {
        "launch_id": "launch_id",
        "launch_nm": "launch_nm",
        "launch_tp": "launch_tp",
        "dist_km": "dist_km",
        "oneway_min": "oneway_m",
        "sortie_min": "sortie_m",
        "drone_ok": "drone_ok",
        "drone_cls": "drone_cls",
        "priority": "priority",
        "rank_all": "rank_all",
        "rank_launch": "rank_lch"
    }
    out_receivers = out_receivers.rename(columns=rename_map)

    # 保留主要字段
    out_cols = [
        "recv_id",
        "pop_val",
        "launch_id",
        "launch_nm",
        "launch_tp",
        "dist_km",
        "oneway_m",
        "sortie_m",
        "drone_ok",
        "drone_cls",
        "priority",
        "rank_all",
        "rank_lch",
        "geometry"
    ]
    out_cols = [c for c in out_cols if c in out_receivers.columns]

    safe_export(
        out_receivers[out_cols],
        SHP_DIR / "drone_receivers_III_v2.shp"
    )

    # 可达 / 不可达分别输出
    reachable = out_receivers[out_receivers["drone_ok"] == 1].copy()
    unreachable = out_receivers[out_receivers["drone_ok"] == 0].copy()

    if len(reachable) > 0:
        safe_export(
            reachable[out_cols],
            SHP_DIR / "drone_receivers_reachable_v2.shp"
        )

    if len(unreachable) > 0:
        safe_export(
            unreachable[out_cols],
            SHP_DIR / "drone_receivers_unreachable_v2.shp"
        )

    # 无人机配送线
    launch_dict = {
        int(row["launch_id"]): row.geometry
        for _, row in launch_gdf.iterrows()
    }

    line_records = []

    for _, row in out_receivers.iterrows():
        lid = int(row["launch_id"])
        lgeom = launch_dict.get(lid, None)

        if lgeom is None:
            continue

        rgeom = row.geometry

        line_records.append({
            "recv_id": str(row["recv_id"]),
            "launch_id": lid,
            "launch_nm": str(row["launch_nm"]),
            "dist_km": float(row["dist_km"]),
            "sortie_m": float(row["sortie_m"]),
            "drone_ok": int(row["drone_ok"]),
            "drone_cls": str(row["drone_cls"]),
            "priority": float(row["priority"]),
            "geometry": LineString([lgeom, rgeom])
        })

    lines_gdf = gpd.GeoDataFrame(
        line_records,
        geometry="geometry",
        crs=launch_gdf.crs
    )

    safe_export(
        lines_gdf,
        SHP_DIR / "drone_sortie_lines_v2.shp"
    )

    # 只输出可达线，便于 PPT 制图
    lines_reach = lines_gdf[lines_gdf["drone_ok"] == 1].copy()

    if len(lines_reach) > 0:
        safe_export(
            lines_reach,
            SHP_DIR / "drone_sortie_lines_reachable_v2.shp"
        )

    return out_receivers, lines_gdf


# =========================================================
# 7. 生成统计表
# =========================================================

def make_tables(matrix_df, assign_df):
    print("\n[TABLE] 生成无人机说明性表格")

    param_df = pd.DataFrame([
        {"parameter": "INCLUDE_WAREHOUSE_AS_LAUNCH", "value": str(INCLUDE_WAREHOUSE_AS_LAUNCH), "unit": ""},
        {"parameter": "DRONE_SPEED_KMH", "value": DRONE_SPEED_KMH, "unit": "km/h"},
        {"parameter": "DRONE_MAX_ONEWAY_KM", "value": DRONE_MAX_ONEWAY_KM, "unit": "km"},
        {"parameter": "DRONE_ENDURANCE_MIN", "value": DRONE_ENDURANCE_MIN, "unit": "min"},
        {"parameter": "SAFETY_RESERVE_MIN", "value": SAFETY_RESERVE_MIN, "unit": "min"},
        {"parameter": "MAX_SORTIE_TIME_MIN", "value": MAX_SORTIE_TIME_MIN, "unit": "min"},
        {"parameter": "LOAD_UNLOAD_MIN", "value": LOAD_UNLOAD_MIN, "unit": "min"},
        {"parameter": "W_POP", "value": W_POP, "unit": ""},
        {"parameter": "W_DISTANCE", "value": W_DISTANCE, "unit": ""}
    ])

    total_n = len(assign_df)
    reach_n = int(assign_df["drone_ok"].sum())
    unreach_n = int((assign_df["drone_ok"] == 0).sum())

    total_pop = assign_df["pop_val"].sum()
    reach_pop = assign_df.loc[assign_df["drone_ok"] == 1, "pop_val"].sum()
    unreach_pop = assign_df.loc[assign_df["drone_ok"] == 0, "pop_val"].sum()

    summary_df = pd.DataFrame([
        {"item": "III_receiver_count", "value": total_n},
        {"item": "drone_reachable_count", "value": reach_n},
        {"item": "drone_unreachable_count", "value": unreach_n},
        {"item": "drone_reachable_ratio_count", "value": reach_n / total_n if total_n else np.nan},
        {"item": "III_population_weight", "value": total_pop},
        {"item": "drone_reachable_population", "value": reach_pop},
        {"item": "drone_unreachable_population", "value": unreach_pop},
        {"item": "drone_reachable_ratio_population", "value": reach_pop / total_pop if total_pop else np.nan},
        {"item": "avg_distance_km_reachable", "value": assign_df.loc[assign_df["drone_ok"] == 1, "dist_km"].mean()},
        {"item": "max_distance_km_reachable", "value": assign_df.loc[assign_df["drone_ok"] == 1, "dist_km"].max()},
        {"item": "avg_sortie_min_reachable", "value": assign_df.loc[assign_df["drone_ok"] == 1, "sortie_min"].mean()},
        {"item": "max_sortie_min_reachable", "value": assign_df.loc[assign_df["drone_ok"] == 1, "sortie_min"].max()},
    ])

    by_launch = (
        assign_df
        .groupby(["launch_id", "launch_nm", "launch_tp", "drone_ok"], dropna=False)
        .agg(
            receiver_count=("recv_id", "count"),
            population=("pop_val", "sum"),
            avg_distance_km=("dist_km", "mean"),
            max_distance_km=("dist_km", "max"),
            avg_sortie_min=("sortie_min", "mean"),
            max_sortie_min=("sortie_min", "max")
        )
        .reset_index()
    )

    by_launch_total = (
        assign_df
        .groupby(["launch_id", "launch_nm", "launch_tp"], dropna=False)
        .agg(
            receiver_count=("recv_id", "count"),
            reachable_count=("drone_ok", "sum"),
            population=("pop_val", "sum"),
            avg_distance_km=("dist_km", "mean"),
            max_distance_km=("dist_km", "max"),
            avg_sortie_min=("sortie_min", "mean"),
            max_sortie_min=("sortie_min", "max")
        )
        .reset_index()
    )

    priority_top = (
        assign_df
        .sort_values("priority", ascending=False)
        .head(30)
        .copy()
    )

    unreachable = assign_df[assign_df["drone_ok"] == 0].copy()
    unreachable = unreachable.sort_values(["pop_val", "dist_km"], ascending=[False, True])

    xlsx_path = TABLE_DIR / "drone_delivery_summary_v2.xlsx"

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        param_df.to_excel(writer, sheet_name="参数表", index=False)
        summary_df.to_excel(writer, sheet_name="总体统计", index=False)
        by_launch_total.to_excel(writer, sheet_name="起飞点汇总", index=False)
        by_launch.to_excel(writer, sheet_name="起飞点_可达状态", index=False)
        assign_df.to_excel(writer, sheet_name="III接收点明细", index=False)
        priority_top.to_excel(writer, sheet_name="优先配送Top30", index=False)
        unreachable.to_excel(writer, sheet_name="超出航程点", index=False)
        matrix_df.to_excel(writer, sheet_name="可达矩阵", index=False)

    print(f"[OUT TABLE] {xlsx_path}")

    # 同时输出 CSV，方便检查
    summary_df.to_csv(TABLE_DIR / "drone_summary_overall_v2.csv", index=False, encoding="utf-8-sig")
    by_launch_total.to_csv(TABLE_DIR / "drone_summary_by_launch_v2.csv", index=False, encoding="utf-8-sig")
    assign_df.to_csv(TABLE_DIR / "drone_receiver_assignment_v2.csv", index=False, encoding="utf-8-sig")

    return {
        "param": param_df,
        "summary": summary_df,
        "by_launch": by_launch_total,
        "priority_top": priority_top,
        "unreachable": unreachable
    }


# =========================================================
# 8. PPT 图片
# =========================================================

def plot_drone_assignment_map(layers, launch_gdf, receivers_gdf, lines_gdf):
    print("\n[FIG] 绘制无人机配送组织图")

    boundary = layers["boundary"]
    roads_access = layers["roads_access"]
    roads_closed = layers["roads_closed"]

    fig, ax = plt.subplots(figsize=(10, 10))

    boundary.plot(ax=ax, facecolor="none", edgecolor="black", linewidth=1.2)

    if roads_access is not None:
        roads_access.plot(ax=ax, color="#d9d9d9", linewidth=0.22, alpha=0.65)

    if roads_closed is not None:
        roads_closed.plot(ax=ax, color="#d7191c", linewidth=0.55, alpha=0.85, label="中断道路")

    if lines_gdf is not None and len(lines_gdf) > 0:
        reach_lines = lines_gdf[lines_gdf["drone_ok"] == 1]
        unreach_lines = lines_gdf[lines_gdf["drone_ok"] == 0]

        if len(reach_lines) > 0:
            reach_lines.plot(ax=ax, color="#3182bd", linewidth=0.6, alpha=0.22, label="无人机可达配送线")

        if len(unreach_lines) > 0:
            unreach_lines.plot(ax=ax, color="#f03b20", linewidth=0.5, alpha=0.18, linestyle="--", label="超出航程参考线")

    reachable = receivers_gdf[receivers_gdf["drone_ok"] == 1]
    unreachable = receivers_gdf[receivers_gdf["drone_ok"] == 0]

    if len(reachable) > 0:
        reachable.plot(ax=ax, color="#41ab5d", markersize=12, alpha=0.8, label="III类：无人机可达")

    if len(unreachable) > 0:
        unreachable.plot(ax=ax, color="#de2d26", markersize=18, alpha=0.85, marker="x", label="III类：超出航程")

    launch_gdf.plot(ax=ax, color="#08519c", markersize=95, marker="^", edgecolor="white", linewidth=0.8, label="无人机起飞点")

    label_points(ax, launch_gdf, "launch_nm", fontsize=8)

    ax.legend(loc="lower left", fontsize=8, frameon=True)

    add_title(
        ax,
        "III类需求点无人机兜底配送组织",
        "以地面分发点为起飞点，按航程与续航约束分配无人机服务对象"
    )

    ax.set_axis_off()
    ax.set_aspect("equal")

    save_fig(fig, FIG_DIR / "07_01_drone_assignment_map_v2.png")


def plot_drone_priority_map(layers, launch_gdf, receivers_gdf):
    print("\n[FIG] 绘制无人机优先级图")

    boundary = layers["boundary"]
    roads_access = layers["roads_access"]
    roads_closed = layers["roads_closed"]

    fig, ax = plt.subplots(figsize=(10, 10))

    boundary.plot(ax=ax, facecolor="none", edgecolor="black", linewidth=1.2)

    if roads_access is not None:
        roads_access.plot(ax=ax, color="#eeeeee", linewidth=0.18, alpha=0.6)

    if roads_closed is not None:
        roads_closed.plot(ax=ax, color="#f03b20", linewidth=0.5, alpha=0.65)

    # 按 priority 设置点大小
    priority = pd.to_numeric(receivers_gdf["priority"], errors="coerce").fillna(0)
    sizes = 10 + 80 * normalize_series(priority)

    reachable = receivers_gdf[receivers_gdf["drone_ok"] == 1].copy()
    unreachable = receivers_gdf[receivers_gdf["drone_ok"] == 0].copy()

    if len(reachable) > 0:
        p = pd.to_numeric(reachable["priority"], errors="coerce").fillna(0)
        s = 10 + 80 * normalize_series(p)
        reachable.plot(ax=ax, color="#2b8cbe", markersize=s, alpha=0.7, label="无人机可达")

    if len(unreachable) > 0:
        p = pd.to_numeric(unreachable["priority"], errors="coerce").fillna(0)
        s = 20 + 100 * normalize_series(p)
        unreachable.plot(ax=ax, color="#de2d26", markersize=s, alpha=0.8, marker="x", label="超出航程")

    launch_gdf.plot(ax=ax, color="black", markersize=100, marker="^", label="无人机起飞点")

    label_points(ax, launch_gdf, "launch_nm", fontsize=8)

    ax.legend(loc="lower left", fontsize=8, frameon=True)

    add_title(
        ax,
        "III类需求点无人机配送优先级",
        "点大小表示综合优先级：人口权重越高、飞行距离越短，优先级越高"
    )

    ax.set_axis_off()
    ax.set_aspect("equal")

    save_fig(fig, FIG_DIR / "07_02_drone_priority_map_v2.png")


def plot_launch_summary_bar(tables):
    print("\n[FIG] 绘制起飞点任务量统计图")

    df = tables["by_launch"].copy()

    if len(df) == 0:
        print("[WARN] 起飞点统计为空，跳过柱状图。")
        return

    fig, ax = plt.subplots(figsize=(9, 5))

    x = np.arange(len(df))
    y = df["reachable_count"].astype(float)

    ax.bar(x, y)

    ax.set_xticks(x)
    ax.set_xticklabels(df["launch_nm"].astype(str), rotation=30, ha="right")

    ax.set_ylabel("可达 III 类需求点数量")
    ax.set_xlabel("无人机起飞点")
    ax.set_title("各无人机起飞点承担的 III 类需求点数量", fontsize=15, fontweight="bold")

    for i, val in enumerate(y):
        ax.text(i, val, str(int(val)), ha="center", va="bottom", fontsize=9)

    fig.tight_layout()

    save_fig(fig, FIG_DIR / "07_03_launch_receiver_count_bar_v2.png")


# =========================================================
# 9. 主程序
# =========================================================

def main():
    set_cn_font()

    layers = load_inputs()

    launch_gdf = build_launch_sites(
        layers["hubs"],
        layers["warehouse"]
    )

    iii_receivers = extract_iii_receivers(
        layers["demand"]
    )

    matrix_df = compute_drone_matrix(
        launch_gdf,
        iii_receivers
    )

    assign_df = assign_receivers(
        matrix_df,
        iii_receivers
    )

    receivers_out, lines_out = export_spatial_outputs(
        launch_gdf,
        iii_receivers,
        assign_df
    )

    tables = make_tables(
        matrix_df,
        assign_df
    )

    plot_drone_assignment_map(
        layers,
        launch_gdf,
        receivers_out,
        lines_out
    )

    plot_drone_priority_map(
        layers,
        launch_gdf,
        receivers_out
    )

    plot_launch_summary_bar(
        tables
    )

    print("\n==========================================")
    print("07 无人机兜底配送分析完成")
    print("==========================================")
    print(f"输出目录：{OUT_DIR}")
    print(f"空间结果：{SHP_DIR}")
    print(f"PPT 图片：{FIG_DIR}")
    print(f"说明性表格：{TABLE_DIR / 'drone_delivery_summary_v2.xlsx'}")


if __name__ == "__main__":
    main()