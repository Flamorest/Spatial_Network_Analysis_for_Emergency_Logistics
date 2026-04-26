# -*- coding: utf-8 -*-
r"""
02 灾后道路重建脚本

功能：
1. 读取第一步输出的 roads_clean.shp
2. 读取 DEM，生成坡度栅格
3. 统计每条道路的平均坡度
4. 读取 earthquake_point.shp，计算道路到震中距离
5. 根据震中距离、坡度、桥梁/隧道、道路等级构建灾损评分
6. 生成 closed 字段
7. 生成 speed_post 和 min_post 字段
8. 输出 roads_postquake.shp、roads_closed.shp、roads_accessible.shp
9. 输出统计表和检查报告

运行环境：
C:\pyenvs\geo311\Scripts\python.exe

运行方式：
C:\pyenvs\geo311\Scripts\activate
python C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\4\02_build_postquake_roads_py311.py
"""

import os
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.transform import rowcol
from shapely.geometry import Point, LineString, MultiLineString

try:
    from tqdm import tqdm
except Exception:
    tqdm = None

warnings.filterwarnings("ignore")


# =========================================================
# 0. 路径参数
# =========================================================

BASE_DIR = Path(r"C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\4")

STEP01_DIR = BASE_DIR / "01_prepare_outputs"
VECTOR_IN = STEP01_DIR / "vector"
RASTER_IN = STEP01_DIR / "raster"

ROADS_CLEAN = VECTOR_IN / "roads_clean.shp"
BOUNDARY = VECTOR_IN / "county_boundary_projected.shp"
DEM_CLIP = RASTER_IN / "dem_clip_projected.tif"

EARTHQUAKE_POINT = BASE_DIR / "earthquake_point.shp"

OUT_DIR = BASE_DIR / "02_postquake_outputs"
VECTOR_OUT = OUT_DIR / "vector"
RASTER_OUT = OUT_DIR / "raster"
TABLE_OUT = OUT_DIR / "tables"

VECTOR_OUT.mkdir(parents=True, exist_ok=True)
RASTER_OUT.mkdir(parents=True, exist_ok=True)
TABLE_OUT.mkdir(parents=True, exist_ok=True)


# =========================================================
# 1. 模型参数
# =========================================================

# 道路坡度采样间隔，单位 m
# 值越小越精细，但越慢。课程作业建议 100 m。
SLOPE_SAMPLE_INTERVAL_M = 100.0

# 近震中隧道中断半径，单位 m
TUNNEL_CLOSE_RADIUS_M = 15000.0

# 是否假设所有桥梁中断
ALL_BRIDGES_CLOSED = True

# 灾损分级阈值
LOW_DAMAGE_TH = 0.4
HIGH_DAMAGE_TH = 0.7

# 中断道路的 min_post 填充值
CLOSED_COST_VALUE = 999999.0

# 最小道路长度阈值，过短线段可保留，但避免除零
MIN_LENGTH_M = 0.1


# =========================================================
# 2. 风险评分规则
# =========================================================

def calc_slope_risk(slope_deg):
    """
    按平均坡度赋坡度风险。
    输入：坡度，单位 degree。
    输出：0-1 风险值。
    """
    if pd.isna(slope_deg):
        return 0.3

    if slope_deg < 5:
        return 0.1
    elif slope_deg < 10:
        return 0.3
    elif slope_deg < 15:
        return 0.5
    elif slope_deg < 25:
        return 0.8
    else:
        return 1.0


def calc_epi_risk(dist_m):
    """
    按距震中距离赋震中风险。
    距离越近，风险越高。
    """
    if pd.isna(dist_m):
        return 0.3

    if dist_m <= 5000:
        return 1.0
    elif dist_m <= 10000:
        return 0.8
    elif dist_m <= 15000:
        return 0.6
    elif dist_m <= 25000:
        return 0.3
    else:
        return 0.1


