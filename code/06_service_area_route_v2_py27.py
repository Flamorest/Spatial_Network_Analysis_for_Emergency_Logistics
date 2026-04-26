# -*- coding: utf-8 -*-
from __future__ import print_function

import os
import csv
import sys
import traceback

reload(sys)
sys.setdefaultencoding("utf-8")

import arcpy


# =========================================================
# 0. 路径参数
# =========================================================

BASE_DIR = u"C:/Users/sunsh/Desktop/Yan_SecondS/四下_规划新技术/4"

NETWORK_DATASET = os.path.join(
    BASE_DIR,
    u"linshui_network_v2.gdb",
    u"transport_fd",
    u"transport_fd_ND"
)

MAIN_WAREHOUSE = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"main_warehouse.shp"
)

SELECTED_HUBS = os.path.join(
    BASE_DIR,
    u"04_location_allocation_outputs_v2",
    u"location_allocation_v2.gdb",
    u"selected_hubs_k3"
)

DEMAND_CLASS = os.path.join(
    BASE_DIR,
    u"05_od_classify_outputs_v2",
    u"od_classify_v2.gdb",
    u"demand_access_class_v2"
)

BOUNDARY = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"county_boundary_projected.shp"
)

ROADS_ACCESSIBLE = os.path.join(
    BASE_DIR,
    u"02_postquake_outputs_v2",
    u"vector",
    u"roads_accessible.shp"
)

ROADS_CLOSED = os.path.join(
    BASE_DIR,
    u"02_postquake_outputs_v2",
    u"vector",
    u"roads_closed.shp"
)

OUT_DIR = os.path.join(BASE_DIR, u"06_service_route_outputs_v2")
OUT_GDB = os.path.join(OUT_DIR, u"service_route_v2.gdb")

PPT_DIR = os.path.join(OUT_DIR, u"ppt_exports")
PPT_SHP_DIR = os.path.join(PPT_DIR, u"shp")
PPT_TABLE_DIR = os.path.join(PPT_DIR, u"tables")

for p in [OUT_DIR, PPT_DIR, PPT_SHP_DIR, PPT_TABLE_DIR]:
    if not os.path.exists(p):
        os.makedirs(p)


# =========================================================
# 1. 分析参数
# =========================================================

IMPEDANCE = "Minutes"
RESTRICTION = "ClosedRoad"

NETWORK_SOURCE_ROAD = "roads_post"
NETWORK_SOURCE_JUNCTION = "transport_fd_ND_Junctions"

SEARCH_CRITERIA = [
    [NETWORK_SOURCE_ROAD, "SHAPE"],
    [NETWORK_SOURCE_JUNCTION, "NONE"]
]

WAREHOUSE_SEARCH_TOLERANCE = "1000 Meters"
HUB_SEARCH_TOLERANCE = "1000 Meters"
DEMAND_SEARCH_TOLERANCE = "1500 Meters"

# 服务区断点：2h / 4h
SA_BREAKS = "120 240"

# 每个供给点、每类需求点抽取代表性点数量
REP_PER_SUPPLY_CLASS = 3

# LOW 类一般数量少，全部保留或最多保留这个数量
REP_LOW_MAX = 20


# =========================================================
# 2. 工具函数
# =========================================================

def msg(text):
    print(text)
    try:
        arcpy.AddMessage(text)
    except Exception:
        pass


def check_exists(path, name):
    if not arcpy.Exists(path):
        raise Exception(u"[ERROR] {} 不存在：{}".format(name, path))
    msg(u"[OK] {}：{}".format(name, path))


def create_gdb_if_needed(gdb_path):
    if not arcpy.Exists(gdb_path):
        parent = os.path.dirname(gdb_path)
        name = os.path.basename(gdb_path)
        arcpy.CreateFileGDB_management(parent, name)
        msg(u"[OK] 创建输出 GDB：{}".format(gdb_path))
    else:
        msg(u"[OK] 输出 GDB 已存在：{}".format(gdb_path))


def safe_delete(path):
    if arcpy.Exists(path):
        arcpy.Delete_management(path)


def count_features(fc):
    return int(arcpy.GetCount_management(fc).getOutput(0))


def field_exists(table, field_name):
    for f in arcpy.ListFields(table):
        if f.name.lower() == field_name.lower():
            return True
    return False


