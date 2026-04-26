# -*- coding: utf-8 -*-
r"""
06b 生成 PPT 用图片和表格

运行环境：
Python 3.11 / geo311

运行方式：
C:\pyenvs\geo311\Scripts\activate
python C:\Users\sunsh\Desktop\06b_make_ppt_maps_tables_v2_py311.py
"""

from pathlib import Path
import warnings

import pandas as pd
import geopandas as gpd
import matplotlib.pyplot as plt

warnings.filterwarnings("ignore")


# =========================================================
# 0. 路径
# =========================================================

BASE_DIR = Path(r"C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\4")

OUT_DIR = BASE_DIR / "06_service_route_outputs_v2"
PPT_DIR = OUT_DIR / "ppt_exports"
SHP_DIR = PPT_DIR / "shp"
TABLE_DIR = PPT_DIR / "tables"
FIG_DIR = PPT_DIR / "figures"

FIG_DIR.mkdir(parents=True, exist_ok=True)


# =========================================================
# 1. 图层路径
# =========================================================

BOUNDARY = SHP_DIR / "county_boundary_projected.shp"
ROADS_ACCESSIBLE = SHP_DIR / "roads_accessible_v2.shp"
ROADS_CLOSED = SHP_DIR / "roads_closed_v2.shp"

DEMAND_CLASS = SHP_DIR / "demand_access_class_v2.shp"
HUBS = SHP_DIR / "selected_hubs_k3_v2.shp"
WAREHOUSE = SHP_DIR / "main_warehouse.shp"
SUPPLY = SHP_DIR / "supply_origins_v2.shp"

SERVICE_AREA = SHP_DIR / "service_area_120_240_v2.shp"
WH_ROUTES = SHP_DIR / "warehouse_to_hubs_routes_v2.shp"
REP_DEMANDS = SHP_DIR / "representative_demand_points_v2.shp"
REP_ROUTES = SHP_DIR / "representative_ground_routes_v2.shp"

OD_SUMMARY = BASE_DIR / "05_od_classify_outputs_v2" / "od_access_summary_v2.csv"
LA_SUMMARY = BASE_DIR / "04_location_allocation_outputs_v2" / "la_summary_k3.csv"
HUB_TIME_SUMMARY = BASE_DIR / "04_location_allocation_outputs_v2" / "selected_hubs_time_summary_k3.csv"

ROUTE_SUMMARY = TABLE_DIR / "route_time_summary_v2.csv"
SA_SUMMARY = TABLE_DIR / "service_area_summary_v2.csv"
BASIC_SUMMARY = TABLE_DIR / "service_route_basic_summary_v2.csv"

OUT_XLSX = PPT_DIR / "PPT_06_summary_tables_v2.xlsx"


# =========================================================
# 2. 通用函数
# =========================================================

def read_gdf(path, name, required=True):
    path = Path(path)
    if not path.exists():
        if required:
            raise FileNotFoundError(f"[ERROR] {name} 不存在：{path}")
        print(f"[WARN] {name} 不存在，跳过：{path}")
        return None

    gdf = gpd.read_file(path)
    print(f"[OK] {name}: {path}, rows={len(gdf)}")
    return gdf


def read_csv_safe(path, name):
    path = Path(path)
    if not path.exists():
        print(f"[WARN] {name} 不存在，跳过：{path}")
        return None

    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        df = pd.read_csv(path, encoding="gbk")

    print(f"[OK] {name}: {path}, rows={len(df)}")
    return df


def to_crs_like(gdf, base_gdf):
    if gdf is None:
        return None

    if gdf.crs is None or base_gdf.crs is None:
        return gdf

    if gdf.crs != base_gdf.crs:
        return gdf.to_crs(base_gdf.crs)

    return gdf


def set_cn_font():
    plt.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "Arial Unicode MS",
        "DejaVu Sans"
    ]
    plt.rcParams["axes.unicode_minus"] = False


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


