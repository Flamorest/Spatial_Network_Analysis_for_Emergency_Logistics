# -*- coding: utf-8 -*-
r"""
01 数据预处理脚本

功能：
1. 检查输入数据
2. 统一投影
3. 裁剪道路
4. 清理道路字段
5. 裁剪 / 重投影 DEM、built、POP
6. 将 POP 聚合为 1km 人口需求点
7. 检查主仓库与候选分发点
8. 输出第一步检查报告

运行环境：
C:\pyenvs\geo311\Scripts\python.exe

运行方式：
C:\pyenvs\geo311\Scripts\activate
python C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\4\01_prepare_data_py311.py
"""

import os
import glob
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.mask import mask
from rasterio.warp import calculate_default_transform, reproject, Resampling
from rasterio.features import geometry_mask
from shapely.geometry import Point

warnings.filterwarnings("ignore")


# =========================================================
# 0. 路径参数
# =========================================================

BASE_DIR = Path(r"C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\4")

BOUNDARY_PATH = BASE_DIR / "linshui_bountry.shp"

ROAD_DIR = BASE_DIR / "road"

DEM_RAW = Path(r"C:\Users\sunsh\Desktop\Yan_SecondS\四下_规划新技术\3\Extract_tif301.tif")
BUILT_RAW = BASE_DIR / "linshui_built1.tif"
POP_RAW = BASE_DIR / "POP.tif"

WAREHOUSE_RAW = BASE_DIR / "linshui_government.shp"
TOWN_RAW = BASE_DIR / "town.shp"

OUT_DIR = BASE_DIR / "01_prepare_outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)

VECTOR_OUT = OUT_DIR / "vector"
RASTER_OUT = OUT_DIR / "raster"
TABLE_OUT = OUT_DIR / "tables"

VECTOR_OUT.mkdir(parents=True, exist_ok=True)
RASTER_OUT.mkdir(parents=True, exist_ok=True)
TABLE_OUT.mkdir(parents=True, exist_ok=True)


# =========================================================
# 1. 关键参数
# =========================================================

# 如果研究区边界已经是米制投影，就沿用边界 CRS。
# 如果边界是经纬度，则自动转为 UTM 48N。
# 邻水县在四川广安，UTM 48N 可用于课程作业计算距离。
FALLBACK_PROJECTED_CRS = "EPSG:32648"

# POP 聚合网格大小，单位：米
POP_GRID_SIZE = 1000

# 只保留人口大于该值的需求点
POP_MIN_VALUE = 0.0

# 道路速度表，单位 km/h
SPEED_TABLE = {
    "motorway": 60,
    "motorway_link": 40,
    "trunk": 50,
    "trunk_link": 35,
    "primary": 45,
    "primary_link": 30,
    "secondary": 35,
    "secondary_link": 25,
    "tertiary": 25,
    "tertiary_link": 20,
    "residential": 20,
    "unclassified": 15,
    "service": 12,
    "track": 10,
    "living_street": 10,
    "road": 15,
}

DEFAULT_SPEED = 15


# =========================================================
# 2. 通用函数
# =========================================================

def check_path(path, name):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"[ERROR] {name} 不存在：{path}")
    print(f"[OK] {name}：{path}")
    return path


def read_vector(path, name):
    print(f"\n[READ] {name}")
    gdf = gpd.read_file(path)
    if gdf.empty:
        raise ValueError(f"[ERROR] {name} 为空：{path}")

    if gdf.crs is None:
        raise ValueError(f"[ERROR] {name} 缺少 CRS，请先在 ArcGIS 中定义投影：{path}")

    print(f"  要素数：{len(gdf)}")
    print(f"  CRS：{gdf.crs}")
    return gdf


def get_target_crs(boundary_gdf):
    crs = boundary_gdf.crs

    try:
        if crs.is_projected:
            print(f"\n[CRS] 研究区边界为投影坐标，沿用：{crs}")
            return crs
        else:
            print(f"\n[CRS] 研究区边界为地理坐标，改用：{FALLBACK_PROJECTED_CRS}")
            return FALLBACK_PROJECTED_CRS
    except Exception:
        print(f"\n[CRS] 无法判断边界 CRS 类型，改用：{FALLBACK_PROJECTED_CRS}")
        return FALLBACK_PROJECTED_CRS


def safe_to_crs(gdf, crs, name):
    if gdf.crs != crs:
        print(f"  {name} 重投影到：{crs}")
        return gdf.to_crs(crs)
    return gdf