def calc_struct_risk(bridge_f, tunnel_f):
    """
    桥梁、隧道结构风险。
    """
    if int(bridge_f) == 1:
        return 1.0
    elif int(tunnel_f) == 1:
        return 0.8
    else:
        return 0.1


def calc_road_risk(road_cls):
    """
    道路等级脆弱性。
    高等级道路抗灾能力相对更强，低等级道路更脆弱。
    """
    road_cls = str(road_cls).strip().lower()

    if road_cls in ["motorway", "motorway_link", "trunk", "trunk_link"]:
        return 0.1
    elif road_cls in ["primary", "primary_link"]:
        return 0.2
    elif road_cls in ["secondary", "secondary_link"]:
        return 0.3
    elif road_cls in ["tertiary", "tertiary_link"]:
        return 0.5
    elif road_cls in ["residential", "living_street"]:
        return 0.6
    elif road_cls in ["service", "track", "unclassified", "road"]:
        return 0.8
    else:
        return 0.6


def classify_damage(damage):
    """
    灾损等级。
    """
    if damage < LOW_DAMAGE_TH:
        return "low"
    elif damage < HIGH_DAMAGE_TH:
        return "middle"
    else:
        return "high"


# =========================================================
# 3. 通用函数
# =========================================================

def check_path(path, name):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"[ERROR] {name} 不存在：{path}")
    print(f"[OK] {name}：{path}")
    return path