def list_field_names(table):
    return [f.name for f in arcpy.ListFields(table)]


def get_first_existing_field(table, candidates):
    lower_to_real = {}
    for f in arcpy.ListFields(table):
        lower_to_real[f.name.lower()] = f.name

    for c in candidates:
        if c.lower() in lower_to_real:
            return lower_to_real[c.lower()]

    return None


def get_sublayer(na_layer, sublayer_name):
    layers = arcpy.mapping.ListLayers(na_layer)
    for lyr in layers:
        if lyr.name == sublayer_name:
            return lyr
    raise Exception(u"[ERROR] 找不到 NA 子图层：{}".format(sublayer_name))


def copy_sublayer(na_layer, sublayer_name, out_fc):
    lyr = get_sublayer(na_layer, sublayer_name)
    safe_delete(out_fc)
    arcpy.CopyFeatures_management(lyr, out_fc)
    msg(u"[OUT] {}".format(out_fc))
    return out_fc


def to_text(v):
    if v is None:
        return u""
    if isinstance(v, unicode):
        return v.strip()
    return unicode(v).strip()


def to_float(v, default=0.0):
    if v is None:
        return default
    try:
        return float(v)
    except Exception:
        return default


def write_csv(path, rows, headers):
    with open(path, "wb") as f:
        f.write("\xef\xbb\xbf")
        writer = csv.writer(f)

        writer.writerow([
            h.encode("utf-8") if isinstance(h, unicode) else h
            for h in headers
        ])

        for r in rows:
            out = []
            for h in headers:
                v = r.get(h, "")
                if isinstance(v, unicode):
                    v = v.encode("utf-8")
                out.append(v)
            writer.writerow(out)

    msg(u"[OUT] {}".format(path))


def export_to_ppt_shp(in_fc, out_name):
    """
    将 GDB 结果导出为 shapefile，供 Python 3.11 画图使用。
    """
    out_path = os.path.join(PPT_SHP_DIR, out_name + ".shp")

    for ext in [".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx"]:
        p = os.path.join(PPT_SHP_DIR, out_name + ext)
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass

    arcpy.FeatureClassToFeatureClass_conversion(
        in_fc,
        PPT_SHP_DIR,
        out_name + ".shp"
    )

    msg(u"[PPT SHP] {}".format(out_path))
    return out_path


# =========================================================
# 3. Service Area：生成 120 / 240 min 服务区
# =========================================================

def make_service_area_layer():
    layer_name = "SA_v2_Hubs_120_240"

    msg(u"\n[SA] 创建 Service Area 图层：{}".format(layer_name))

    # 关键修正：
    # ArcGIS 10.8 的 MakeServiceAreaLayer_na 参数顺序较敏感。
    # 这里采用最稳写法：只传到 restriction_attribute_name，
    # 不继续传 NO_HIERARCHY / TRIM_POLYS 等后部参数，避免参数错位。
    result = arcpy.MakeServiceAreaLayer_na(
        NETWORK_DATASET,          # in_network_dataset
        layer_name,               # out_network_analysis_layer
        IMPEDANCE,                # impedance_attribute
        "TRAVEL_FROM",            # travel_from_to
        SA_BREAKS,                # default_break_values: 120 240
        "SIMPLE_POLYS",           # polygon_type
        "NO_MERGE",               # merge
        "RINGS",                  # nesting_type
        "NO_LINES",               # line_type
        "OVERLAP",                # overlap
        "NO_SPLIT",               # split
        "",                       # excluded_source_name
        "",                       # accumulate_attribute_name
        "ALLOW_UTURNS",           # UTurn_policy
        RESTRICTION               # restriction_attribute_name: ClosedRoad
    )

    sa_layer = result.getOutput(0)

    msg(u"[OK] Service Area 图层创建完成。")
    return sa_layer