def repair_vector(gdf):
    gdf = gdf[gdf.geometry.notnull()].copy()
    gdf = gdf[~gdf.geometry.is_empty].copy()

    # 对线要素不做 buffer(0)，避免改变几何
    return gdf


def clip_vector(gdf, boundary_gdf, name):
    print(f"  裁剪 {name} ...")
    boundary_union = boundary_gdf.geometry.unary_union

    # 先用 bbox 过滤，减少计算量
    minx, miny, maxx, maxy = boundary_union.bounds
    gdf2 = gdf.cx[minx:maxx, miny:maxy].copy()

    gdf2 = gdf2[gdf2.intersects(boundary_union)].copy()
    if gdf2.empty:
        raise ValueError(f"[ERROR] {name} 裁剪后为空，请检查坐标系或范围。")

    gdf2["geometry"] = gdf2.geometry.intersection(boundary_union)
    gdf2 = gdf2[gdf2.geometry.notnull()].copy()
    gdf2 = gdf2[~gdf2.geometry.is_empty].copy()

    print(f"  裁剪后要素数：{len(gdf2)}")
    return gdf2


def find_road_shps(road_dir):
    road_dir = Path(road_dir)
    shp_list = glob.glob(str(road_dir / "*.shp"))

    if not shp_list:
        shp_list = glob.glob(str(road_dir / "**" / "*.shp"), recursive=True)

    if not shp_list:
        raise FileNotFoundError(f"[ERROR] 道路文件夹中没有找到 shp：{road_dir}")

    print(f"\n[ROAD] 找到道路 shp 数量：{len(shp_list)}")
    for p in shp_list:
        print(f"  - {p}")
    return shp_list


def normalize_bool_tf(value):
    if pd.isna(value):
        return 0

    s = str(value).strip().upper()
    if s in ["T", "TRUE", "1", "Y", "YES"]:
        return 1
    return 0


def choose_existing_field(gdf, candidates):
    fields_lower = {c.lower(): c for c in gdf.columns}
    for c in candidates:
        if c.lower() in fields_lower:
            return fields_lower[c.lower()]
    return None