def export_gdf(gdf, path, encoding="UTF-8"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        try:
            for ext in [".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx"]:
                p = path.with_suffix(ext)
                if p.exists():
                    os.remove(p)
        except Exception:
            pass

    gdf.to_file(path, driver="ESRI Shapefile", encoding=encoding)
    print(f"[OUT] {path}")


def iter_lines(geom):
    """
    将 LineString / MultiLineString 统一拆成 LineString 列表。
    """
    if geom is None or geom.is_empty:
        return []

    if isinstance(geom, LineString):
        return [geom]

    if isinstance(geom, MultiLineString):
        return list(geom.geoms)

    try:
        if geom.geom_type == "LineString":
            return [geom]
        elif geom.geom_type == "MultiLineString":
            return list(geom.geoms)
    except Exception:
        return []

    return []


def sample_points_along_line(line, interval_m):
    """
    沿线按固定间隔采样。
    """
    length = line.length

    if length <= 0:
        return []

    n = max(2, int(math.ceil(length / interval_m)) + 1)

    distances = np.linspace(0, length, n)

    pts = []
    for d in distances:
        try:
            p = line.interpolate(float(d))
            pts.append((p.x, p.y))
        except Exception:
            continue

    return pts


def progress_iter(iterable, total=None, desc=""):
    if tqdm is not None:
        return tqdm(iterable, total=total, desc=desc)
    return iterable


# =========================================================
# 4. 读取输入
# =========================================================

def load_inputs():
    print("==========================================")
    print("02 灾后道路重建开始")
    print("==========================================")

    check_path(ROADS_CLEAN, "第一步道路 roads_clean.shp")
    check_path(DEM_CLIP, "第一步 DEM dem_clip_projected.tif")
    check_path(BOUNDARY, "第一步边界 county_boundary_projected.shp")
    check_path(EARTHQUAKE_POINT, "震中点 earthquake_point.shp")

    roads = gpd.read_file(ROADS_CLEAN)
    boundary = gpd.read_file(BOUNDARY)
    eq = gpd.read_file(EARTHQUAKE_POINT)

    if roads.empty:
        raise ValueError("[ERROR] roads_clean.shp 为空。")
    if boundary.empty:
        raise ValueError("[ERROR] county_boundary_projected.shp 为空。")
    if eq.empty:
        raise ValueError("[ERROR] earthquake_point.shp 为空。")

    if roads.crs is None:
        raise ValueError("[ERROR] roads_clean.shp 缺少 CRS。")
    if boundary.crs is None:
        raise ValueError("[ERROR] county_boundary_projected.shp 缺少 CRS。")
    if eq.crs is None:
        raise ValueError("[ERROR] earthquake_point.shp 缺少 CRS。")

    # 统一震中点到道路 CRS
    if eq.crs != roads.crs:
        print("[CRS] 震中点重投影到道路 CRS。")
        eq = eq.to_crs(roads.crs)

    if boundary.crs != roads.crs:
        print("[CRS] 边界重投影到道路 CRS。")
        boundary = boundary.to_crs(roads.crs)

    # 震中点：如果有多个点，取第一个
    eq_point = eq.geometry.iloc[0]

    if eq_point.geom_type != "Point":
        eq_point = eq_point.centroid

    print(f"[CHECK] 道路数量：{len(roads)}")
    print(f"[CHECK] 道路 CRS：{roads.crs}")
    print(f"[CHECK] 震中坐标：({eq_point.x:.3f}, {eq_point.y:.3f})")

    return roads, boundary, eq_point


# =========================================================
# 5. DEM 生成坡度栅格
# =========================================================

def build_slope_raster():
    """
    由 DEM 生成坡度栅格，单位 degree。
    """
    print("\n[SLOPE] 由 DEM 生成坡度栅格 ...")

    slope_path = RASTER_OUT / "slope_degree.tif"

    with rasterio.open(DEM_CLIP) as src:
        dem = src.read(1).astype("float64")
        profile = src.profile.copy()
        transform = src.transform
        nodata = src.nodata

        if src.crs is None:
            raise ValueError("[ERROR] DEM 缺少 CRS。")

        # 像元大小
        xres = abs(transform.a)
        yres = abs(transform.e)

        # 处理 nodata
        if nodata is not None:
            dem[dem == nodata] = np.nan

        # 计算梯度
        # np.gradient 返回 y方向、x方向梯度
        dz_dy, dz_dx = np.gradient(dem, yres, xres)

        slope_rad = np.arctan(np.sqrt(dz_dx ** 2 + dz_dy ** 2))
        slope_deg = np.degrees(slope_rad)

        slope_deg[~np.isfinite(slope_deg)] = np.nan

        out_nodata = -9999.0
        slope_out = np.where(np.isfinite(slope_deg), slope_deg, out_nodata).astype("float32")

        profile.update({
            "dtype": "float32",
            "count": 1,
            "nodata": out_nodata,
            "compress": "lzw"
        })

        with rasterio.open(slope_path, "w", **profile) as dst:
            dst.write(slope_out, 1)

    print(f"[OUT] {slope_path}")
    return slope_path


# =========================================================
# 6. 统计每条道路平均坡度
# =========================================================

def assign_road_slope(roads, slope_raster_path):
    """
    沿每条道路采样坡度栅格，计算平均坡度。
    """
    print("\n[SLOPE] 统计道路平均坡度 ...")

    slopes = []

    with rasterio.open(slope_raster_path) as src:
        slope_arr = src.read(1)
        transform = src.transform
        nodata = src.nodata
        height = src.height
        width = src.width

        for idx, geom in progress_iter(
            list(enumerate(roads.geometry)),
            total=len(roads),
            desc="道路坡度采样"
        ):
            values = []

            for line in iter_lines(geom):
                pts = sample_points_along_line(line, SLOPE_SAMPLE_INTERVAL_M)

                for x, y in pts:
                    try:
                        r, c = rowcol(transform, x, y)
                    except Exception:
                        continue

                    if r < 0 or r >= height or c < 0 or c >= width:
                        continue

                    val = slope_arr[r, c]

                    if nodata is not None and val == nodata:
                        continue

                    if np.isfinite(val):
                        values.append(float(val))

            if values:
                slopes.append(float(np.mean(values)))
            else:
                slopes.append(np.nan)

    roads["slope_mean"] = slopes

    # 如果个别道路没有采到坡度，用全体中位数填补
    med_slope = roads["slope_mean"].median()
    if pd.isna(med_slope):
        med_slope = 5.0

    missing_count = roads["slope_mean"].isna().sum()
    if missing_count > 0:
        print(f"[WARN] 有 {missing_count} 条道路未采到坡度，使用中位数 {med_slope:.2f} 填补。")
        roads["slope_mean"] = roads["slope_mean"].fillna(med_slope)

    print(f"[CHECK] 平均坡度范围：{roads['slope_mean'].min():.2f} - {roads['slope_mean'].max():.2f}")

    return roads


# =========================================================
# 7. 计算震中距离和灾损评分
# =========================================================

def build_damage_fields(roads, eq_point):
    print("\n[DAMAGE] 计算震中距离、风险评分和灾损等级 ...")

    required = ["road_id", "road_cls", "bridge_f", "tunnel_f", "length_m", "length_km", "speed_pre", "min_pre"]
    missing = [f for f in required if f not in roads.columns]
    if missing:
        raise ValueError(f"[ERROR] roads_clean.shp 缺少字段：{missing}")

    # 过滤过短道路
    before = len(roads)
    roads = roads[roads.geometry.notnull()].copy()
    roads = roads[~roads.geometry.is_empty].copy()

    # 防止长度字段异常，重新计算
    roads["length_m"] = roads.geometry.length
    roads["length_km"] = roads["length_m"] / 1000.0
    roads = roads[roads["length_m"] > MIN_LENGTH_M].copy()
    after = len(roads)
    if before != after:
        print(f"[WARN] 删除过短或无效道路：{before - after} 条。")

    # 距震中距离：用整条道路几何到震中的最短距离
    roads["dist_epi_m"] = roads.geometry.distance(eq_point)

    # 各类风险
    roads["epi_risk"] = roads["dist_epi_m"].apply(calc_epi_risk)
    roads["slope_risk"] = roads["slope_mean"].apply(calc_slope_risk)
    roads["struct_r"] = roads.apply(lambda r: calc_struct_risk(r["bridge_f"], r["tunnel_f"]), axis=1)
    roads["road_risk"] = roads["road_cls"].apply(calc_road_risk)

    # 综合灾损评分
    roads["damage"] = (
        0.4 * roads["epi_risk"] +
        0.3 * roads["slope_risk"] +
        0.2 * roads["struct_r"] +
        0.1 * roads["road_risk"]
    )

    # 限制在 0-1
    roads["damage"] = roads["damage"].clip(0, 1)

    roads["dam_cls"] = roads["damage"].apply(classify_damage)

    # 中断规则
    roads["closed"] = 0

    if ALL_BRIDGES_CLOSED:
        roads.loc[roads["bridge_f"].astype(int) == 1, "closed"] = 1

    # 近震中隧道中断
    roads.loc[
        (roads["tunnel_f"].astype(int) == 1) &
        (roads["dist_epi_m"] <= TUNNEL_CLOSE_RADIUS_M),
        "closed"
    ] = 1

    # 高灾损道路中断
    roads.loc[roads["damage"] >= HIGH_DAMAGE_TH, "closed"] = 1

    # 震后速度
    roads["speed_post"] = roads["speed_pre"].astype(float)

    # 低损：80%
    roads.loc[
        (roads["closed"] == 0) &
        (roads["damage"] < LOW_DAMAGE_TH),
        "speed_post"
    ] = roads["speed_pre"] * 0.8

    # 中损：40%
    roads.loc[
        (roads["closed"] == 0) &
        (roads["damage"] >= LOW_DAMAGE_TH) &
        (roads["damage"] < HIGH_DAMAGE_TH),
        "speed_post"
    ] = roads["speed_pre"] * 0.4

    # 中断：0
    roads.loc[roads["closed"] == 1, "speed_post"] = 0.0

    # 震后通行时间
    roads["min_post"] = CLOSED_COST_VALUE
    ok = roads["speed_post"] > 0

    roads.loc[ok, "min_post"] = roads.loc[ok, "length_km"] / roads.loc[ok, "speed_post"] * 60.0

    # 字段类型处理
    roads["closed"] = roads["closed"].astype(int)
    roads["bridge_f"] = roads["bridge_f"].astype(int)
    roads["tunnel_f"] = roads["tunnel_f"].astype(int)

    print(f"[CHECK] 中断道路数量：{int(roads['closed'].sum())} / {len(roads)}")
    print(f"[CHECK] 中断道路长度 km：{roads.loc[roads['closed'] == 1, 'length_km'].sum():.2f}")
    print(f"[CHECK] 可通行道路长度 km：{roads.loc[roads['closed'] == 0, 'length_km'].sum():.2f}")

    return roads


# =========================================================
# 8. 输出道路与统计
# =========================================================

def export_outputs(roads):
    print("\n[EXPORT] 输出灾后道路结果 ...")

    # 控制输出字段名长度，适配 Shapefile 和 ArcGIS 10.8
    keep_fields = [
        "road_id",
        "road_cls",
        "bridge_f",
        "tunnel_f",
        "length_m",
        "length_km",
        "speed_pre",
        "min_pre",
        "slope_mean",
        "dist_epi_m",
        "epi_risk",
        "slope_risk",
        "struct_r",
        "road_risk",
        "damage",
        "dam_cls",
        "closed",
        "speed_post",
        "min_post",
        "geometry"
    ]

    # 只保留存在字段
    keep_fields = [f for f in keep_fields if f in roads.columns]

    roads_out = roads[keep_fields].copy()

    roads_post_path = VECTOR_OUT / "roads_postquake.shp"
    roads_closed_path = VECTOR_OUT / "roads_closed.shp"
    roads_access_path = VECTOR_OUT / "roads_accessible.shp"

    export_gdf(roads_out, roads_post_path)

    closed_gdf = roads_out[roads_out["closed"] == 1].copy()
    access_gdf = roads_out[roads_out["closed"] == 0].copy()

    if len(closed_gdf) > 0:
        export_gdf(closed_gdf, roads_closed_path)
    else:
        print("[WARN] 没有中断道路，未输出 roads_closed.shp。")

    if len(access_gdf) > 0:
        export_gdf(access_gdf, roads_access_path)
    else:
        print("[WARN] 没有可通行道路，未输出 roads_accessible.shp。")

    # 统计表
    total_count = len(roads_out)
    closed_count = int((roads_out["closed"] == 1).sum())
    access_count = int((roads_out["closed"] == 0).sum())

    total_len = roads_out["length_km"].sum()
    closed_len = roads_out.loc[roads_out["closed"] == 1, "length_km"].sum()
    access_len = roads_out.loc[roads_out["closed"] == 0, "length_km"].sum()

    summary = pd.DataFrame([
        {"item": "total_roads", "value": total_count},
        {"item": "closed_roads", "value": closed_count},
        {"item": "accessible_roads", "value": access_count},
        {"item": "closed_ratio_count", "value": closed_count / total_count if total_count > 0 else np.nan},
        {"item": "total_length_km", "value": total_len},
        {"item": "closed_length_km", "value": closed_len},
        {"item": "accessible_length_km", "value": access_len},
        {"item": "closed_ratio_length", "value": closed_len / total_len if total_len > 0 else np.nan},
        {"item": "bridge_count", "value": int(roads_out["bridge_f"].sum())},
        {"item": "tunnel_count", "value": int(roads_out["tunnel_f"].sum())},
    ])

    by_damage = roads_out.groupby("dam_cls").agg(
        road_count=("road_id", "count"),
        length_km=("length_km", "sum"),
        closed_count=("closed", "sum")
    ).reset_index()

    by_class = roads_out.groupby("road_cls").agg(
        road_count=("road_id", "count"),
        length_km=("length_km", "sum"),
        closed_count=("closed", "sum")
    ).reset_index()

    excel_path = TABLE_OUT / "road_damage_statistics.xlsx"

    with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="summary", index=False)
        by_damage.to_excel(writer, sheet_name="by_damage", index=False)
        by_class.to_excel(writer, sheet_name="by_road_class", index=False)

    print(f"[OUT] {excel_path}")

    return roads_post_path, closed_gdf, access_gdf, summary