def label_points(ax, gdf, name_candidates, fontsize=8):
    if gdf is None or len(gdf) == 0:
        return

    name_field = None
    lower_cols = {c.lower(): c for c in gdf.columns}

    for c in name_candidates:
        if c.lower() in lower_cols:
            name_field = lower_cols[c.lower()]
            break

    if name_field is None:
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

        txt = str(row[name_field])
        if txt and txt.lower() != "nan":
            ax.text(x, y, txt, fontsize=fontsize, ha="left", va="bottom")


# =========================================================
# 3. 读取图层
# =========================================================

def load_layers():
    boundary = read_gdf(BOUNDARY, "县域边界")

    roads_access = read_gdf(ROADS_ACCESSIBLE, "可通行道路", required=False)
    roads_closed = read_gdf(ROADS_CLOSED, "中断道路", required=False)
    demand = read_gdf(DEMAND_CLASS, "需求点分类")
    hubs = read_gdf(HUBS, "选中分发点")
    warehouse = read_gdf(WAREHOUSE, "主仓库")

    service_area = read_gdf(SERVICE_AREA, "服务区", required=False)
    wh_routes = read_gdf(WH_ROUTES, "主仓库到分发点路径", required=False)
    rep_demands = read_gdf(REP_DEMANDS, "代表性需求点", required=False)
    rep_routes = read_gdf(REP_ROUTES, "代表性地面路径", required=False)
    supply = read_gdf(SUPPLY, "供给点", required=False)

    for name, gdf in [
        ("roads_access", roads_access),
        ("roads_closed", roads_closed),
        ("demand", demand),
        ("hubs", hubs),
        ("warehouse", warehouse),
        ("service_area", service_area),
        ("wh_routes", wh_routes),
        ("rep_demands", rep_demands),
        ("rep_routes", rep_routes),
        ("supply", supply)
    ]:
        if gdf is not None:
            locals()[name] = to_crs_like(gdf, boundary)

    roads_access = to_crs_like(roads_access, boundary)
    roads_closed = to_crs_like(roads_closed, boundary)
    demand = to_crs_like(demand, boundary)
    hubs = to_crs_like(hubs, boundary)
    warehouse = to_crs_like(warehouse, boundary)
    service_area = to_crs_like(service_area, boundary)
    wh_routes = to_crs_like(wh_routes, boundary)
    rep_demands = to_crs_like(rep_demands, boundary)
    rep_routes = to_crs_like(rep_routes, boundary)
    supply = to_crs_like(supply, boundary)

    return {
        "boundary": boundary,
        "roads_access": roads_access,
        "roads_closed": roads_closed,
        "demand": demand,
        "hubs": hubs,
        "warehouse": warehouse,
        "service_area": service_area,
        "wh_routes": wh_routes,
        "rep_demands": rep_demands,
        "rep_routes": rep_routes,
        "supply": supply
    }


# =========================================================
# 4. 图 1：可达性分型图
# =========================================================