def export_gdf(gdf, path, encoding="UTF-8"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # Shapefile 字段名长度有限，所以输出前不做太多长字段
    gdf.to_file(path, driver="ESRI Shapefile", encoding=encoding)
    print(f"[OUT] {path}")


def reproject_and_clip_raster(src_path, boundary_gdf_target, out_path, target_crs, resampling=Resampling.nearest):
    """
    将栅格重投影到 target_crs，并裁剪到边界范围。
    """
    src_path = Path(src_path)
    out_path = Path(out_path)

    print(f"\n[RASTER] 处理栅格：{src_path.name}")

    if not src_path.exists():
        raise FileNotFoundError(f"[ERROR] 栅格不存在：{src_path}")

    with rasterio.open(src_path) as src:
        if src.crs is None:
            raise ValueError(f"[ERROR] 栅格缺少 CRS，请先定义投影：{src_path}")

        dst_crs = target_crs

        transform, width, height = calculate_default_transform(
            src.crs,
            dst_crs,
            src.width,
            src.height,
            *src.bounds
        )

        kwargs = src.meta.copy()
        kwargs.update({
            "crs": dst_crs,
            "transform": transform,
            "width": width,
            "height": height,
            "compress": "lzw"
        })

        temp_path = out_path.with_name(out_path.stem + "_reproject_temp.tif")

        with rasterio.open(temp_path, "w", **kwargs) as dst:
            for i in range(1, src.count + 1):
                reproject(
                    source=rasterio.band(src, i),
                    destination=rasterio.band(dst, i),
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=transform,
                    dst_crs=dst_crs,
                    resampling=resampling
                )

    # 裁剪
    boundary_shapes = [geom for geom in boundary_gdf_target.geometry]

    with rasterio.open(temp_path) as src2:
        out_image, out_transform = mask(src2, boundary_shapes, crop=True)
        out_meta = src2.meta.copy()
        out_meta.update({
            "height": out_image.shape[1],
            "width": out_image.shape[2],
            "transform": out_transform,
            "compress": "lzw"
        })

        with rasterio.open(out_path, "w", **out_meta) as dst:
            dst.write(out_image)

    try:
        os.remove(temp_path)
    except Exception:
        pass

    print(f"[OUT] {out_path}")
    return out_path


# =========================================================
# 3. 读取与检查输入
# =========================================================

def load_inputs():
    check_path(BOUNDARY_PATH, "研究区边界")
    check_path(ROAD_DIR, "道路文件夹")
    check_path(DEM_RAW, "原始 DEM")
    check_path(BUILT_RAW, "built 栅格")
    check_path(POP_RAW, "POP 栅格")
    check_path(WAREHOUSE_RAW, "主仓库点")
    check_path(TOWN_RAW, "候选分发点")

    boundary = read_vector(BOUNDARY_PATH, "研究区边界")
    target_crs = get_target_crs(boundary)

    boundary = safe_to_crs(boundary, target_crs, "研究区边界")
    boundary = repair_vector(boundary)

    return boundary, target_crs


# =========================================================
# 4. 道路预处理
# =========================================================

def prepare_roads(boundary, target_crs):
    shp_list = find_road_shps(ROAD_DIR)

    road_parts = []

    for shp in shp_list:
        gdf = read_vector(shp, f"道路：{Path(shp).name}")
        gdf = repair_vector(gdf)
        gdf = safe_to_crs(gdf, target_crs, f"道路：{Path(shp).name}")

        # 只保留线要素
        gdf = gdf[gdf.geometry.geom_type.isin(["LineString", "MultiLineString"])].copy()
        if not gdf.empty:
            road_parts.append(gdf)

    if not road_parts:
        raise ValueError("[ERROR] 没有可用的线状道路要素。")

    roads = pd.concat(road_parts, ignore_index=True)
    roads = gpd.GeoDataFrame(roads, geometry="geometry", crs=target_crs)

    roads = clip_vector(roads, boundary, "道路")

    # 统一道路等级字段
    fclass_field = choose_existing_field(roads, ["fclass_", "fclass", "highway", "type", "class"])
    if fclass_field is None:
        raise ValueError("[ERROR] 道路数据中找不到道路等级字段，例如 fclass / fclass_ / highway。")

    roads["road_cls"] = roads[fclass_field].astype(str).str.strip().str.lower()

    # 过滤明显不适合车辆通行的道路类型
    remove_classes = [
        "footway", "pedestrian", "cycleway", "bridleway",
        "steps", "path"
    ]
    before = len(roads)
    roads = roads[~roads["road_cls"].isin(remove_classes)].copy()
    after = len(roads)
    print(f"\n[ROAD] 删除非机动车/步行道路：{before - after} 条，保留：{after} 条")

    # 桥梁、隧道字段
    bridge_field = choose_existing_field(roads, ["bridge"])
    tunnel_field = choose_existing_field(roads, ["tunnel"])
    oneway_field = choose_existing_field(roads, ["oneway"])

    roads["bridge_f"] = roads[bridge_field].apply(normalize_bool_tf) if bridge_field else 0
    roads["tunnel_f"] = roads[tunnel_field].apply(normalize_bool_tf) if tunnel_field else 0

    if oneway_field:
        roads["oneway_v"] = roads[oneway_field].astype(str)
    else:
        roads["oneway_v"] = ""

    # 重新计算长度
    roads["length_m"] = roads.geometry.length
    roads["length_km"] = roads["length_m"] / 1000.0

    # 赋震前速度
    roads["speed_pre"] = roads["road_cls"].map(SPEED_TABLE).fillna(DEFAULT_SPEED).astype(float)

    # 震前分钟
    roads["min_pre"] = roads["length_km"] / roads["speed_pre"] * 60.0

    # road_id
    roads = roads.reset_index(drop=True)
    roads["road_id"] = roads.index + 1

    # 控制字段，方便后续 ArcGIS 使用
    keep_fields = [
        "road_id",
        "road_cls",
        "bridge_f",
        "tunnel_f",
        "oneway_v",
        "length_m",
        "length_km",
        "speed_pre",
        "min_pre",
        "geometry"
    ]
    roads_out = roads[keep_fields].copy()

    out_path = VECTOR_OUT / "roads_clean.shp"
    export_gdf(roads_out, out_path)

    # 输出道路类型统计
    road_stat = roads_out.groupby("road_cls").agg(
        road_count=("road_id", "count"),
        length_km=("length_km", "sum")
    ).reset_index()
    road_stat.to_excel(TABLE_OUT / "road_class_statistics.xlsx", index=False)

    print(f"[OUT] {TABLE_OUT / 'road_class_statistics.xlsx'}")

    return roads_out


# =========================================================
# 5. 点数据预处理：主仓库、候选点
# =========================================================

def prepare_points(boundary, target_crs):
    warehouse = read_vector(WAREHOUSE_RAW, "主仓库点")
    warehouse = repair_vector(warehouse)
    warehouse = safe_to_crs(warehouse, target_crs, "主仓库点")
    warehouse = clip_vector(warehouse, boundary, "主仓库点")

    if len(warehouse) != 1:
        print(f"[WARN] 主仓库点数量为 {len(warehouse)}，建议最终只保留 1 个。")

    warehouse = warehouse.reset_index(drop=True)
    warehouse["wh_id"] = warehouse.index + 1
    warehouse["wh_name"] = "Dingping_Main_Warehouse"
    warehouse["node_type"] = "warehouse"

    warehouse_out = warehouse[["wh_id", "wh_name", "node_type", "geometry"]].copy()
    export_gdf(warehouse_out, VECTOR_OUT / "main_warehouse.shp")

    towns = read_vector(TOWN_RAW, "候选分发点")
    towns = repair_vector(towns)
    towns = safe_to_crs(towns, target_crs, "候选分发点")
    towns = clip_vector(towns, boundary, "候选分发点")

    # 镇名字段尝试识别
    name_field = choose_existing_field(towns, ["town", "name", "town_name", "Name", "名称", "乡镇名", "镇名"])

    towns = towns.reset_index(drop=True)
    towns["hub_id"] = towns.index + 1
    if name_field:
        towns["hub_name"] = towns[name_field].astype(str)
    else:
        towns["hub_name"] = ["hub_{:02d}".format(i) for i in towns["hub_id"]]

    towns["is_candi"] = 1
    towns["node_type"] = "candidate_hub"

    towns_out = towns[["hub_id", "hub_name", "is_candi", "node_type", "geometry"]].copy()
    export_gdf(towns_out, VECTOR_OUT / "candidate_hubs.shp")

    print(f"\n[CHECK] 候选分发点数量：{len(towns_out)}")
    if len(towns_out) < 3:
        print("[WARN] 候选分发点少于 3 个，后续 K=3 选址会失败。")

    return warehouse_out, towns_out


# =========================================================
# 6. 栅格预处理
# =========================================================

def prepare_rasters(boundary, target_crs):
    dem_clip = reproject_and_clip_raster(
        DEM_RAW,
        boundary,
        RASTER_OUT / "dem_clip_projected.tif",
        target_crs,
        resampling=Resampling.bilinear
    )

    built_clip = reproject_and_clip_raster(
        BUILT_RAW,
        boundary,
        RASTER_OUT / "built_clip_projected.tif",
        target_crs,
        resampling=Resampling.nearest
    )

    pop_clip = reproject_and_clip_raster(
        POP_RAW,
        boundary,
        RASTER_OUT / "pop_clip_projected.tif",
        target_crs,
        resampling=Resampling.bilinear
    )

    return dem_clip, built_clip, pop_clip


# =========================================================
# 7. POP 转 1km 人口需求点
# =========================================================

def make_pop_demand_points(pop_raster, boundary, target_crs):
    print("\n[POP] 开始生成 1km 人口需求点 ...")

    boundary_union = boundary.geometry.unary_union
    minx, miny, maxx, maxy = boundary_union.bounds

    # 以研究区左下角作为 1km 网格起点
    x0 = math.floor(minx / POP_GRID_SIZE) * POP_GRID_SIZE
    y0 = math.floor(miny / POP_GRID_SIZE) * POP_GRID_SIZE

    agg = {}

    with rasterio.open(pop_raster) as src:
        band = src.read(1, masked=True)
        transform = src.transform
        nodata = src.nodata

        arr = band.filled(np.nan).astype("float64")

        # 去除无效值
        valid = np.isfinite(arr) & (arr > POP_MIN_VALUE)

        rows, cols = np.where(valid)

        print(f"  POP 有效像元数：{len(rows)}")

        for r, c in zip(rows, cols):
            pop_val = arr[r, c]
            if pop_val <= POP_MIN_VALUE:
                continue

            x, y = rasterio.transform.xy(transform, r, c, offset="center")

            # 保证在县域边界内
            pt = Point(x, y)
            if not boundary_union.contains(pt):
                continue

            gx = int(math.floor((x - x0) / POP_GRID_SIZE))
            gy = int(math.floor((y - y0) / POP_GRID_SIZE))

            key = (gx, gy)
            agg[key] = agg.get(key, 0.0) + float(pop_val)

    records = []
    geometries = []

    demand_id = 1
    for (gx, gy), pop_sum in agg.items():
        cx = x0 + (gx + 0.5) * POP_GRID_SIZE
        cy = y0 + (gy + 0.5) * POP_GRID_SIZE
        pt = Point(cx, cy)

        if not boundary_union.contains(pt):
            # 如果中心点刚好落在边界外，则用相交判断补救
            # 简化处理：跳过边界外中心点
            continue

        records.append({
            "demand_id": demand_id,
            "pop": pop_sum,
            "grid_x": gx,
            "grid_y": gy
        })
        geometries.append(pt)
        demand_id += 1

    if not records:
        raise ValueError("[ERROR] 未生成任何 POP 需求点，请检查 POP 栅格和边界。")

    demand_gdf = gpd.GeoDataFrame(records, geometry=geometries, crs=target_crs)

    out_path = VECTOR_OUT / "pop_demand_points_1km.shp"
    export_gdf(demand_gdf, out_path)

    demand_gdf.drop(columns="geometry").to_excel(
        TABLE_OUT / "pop_demand_points_1km_table.xlsx",
        index=False
    )

    print(f"[CHECK] POP 需求点数量：{len(demand_gdf)}")
    print(f"[CHECK] POP 需求总人口：{demand_gdf['pop'].sum():.2f}")

    return demand_gdf


# =========================================================
# 8. 输出检查报告
# =========================================================

def write_check_report(boundary, roads, warehouse, towns, demand_gdf, target_crs):
    print("\n[REPORT] 生成第一步检查报告 ...")

    rows = []

    def add(item, status, detail):
        rows.append({
            "item": item,
            "status": status,
            "detail": detail
        })

    add("研究区边界", "OK", f"要素数：{len(boundary)}；CRS：{target_crs}")
    add("道路清理", "OK", f"道路数：{len(roads)}；总长度 km：{roads['length_km'].sum():.2f}")
    add("桥梁字段", "OK", f"bridge_f=1 数量：{int(roads['bridge_f'].sum())}")
    add("隧道字段", "OK", f"tunnel_f=1 数量：{int(roads['tunnel_f'].sum())}")
    add("主仓库", "OK" if len(warehouse) >= 1 else "ERROR", f"主仓库点数量：{len(warehouse)}")
    add("候选分发点", "OK" if len(towns) >= 3 else "ERROR", f"候选点数量：{len(towns)}")
    add("POP 需求点", "OK" if len(demand_gdf) > 0 else "ERROR", f"需求点数量：{len(demand_gdf)}；总人口：{demand_gdf['pop'].sum():.2f}")
    add("DEM", "OK", str(RASTER_OUT / "dem_clip_projected.tif"))
    add("built", "OK", str(RASTER_OUT / "built_clip_projected.tif"))
    add("POP raster", "OK", str(RASTER_OUT / "pop_clip_projected.tif"))

    # 是否可以进入第二步
    ready = (
        len(roads) > 0 and
        len(warehouse) >= 1 and
        len(towns) >= 3 and
        len(demand_gdf) > 0
    )

    add("是否可以进入第二步", "YES" if ready else "NO",
        "可以进行灾后道路重建：生成 min_post + closed" if ready else "请先修复 ERROR 项")

    report = pd.DataFrame(rows)
    report_path = TABLE_OUT / "step01_check_report.xlsx"
    report.to_excel(report_path, index=False)

    print(f"[OUT] {report_path}")

    print("\n==============================")
    print("第一步检查结论")
    print("==============================")
    for _, row in report.iterrows():
        print(f"{row['item']}：{row['status']} | {row['detail']}")

    if ready:
        print("\n[CONCLUSION] 第一阶段基本完成，可以进入第二步：灾后道路重建。")
    else:
        print("\n[CONCLUSION] 第一阶段尚未完成，请先修复 ERROR 项。")


# =========================================================
# 9. 主程序
# =========================================================

def main():
    print("==========================================")
    print("01 数据预处理开始")
    print("==========================================")

    boundary, target_crs = load_inputs()

    # 输出边界
    export_gdf(boundary, VECTOR_OUT / "county_boundary_projected.shp")

    roads = prepare_roads(boundary, target_crs)

    warehouse, towns = prepare_points(boundary, target_crs)

    dem_clip, built_clip, pop_clip = prepare_rasters(boundary, target_crs)

    demand_gdf = make_pop_demand_points(pop_clip, boundary, target_crs)

    write_check_report(boundary, roads, warehouse, towns, demand_gdf, target_crs)

    print("\n==========================================")
    print("01 数据预处理完成")
    print("==========================================")


if __name__ == "__main__":
    main()