# =========================================================
# 9. 检查报告
# =========================================================

def write_check_report(roads, roads_post_path):
    print("\n[REPORT] 生成第二步检查报告 ...")

    checks = []

    def add(item, status, detail):
        checks.append({
            "item": item,
            "status": status,
            "detail": detail
        })

    add("roads_postquake.shp", "OK" if Path(roads_post_path).exists() else "ERROR", str(roads_post_path))
    add("closed 字段", "OK" if "closed" in roads.columns else "ERROR", "closed 将作为 Network Dataset Restriction")
    add("min_post 字段", "OK" if "min_post" in roads.columns else "ERROR", "min_post 将作为 Network Dataset Cost")
    add("可通行道路", "OK" if (roads["closed"] == 0).sum() > 0 else "ERROR", f"数量：{int((roads['closed'] == 0).sum())}")
    add("中断道路", "OK" if (roads["closed"] == 1).sum() > 0 else "WARN", f"数量：{int((roads['closed'] == 1).sum())}")

    invalid_min_post = roads["min_post"].isna().sum()
    add("min_post 空值", "OK" if invalid_min_post == 0 else "ERROR", f"空值数量：{int(invalid_min_post)}")

    invalid_speed = (roads["speed_post"] < 0).sum()
    add("speed_post 异常", "OK" if invalid_speed == 0 else "ERROR", f"负值数量：{int(invalid_speed)}")

    total_len = roads["length_km"].sum()
    closed_len = roads.loc[roads["closed"] == 1, "length_km"].sum()
    closed_ratio = closed_len / total_len if total_len > 0 else np.nan

    if closed_ratio >= 0.95:
        add("中断比例", "WARN", f"中断长度比例过高：{closed_ratio:.2%}，可能导致网络过度破碎")
    else:
        add("中断比例", "OK", f"中断长度比例：{closed_ratio:.2%}")

    ready = (
        Path(roads_post_path).exists() and
        "closed" in roads.columns and
        "min_post" in roads.columns and
        (roads["closed"] == 0).sum() > 0 and
        invalid_min_post == 0 and
        invalid_speed == 0
    )

    add(
        "是否可以进入第三步",
        "YES" if ready else "NO",
        "可以进入 ArcGIS 10.8 建立 Network Dataset" if ready else "请先修复 ERROR 项"
    )

    report = pd.DataFrame(checks)
    report_path = TABLE_OUT / "step02_check_report.xlsx"
    report.to_excel(report_path, index=False)

    print(f"[OUT] {report_path}")

    print("\n==============================")
    print("第二步检查结论")
    print("==============================")
    for _, row in report.iterrows():
        print(f"{row['item']}：{row['status']} | {row['detail']}")

    if ready:
        print("\n[CONCLUSION] 第二阶段完成，可以进入第三步：Build Network Dataset。")
        print("ArcGIS Network Dataset 设置：")
        print("  Cost Attribute：min_post")
        print("  Restriction：closed = 1")
    else:
        print("\n[CONCLUSION] 第二阶段尚未完全通过，请先修复 ERROR 项。")

    return report


# =========================================================
# 10. 主程序
# =========================================================

def main():
    roads, boundary, eq_point = load_inputs()

    slope_path = build_slope_raster()

    roads = assign_road_slope(roads, slope_path)

    roads = build_damage_fields(roads, eq_point)

    roads_post_path, closed_gdf, access_gdf, summary = export_outputs(roads)

    write_check_report(roads, roads_post_path)

    print("\n==========================================")
    print("02 灾后道路重建完成")
    print("==========================================")


if __name__ == "__main__":
    main()