def plot_access_class_map(layers):
    boundary = layers["boundary"]
    roads_access = layers["roads_access"]
    roads_closed = layers["roads_closed"]
    demand = layers["demand"]
    hubs = layers["hubs"]
    warehouse = layers["warehouse"]

    fig, ax = plt.subplots(figsize=(10, 10))

    boundary.plot(ax=ax, facecolor="none", edgecolor="black", linewidth=1.2)

    if roads_access is not None:
        roads_access.plot(ax=ax, color="#c7c7c7", linewidth=0.25, alpha=0.7)

    if roads_closed is not None:
        roads_closed.plot(ax=ax, color="#d7191c", linewidth=0.6, alpha=0.9)

    if "access_cls" not in demand.columns:
        raise ValueError("[ERROR] demand_access_class_v2 中缺少 access_cls 字段")

    color_map = {
        "I": "#2ca25f",
        "II": "#feb24c",
        "LOW": "#756bb1",
        "III": "#de2d26"
    }

    label_map = {
        "I": "I类：2h内地面可达",
        "II": "II类：2–4h地面可达",
        "LOW": "LOW：超4h低效可达",
        "III": "III类：地面无路径"
    }

    for cls in ["III", "LOW", "II", "I"]:
        sub = demand[demand["access_cls"].astype(str) == cls]
        if len(sub) > 0:
            sub.plot(
                ax=ax,
                color=color_map.get(cls, "gray"),
                markersize=8,
                alpha=0.75,
                label=label_map.get(cls, cls)
            )

    hubs.plot(ax=ax, color="#08519c", markersize=80, marker="o", edgecolor="white", linewidth=0.8, label="地面分发点")
    warehouse.plot(ax=ax, color="black", markersize=120, marker="*", label="主仓库")

    label_points(ax, hubs, ["Name", "hub_name", "town_name", "名称"], fontsize=8)

    ax.legend(loc="lower left", fontsize=8, frameon=True)
    add_title(
        ax,
        "灾后需求点地面可达性分型",
        "I / II / LOW / III 类需求点基于 OD Cost Matrix 计算"
    )

    ax.set_axis_off()
    ax.set_aspect("equal")

    save_fig(fig, FIG_DIR / "06_01_access_class_map_v2.png")


# =========================================================
# 5. 图 2：服务区与地面配送组织图
# =========================================================

def plot_service_area_route_map(layers):
    boundary = layers["boundary"]
    roads_access = layers["roads_access"]
    roads_closed = layers["roads_closed"]
    service_area = layers["service_area"]
    wh_routes = layers["wh_routes"]
    rep_routes = layers["rep_routes"]
    rep_demands = layers["rep_demands"]
    hubs = layers["hubs"]
    warehouse = layers["warehouse"]

    fig, ax = plt.subplots(figsize=(10, 10))

    boundary.plot(ax=ax, facecolor="none", edgecolor="black", linewidth=1.2)

    if service_area is not None and len(service_area) > 0:
        service_area.plot(ax=ax, color="#9ecae1", edgecolor="#3182bd", linewidth=0.8, alpha=0.28)

    if roads_access is not None:
        roads_access.plot(ax=ax, color="#bdbdbd", linewidth=0.22, alpha=0.6)

    if roads_closed is not None:
        roads_closed.plot(ax=ax, color="#d7191c", linewidth=0.6, alpha=0.9)

    if wh_routes is not None and len(wh_routes) > 0:
        wh_routes.plot(ax=ax, color="#08519c", linewidth=2.0, alpha=0.9, label="主仓库→分发点路径")

    if rep_routes is not None and len(rep_routes) > 0:
        rep_routes.plot(ax=ax, color="#31a354", linewidth=1.2, alpha=0.75, label="代表性地面配送路径")

    if rep_demands is not None and len(rep_demands) > 0:
        rep_demands.plot(ax=ax, color="#f03b20", markersize=28, marker="x", label="代表性需求点")

    hubs.plot(ax=ax, color="#08519c", markersize=80, marker="o", edgecolor="white", linewidth=0.8, label="地面分发点")
    warehouse.plot(ax=ax, color="black", markersize=120, marker="*", label="主仓库")

    label_points(ax, hubs, ["Name", "hub_name", "town_name", "名称"], fontsize=8)

    ax.legend(loc="lower left", fontsize=8, frameon=True)

    add_title(
        ax,
        "灾后地面配送组织：服务区与代表性路径",
        "服务区为 120 / 240 min，路径为 Network Analyst 实际路网求解结果"
    )

    ax.set_axis_off()
    ax.set_aspect("equal")

    save_fig(fig, FIG_DIR / "06_02_service_area_route_map_v2.png")


# =========================================================
# 6. 图 3：主仓库—分发点骨架图
# =========================================================