def add_sa_facilities(sa_layer, class_names):
    facilities_name = class_names["Facilities"]

    msg(u"\n[SA] 加载分发点作为 Facilities：{}".format(SELECTED_HUBS))

    fm = arcpy.na.NAClassFieldMappings(sa_layer, facilities_name)

    name_field = get_first_existing_field(
        SELECTED_HUBS,
        ["Name", "hub_name", "town_name", "NAME", "名称"]
    )

    if name_field and "Name" in fm:
        fm["Name"].mappedFieldName = name_field
        msg(u"  Facilities Name 字段映射：{}".format(name_field))

    arcpy.na.AddLocations(
        sa_layer,
        facilities_name,
        SELECTED_HUBS,
        fm,
        HUB_SEARCH_TOLERANCE,
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    fac_layer = get_sublayer(sa_layer, facilities_name)
    msg(u"  Service Area Facilities 加载数量：{}".format(count_features(fac_layer)))


def solve_service_area():
    sa_layer = make_service_area_layer()
    class_names = arcpy.na.GetNAClassNames(sa_layer)

    msg(u"\n[INFO] Service Area 子图层名称：")
    for key in sorted(class_names.keys()):
        msg(u"  {} -> {}".format(key, class_names[key]))

    add_sa_facilities(sa_layer, class_names)

    msg(u"\n[SA] 开始求解 120 / 240 min 服务区 ...")
    arcpy.na.Solve(sa_layer, "SKIP", "TERMINATE")
    msg(u"[OK] Service Area 求解完成。")

    lyr_path = os.path.join(OUT_DIR, "SA_v2_Hubs_120_240.lyr")
    safe_delete(lyr_path)
    arcpy.SaveToLayerFile_management(sa_layer, lyr_path, "RELATIVE")
    msg(u"[OUT] {}".format(lyr_path))

    polygon_key = None
    if "SAPolygons" in class_names:
        polygon_key = "SAPolygons"
    elif "Polygons" in class_names:
        polygon_key = "Polygons"

    if polygon_key is None:
        raise Exception(u"[ERROR] 找不到 Service Area polygon 子图层。")

    sa_poly_fc = copy_sublayer(
        sa_layer,
        class_names[polygon_key],
        os.path.join(OUT_GDB, "service_area_120_240_v2")
    )

    export_to_ppt_shp(sa_poly_fc, "service_area_120_240_v2")

    return sa_poly_fc


# =========================================================
# 4. 构造供给点：主仓库 + 3 个分发点
# =========================================================

def make_supply_origins():
    msg(u"\n[PREP] 构造供给点：主仓库 + selected_hubs_k3")

    out_fc = os.path.join(OUT_GDB, "supply_origins_v2")
    safe_delete(out_fc)

    desc = arcpy.Describe(MAIN_WAREHOUSE)
    spatial_ref = desc.spatialReference

    arcpy.CreateFeatureclass_management(
        OUT_GDB,
        "supply_origins_v2",
        "POINT",
        "",
        "DISABLED",
        "DISABLED",
        spatial_ref
    )

    arcpy.AddField_management(out_fc, "supply_id", "LONG")
    arcpy.AddField_management(out_fc, "supply_name", "TEXT", field_length=100)
    arcpy.AddField_management(out_fc, "supply_type", "TEXT", field_length=30)

    insert_fields = ["SHAPE@", "supply_id", "supply_name", "supply_type"]

    supply_id = 1

    wh_name_field = get_first_existing_field(
        MAIN_WAREHOUSE,
        ["wh_name", "Name", "NAME", "名称"]
    )

    hub_name_field = get_first_existing_field(
        SELECTED_HUBS,
        ["Name", "hub_name", "town_name", "NAME", "名称"]
    )

    with arcpy.da.InsertCursor(out_fc, insert_fields) as icur:
        wh_fields = ["SHAPE@", wh_name_field] if wh_name_field else ["SHAPE@"]

        with arcpy.da.SearchCursor(MAIN_WAREHOUSE, wh_fields) as scur:
            for row in scur:
                geom = row[0]
                name = to_text(row[1]) if wh_name_field else u"main_warehouse"
                if name == u"":
                    name = u"main_warehouse"

                icur.insertRow([geom, supply_id, name, "warehouse"])
                supply_id += 1

        hub_fields = ["SHAPE@", hub_name_field] if hub_name_field else ["SHAPE@"]

        with arcpy.da.SearchCursor(SELECTED_HUBS, hub_fields) as scur:
            for row in scur:
                geom = row[0]
                name = to_text(row[1]) if hub_name_field else u"hub_{}".format(supply_id)
                if name == u"":
                    name = u"hub_{}".format(supply_id)

                icur.insertRow([geom, supply_id, name, "hub"])
                supply_id += 1

    msg(u"[OUT] {}".format(out_fc))
    msg(u"[CHECK] 供给点数量：{}".format(count_features(out_fc)))

    export_to_ppt_shp(out_fc, "supply_origins_v2")

    return out_fc


# =========================================================
# 5. 生成代表性需求点
# =========================================================

def create_representative_demands():
    msg(u"\n[REP] 生成代表性需求点 ...")

    required = ["demand_id", "pop", "T_post", "near_sup", "path_ok", "access_cls", "serve_mode"]
    missing = [f for f in required if not field_exists(DEMAND_CLASS, f)]

    if missing:
        raise Exception(
            u"[ERROR] demand_access_class_v2 缺少字段：{}。现有字段：{}".format(
                missing,
                list_field_names(DEMAND_CLASS)
            )
        )

    groups = {}

    fields = [
        "SHAPE@",
        "demand_id",
        "pop",
        "T_post",
        "near_sup",
        "path_ok",
        "access_cls",
        "serve_mode"
    ]

    with arcpy.da.SearchCursor(DEMAND_CLASS, fields) as cursor:
        for row in cursor:
            geom = row[0]
            did = row[1]
            pop = to_float(row[2], 0.0)
            t_post = to_float(row[3], None)
            near_sup = to_text(row[4])
            path_ok = row[5]
            access_cls = to_text(row[6])
            serve_mode = to_text(row[7])

            if path_ok != 1:
                continue

            if access_cls not in ["I", "II", "LOW"]:
                continue

            key = (near_sup, access_cls)

            if key not in groups:
                groups[key] = []

            groups[key].append({
                "geom": geom,
                "demand_id": did,
                "pop": pop,
                "T_post": t_post,
                "near_sup": near_sup,
                "path_ok": path_ok,
                "access_cls": access_cls,
                "serve_mode": serve_mode
            })

    selected = []

    for key, items in groups.items():
        near_sup, cls = key

        if cls == "LOW":
            items_sorted = sorted(
                items,
                key=lambda x: x["T_post"] if x["T_post"] is not None else -1,
                reverse=True
            )
            selected.extend(items_sorted[:REP_LOW_MAX])
        else:
            # I / II 类按人口规模选代表点
            items_sorted = sorted(items, key=lambda x: x["pop"], reverse=True)
            selected.extend(items_sorted[:REP_PER_SUPPLY_CLASS])

    out_fc = os.path.join(OUT_GDB, "representative_demand_points_v2")
    safe_delete(out_fc)

    desc = arcpy.Describe(DEMAND_CLASS)
    spatial_ref = desc.spatialReference

    arcpy.CreateFeatureclass_management(
        OUT_GDB,
        "representative_demand_points_v2",
        "POINT",
        "",
        "DISABLED",
        "DISABLED",
        spatial_ref
    )

    arcpy.AddField_management(out_fc, "demand_id", "TEXT", field_length=50)
    arcpy.AddField_management(out_fc, "pop", "DOUBLE")
    arcpy.AddField_management(out_fc, "T_post", "DOUBLE")
    arcpy.AddField_management(out_fc, "near_sup", "TEXT", field_length=100)
    arcpy.AddField_management(out_fc, "path_ok", "SHORT")
    arcpy.AddField_management(out_fc, "access_cls", "TEXT", field_length=20)
    arcpy.AddField_management(out_fc, "serve_mode", "TEXT", field_length=30)

    insert_fields = [
        "SHAPE@",
        "demand_id",
        "pop",
        "T_post",
        "near_sup",
        "path_ok",
        "access_cls",
        "serve_mode"
    ]

    with arcpy.da.InsertCursor(out_fc, insert_fields) as icur:
        for r in selected:
            icur.insertRow([
                r["geom"],
                to_text(r["demand_id"]),
                r["pop"],
                r["T_post"],
                r["near_sup"],
                r["path_ok"],
                r["access_cls"],
                r["serve_mode"]
            ])

    msg(u"[OUT] {}".format(out_fc))
    msg(u"[CHECK] 代表性需求点数量：{}".format(count_features(out_fc)))

    export_to_ppt_shp(out_fc, "representative_demand_points_v2")

    return out_fc


# =========================================================
# 6. Closest Facility 路径
# =========================================================

def make_cf_layer(layer_name, travel_from_to, number_to_find, cutoff=""):
    msg(u"\n[CF] 创建 Closest Facility 图层：{}".format(layer_name))

    try:
        result = arcpy.MakeClosestFacilityLayer_na(
            NETWORK_DATASET,
            layer_name,
            IMPEDANCE,
            travel_from_to,
            cutoff,
            str(number_to_find),
            "",
            "ALLOW_UTURNS",
            RESTRICTION,
            "NO_HIERARCHY",
            "",
            "TRUE_LINES_WITH_MEASURES"
        )
    except Exception as e:
        msg(u"[WARN] Closest Facility 完整参数创建失败，使用简化参数。")
        msg(u"       {}".format(e))

        result = arcpy.MakeClosestFacilityLayer_na(
            NETWORK_DATASET,
            layer_name,
            IMPEDANCE,
            travel_from_to,
            cutoff,
            str(number_to_find),
            "",
            "ALLOW_UTURNS",
            RESTRICTION,
            "NO_HIERARCHY"
        )

    cf_layer = result.getOutput(0)
    msg(u"[OK] Closest Facility 图层创建完成。")
    return cf_layer


def add_cf_facilities(cf_layer, class_names, fc, tolerance, name_candidates):
    facilities_name = class_names["Facilities"]

    msg(u"\n[CF] 加载 Facilities：{}".format(fc))

    fm = arcpy.na.NAClassFieldMappings(cf_layer, facilities_name)

    name_field = get_first_existing_field(fc, name_candidates)

    if name_field and "Name" in fm:
        fm["Name"].mappedFieldName = name_field
        msg(u"  Facilities Name 字段映射：{}".format(name_field))

    arcpy.na.AddLocations(
        cf_layer,
        facilities_name,
        fc,
        fm,
        tolerance,
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    fac_layer = get_sublayer(cf_layer, facilities_name)
    msg(u"  Facilities 加载数量：{}".format(count_features(fac_layer)))


def add_cf_incidents(cf_layer, class_names, fc, tolerance, name_candidates):
    incidents_name = class_names["Incidents"]

    msg(u"\n[CF] 加载 Incidents：{}".format(fc))

    fm = arcpy.na.NAClassFieldMappings(cf_layer, incidents_name)

    name_field = get_first_existing_field(fc, name_candidates)

    if name_field and "Name" in fm:
        fm["Name"].mappedFieldName = name_field
        msg(u"  Incidents Name 字段映射：{}".format(name_field))

    arcpy.na.AddLocations(
        cf_layer,
        incidents_name,
        fc,
        fm,
        tolerance,
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    inc_layer = get_sublayer(cf_layer, incidents_name)
    msg(u"  Incidents 加载数量：{}".format(count_features(inc_layer)))


def solve_cf_and_export(cf_layer, out_name):
    msg(u"\n[CF] 开始求解：{} ...".format(out_name))

    arcpy.na.Solve(cf_layer, "SKIP", "TERMINATE")
    msg(u"[OK] Closest Facility 求解完成。")

    class_names = arcpy.na.GetNAClassNames(cf_layer)

    lyr_path = os.path.join(OUT_DIR, out_name + ".lyr")
    safe_delete(lyr_path)
    arcpy.SaveToLayerFile_management(cf_layer, lyr_path, "RELATIVE")
    msg(u"[OUT] {}".format(lyr_path))

    route_key = None
    if "CFRoutes" in class_names:
        route_key = "CFRoutes"
    elif "Routes" in class_names:
        route_key = "Routes"

    if route_key is None:
        raise Exception(u"[ERROR] 找不到 Closest Facility Routes 子图层。")

    routes_fc = copy_sublayer(
        cf_layer,
        class_names[route_key],
        os.path.join(OUT_GDB, out_name)
    )

    export_to_ppt_shp(routes_fc, out_name)

    return routes_fc


def solve_warehouse_to_hubs_routes():
    msg(u"\n[ROUTE] 主仓库 → 3 个分发点路径")

    hub_count = count_features(SELECTED_HUBS)

    # Facilities = 3 个分发点；Incident = 主仓库；
    # TRAVEL_TO 表示从 Incident 到 Facilities。
    cf_layer = make_cf_layer(
        "CF_v2_Warehouse_to_Hubs",
        "TRAVEL_TO",
        hub_count,
        ""
    )

    class_names = arcpy.na.GetNAClassNames(cf_layer)

    add_cf_facilities(
        cf_layer,
        class_names,
        SELECTED_HUBS,
        HUB_SEARCH_TOLERANCE,
        ["Name", "hub_name", "town_name", "NAME", "名称"]
    )

    add_cf_incidents(
        cf_layer,
        class_names,
        MAIN_WAREHOUSE,
        WAREHOUSE_SEARCH_TOLERANCE,
        ["wh_name", "Name", "NAME", "名称"]
    )

    routes_fc = solve_cf_and_export(
        cf_layer,
        "warehouse_to_hubs_routes_v2"
    )

    return routes_fc


def solve_representative_ground_routes(supply_fc, rep_demands_fc):
    msg(u"\n[ROUTE] 供给节点 → 代表性需求点路径")

    if count_features(rep_demands_fc) == 0:
        msg(u"[WARN] 代表性需求点为空，跳过代表性路径。")
        return None

    # Facilities = 主仓库 + 分发点；Incidents = 代表性需求点；
    # TRAVEL_FROM 表示从 Facilities 到 Incidents。
    cf_layer = make_cf_layer(
        "CF_v2_Supply_to_Representative_Demand",
        "TRAVEL_FROM",
        1,
        ""
    )

    class_names = arcpy.na.GetNAClassNames(cf_layer)

    add_cf_facilities(
        cf_layer,
        class_names,
        supply_fc,
        "1000 Meters",
        ["supply_name", "Name", "NAME", "名称"]
    )

    add_cf_incidents(
        cf_layer,
        class_names,
        rep_demands_fc,
        DEMAND_SEARCH_TOLERANCE,
        ["demand_id", "Name", "NAME"]
    )

    routes_fc = solve_cf_and_export(
        cf_layer,
        "representative_ground_routes_v2"
    )

    return routes_fc


# =========================================================
# 7. 统计表
# =========================================================

def summarize_routes(fc, label):
    if fc is None or not arcpy.Exists(fc):
        return []

    time_field = get_first_existing_field(
        fc,
        ["Total_Minutes", "Total_Minut", "Total_Min", "Total_Time", "Minutes"]
    )

    rows = []

    vals = []

    if time_field:
        with arcpy.da.SearchCursor(fc, [time_field]) as cursor:
            for row in cursor:
                if row[0] is not None:
                    vals.append(float(row[0]))

    rows.append({
        "layer": label,
        "route_count": count_features(fc),
        "time_field": time_field if time_field else "",
        "avg_minutes": sum(vals) / len(vals) if vals else "",
        "min_minutes": min(vals) if vals else "",
        "max_minutes": max(vals) if vals else "",
        "sum_minutes": sum(vals) if vals else ""
    })

    return rows


def summarize_service_area(sa_fc):
    rows = []

    fields = list_field_names(sa_fc)

    name_field = get_first_existing_field(sa_fc, ["Name"])
    from_field = get_first_existing_field(sa_fc, ["FromBreak", "From_Break"])
    to_field = get_first_existing_field(sa_fc, ["ToBreak", "To_Break"])
    shape_area_field = get_first_existing_field(sa_fc, ["Shape_Area"])

    read_fields = []

    if name_field:
        read_fields.append(name_field)
    if from_field:
        read_fields.append(from_field)
    if to_field:
        read_fields.append(to_field)
    if shape_area_field:
        read_fields.append(shape_area_field)

    if not read_fields:
        return rows

    with arcpy.da.SearchCursor(sa_fc, read_fields) as cursor:
        for row in cursor:
            idx = 0

            name = u""
            from_break = ""
            to_break = ""
            area_km2 = ""

            if name_field:
                name = to_text(row[idx])
                idx += 1

            if from_field:
                from_break = row[idx]
                idx += 1

            if to_field:
                to_break = row[idx]
                idx += 1

            if shape_area_field:
                area_km2 = to_float(row[idx], 0.0) / 1000000.0
                idx += 1

            rows.append({
                "name": name,
                "from_break": from_break,
                "to_break": to_break,
                "area_km2": area_km2
            })

    return rows


def write_summary_tables(sa_fc, wh_routes, rep_routes, rep_demands):
    msg(u"\n[SUMMARY] 写出第六步统计表 ...")

    basic_rows = [
        {
            "item": "service_area_polygons",
            "count": count_features(sa_fc) if arcpy.Exists(sa_fc) else 0
        },
        {
            "item": "warehouse_to_hubs_routes",
            "count": count_features(wh_routes) if arcpy.Exists(wh_routes) else 0
        },
        {
            "item": "representative_demand_points",
            "count": count_features(rep_demands) if arcpy.Exists(rep_demands) else 0
        },
        {
            "item": "representative_ground_routes",
            "count": count_features(rep_routes) if rep_routes and arcpy.Exists(rep_routes) else 0
        }
    ]

    write_csv(
        os.path.join(PPT_TABLE_DIR, "service_route_basic_summary_v2.csv"),
        basic_rows,
        ["item", "count"]
    )

    route_rows = []
    route_rows.extend(summarize_routes(wh_routes, "warehouse_to_hubs_routes_v2"))

    if rep_routes:
        route_rows.extend(summarize_routes(rep_routes, "representative_ground_routes_v2"))

    write_csv(
        os.path.join(PPT_TABLE_DIR, "route_time_summary_v2.csv"),
        route_rows,
        ["layer", "route_count", "time_field", "avg_minutes", "min_minutes", "max_minutes", "sum_minutes"]
    )

    sa_rows = summarize_service_area(sa_fc)

    write_csv(
        os.path.join(PPT_TABLE_DIR, "service_area_summary_v2.csv"),
        sa_rows,
        ["name", "from_break", "to_break", "area_km2"]
    )


# =========================================================
# 8. 额外导出 PPT 所需底图
# =========================================================

def export_base_layers_for_ppt():
    msg(u"\n[PPT] 导出 PPT 制图所需底图 ...")

    export_to_ppt_shp(SELECTED_HUBS, "selected_hubs_k3_v2")
    export_to_ppt_shp(MAIN_WAREHOUSE, "main_warehouse")
    export_to_ppt_shp(DEMAND_CLASS, "demand_access_class_v2")

    if arcpy.Exists(BOUNDARY):
        export_to_ppt_shp(BOUNDARY, "county_boundary_projected")

    if arcpy.Exists(ROADS_ACCESSIBLE):
        export_to_ppt_shp(ROADS_ACCESSIBLE, "roads_accessible_v2")

    if arcpy.Exists(ROADS_CLOSED):
        export_to_ppt_shp(ROADS_CLOSED, "roads_closed_v2")


# =========================================================
# 9. 主程序
# =========================================================

def main():
    arcpy.env.overwriteOutput = True

    msg(u"==========================================")
    msg(u"06 v2 Service Area / Route：服务区与代表性路径")
    msg(u"==========================================")

    check_exists(NETWORK_DATASET, "Network Dataset v2")
    check_exists(MAIN_WAREHOUSE, "main_warehouse")
    check_exists(SELECTED_HUBS, "selected_hubs_k3 v2")
    check_exists(DEMAND_CLASS, "demand_access_class_v2")

    create_gdb_if_needed(OUT_GDB)

    arcpy.CheckOutExtension("Network")

    export_base_layers_for_ppt()

    sa_fc = solve_service_area()

    supply_fc = make_supply_origins()

    wh_routes = solve_warehouse_to_hubs_routes()

    rep_demands = create_representative_demands()

    rep_routes = solve_representative_ground_routes(supply_fc, rep_demands)

    write_summary_tables(sa_fc, wh_routes, rep_routes, rep_demands)

    arcpy.CheckInExtension("Network")

    msg(u"\n==========================================")
    msg(u"06 v2 完成")
    msg(u"==========================================")
    msg(u"输出目录：{}".format(OUT_DIR))
    msg(u"输出 GDB：{}".format(OUT_GDB))
    msg(u"PPT shapefile：{}".format(PPT_SHP_DIR))
    msg(u"PPT tables：{}".format(PPT_TABLE_DIR))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        msg(u"\n[ERROR] 脚本运行失败：{}".format(e))
        msg(traceback.format_exc())

        try:
            arcpy.CheckInExtension("Network")
        except Exception:
            pass

        raise