def plot_warehouse_hub_backbone_map(layers):
    boundary = layers["boundary"]
    roads_access = layers["roads_access"]
    roads_closed = layers["roads_closed"]
    wh_routes = layers["wh_routes"]
    hubs = layers["hubs"]
    warehouse = layers["warehouse"]

    fig, ax = plt.subplots(figsize=(10, 10))

    boundary.plot(ax=ax, facecolor="none", edgecolor="black", linewidth=1.2)

    if roads_access is not None:
        roads_access.plot(ax=ax, color="#d9d9d9", linewidth=0.25, alpha=0.7)

    if roads_closed is not None:
        roads_closed.plot(ax=ax, color="#d7191c", linewidth=0.6, alpha=0.85, label="中断道路")

    if wh_routes is not None and len(wh_routes) > 0:
        wh_routes.plot(ax=ax, color="#08519c", linewidth=2.5, alpha=0.95, label="主仓库→分发点")

    hubs.plot(ax=ax, color="#2171b5", markersize=90, marker="o", edgecolor="white", linewidth=0.8, label="地面分发点")
    warehouse.plot(ax=ax, color="black", markersize=140, marker="*", label="主仓库")

    label_points(ax, hubs, ["Name", "hub_name", "town_name", "名称"], fontsize=9)

    ax.legend(loc="lower left", fontsize=8, frameon=True)

    add_title(
        ax,
        "主仓库—地面分发点配送骨架",
        "用于表达县城主仓库向三处分发点的地面干线组织"
    )

    ax.set_axis_off()
    ax.set_aspect("equal")

    save_fig(fig, FIG_DIR / "06_03_warehouse_hub_backbone_v2.png")


# =========================================================
# 7. 生成说明性表格
# =========================================================

def make_ppt_tables():
    print("\n[TABLE] 生成 PPT 说明性表格")

    od_summary = read_csv_safe(OD_SUMMARY, "第五步 OD 分类统计")
    la_summary = read_csv_safe(LA_SUMMARY, "第四步选址总体统计")
    hub_summary = read_csv_safe(HUB_TIME_SUMMARY, "第四步分发点时间统计")
    route_summary = read_csv_safe(ROUTE_SUMMARY, "第六步路径时间统计")
    sa_summary = read_csv_safe(SA_SUMMARY, "第六步服务区统计")
    basic_summary = read_csv_safe(BASIC_SUMMARY, "第六步基础输出统计")

    with pd.ExcelWriter(OUT_XLSX, engine="openpyxl") as writer:
        if od_summary is not None:
            od_summary.to_excel(writer, sheet_name="05_OD分类统计", index=False)

        if la_summary is not None:
            la_summary.to_excel(writer, sheet_name="04_选址总体统计", index=False)

        if hub_summary is not None:
            hub_summary.to_excel(writer, sheet_name="04_分发点时间表", index=False)

        if route_summary is not None:
            route_summary.to_excel(writer, sheet_name="06_路径时间统计", index=False)

        if sa_summary is not None:
            sa_summary.to_excel(writer, sheet_name="06_服务区面积统计", index=False)

        if basic_summary is not None:
            basic_summary.to_excel(writer, sheet_name="06_基础输出统计", index=False)

    print(f"[OUT TABLE] {OUT_XLSX}")


# =========================================================
# 8. 主程序
# =========================================================

def main():
    set_cn_font()

    print("==========================================")
    print("06b 生成 PPT 图片和说明性表格")
    print("==========================================")

    layers = load_layers()

    plot_access_class_map(layers)
    plot_service_area_route_map(layers)
    plot_warehouse_hub_backbone_map(layers)

    make_ppt_tables()

    print("\n==========================================")
    print("06b 完成")
    print("==========================================")
    print(f"PPT 图片目录：{FIG_DIR}")
    print(f"PPT 表格：{OUT_XLSX}")


if __name__ == "__main__":
    main()