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

DEST_POINTS = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"pop_demand_points_1km.shp"
)

OUT_DIR = os.path.join(BASE_DIR, u"05_od_classify_outputs_v2")
OUT_GDB = os.path.join(OUT_DIR, u"od_classify_v2.gdb")

if not os.path.exists(OUT_DIR):
    os.makedirs(OUT_DIR)


# =========================================================
# 1. 分析参数
# =========================================================

IMPEDANCE = "Minutes"
RESTRICTION = "ClosedRoad"

# 不设置 cutoff：用于区分“超 4h 可达”和“完全无路径”
OD_CUTOFF = ""
NUMBER_DESTINATIONS_TO_FIND = ""

SUPPLY_SEARCH_TOLERANCE = "1000 Meters"
DEST_SEARCH_TOLERANCE = "1500 Meters"

NETWORK_SOURCE_ROAD = "roads_post"
NETWORK_SOURCE_JUNCTION = "transport_fd_ND_Junctions"

SEARCH_CRITERIA = [
    [NETWORK_SOURCE_ROAD, "SHAPE"],
    [NETWORK_SOURCE_JUNCTION, "NONE"]
]

DEST_ID_FIELD = "demand_id"
DEST_POP_FIELD = "pop"

# 分类阈值
T_URGENT = 120.0
T_REGULAR = 240.0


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


def add_field_if_not_exists(fc, field_name, field_type, field_length=None):
    if field_exists(fc, field_name):
        return

    if field_length:
        arcpy.AddField_management(fc, field_name, field_type, field_length=field_length)
    else:
        arcpy.AddField_management(fc, field_name, field_type)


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


def norm_id(v):
    """
    统一 ID 格式：
    1、1.0、'1' 都转成 '1'
    """
    if v is None:
        return u""

    if isinstance(v, unicode):
        s = v.strip()
    else:
        s = unicode(v).strip()

    if s == "":
        return u""

    try:
        f = float(s)
        if abs(f - round(f)) < 0.000001:
            return unicode(int(round(f)))
    except Exception:
        pass

    return s


def to_text(v):
    if v is None:
        return u""
    if isinstance(v, unicode):
        return v.strip()
    return unicode(v).strip()


def to_float(v, default=None):
    if v is None:
        return default
    try:
        return float(v)
    except Exception:
        return default


def write_csv(path, rows, headers):
    with open(path, "wb") as f:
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


def write_field_report(fc, out_csv):
    rows = [{"field_name": f} for f in list_field_names(fc)]
    write_csv(out_csv, rows, ["field_name"])


def export_selected(in_fc, out_fc, where_sql):
    tmp_lyr = "tmp_select_layer"

    if arcpy.Exists(tmp_lyr):
        arcpy.Delete_management(tmp_lyr)

    arcpy.MakeFeatureLayer_management(in_fc, tmp_lyr)
    arcpy.SelectLayerByAttribute_management(tmp_lyr, "NEW_SELECTION", where_sql)

    n = count_features(tmp_lyr)

    if n > 0:
        safe_delete(out_fc)
        arcpy.CopyFeatures_management(tmp_lyr, out_fc)
        msg(u"[OUT] {}，数量：{}".format(out_fc, n))
    else:
        msg(u"[WARN] 选择结果为空：{}".format(where_sql))

    arcpy.Delete_management(tmp_lyr)
    return n


# =========================================================
# 3. 构造 Origins：主仓库 + selected_hubs_k3
# =========================================================

def make_supply_origins():
    """
    输出一个标准化 Origins 图层：
    supply_id
    supply_name
    supply_type: warehouse / hub
    """
    msg(u"\n[PREP] 构造 Origins：主仓库 + selected_hubs_k3")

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

    with arcpy.da.InsertCursor(out_fc, insert_fields) as icur:
        # 主仓库
        wh_fields = ["SHAPE@", wh_name_field] if wh_name_field else ["SHAPE@"]

        with arcpy.da.SearchCursor(MAIN_WAREHOUSE, wh_fields) as scur:
            for row in scur:
                geom = row[0]
                name = to_text(row[1]) if wh_name_field else u"main_warehouse"

                if name == u"":
                    name = u"main_warehouse"

                icur.insertRow([geom, supply_id, name, "warehouse"])
                supply_id += 1

        # 3 个选中分发点
        hub_name_field = get_first_existing_field(
            SELECTED_HUBS,
            ["Name", "hub_name", "town_name", "NAME", "名称"]
        )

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
    msg(u"[CHECK] Origins 供给节点数量：{}".format(count_features(out_fc)))

    return out_fc


# =========================================================
# 4. 创建 OD Cost Matrix
# =========================================================

def make_od_layer():
    layer_name = "OD_v2_Supply_to_Demand"

    msg(u"\n[OD] 创建 OD Cost Matrix 图层：{}".format(layer_name))

    # ArcGIS 10.8 参数顺序：
    # in_network_dataset,
    # out_network_analysis_layer,
    # impedance_attribute,
    # default_cutoff,
    # default_number_destinations_to_find,
    # accumulate_attribute_name,
    # UTurn_policy,
    # restriction_attribute_name,
    # hierarchy,
    # hierarchy_settings,
    # output_path_shape

    result = arcpy.MakeODCostMatrixLayer_na(
        NETWORK_DATASET,
        layer_name,
        IMPEDANCE,
        OD_CUTOFF,
        NUMBER_DESTINATIONS_TO_FIND,
        "",
        "ALLOW_UTURNS",
        RESTRICTION,
        "NO_HIERARCHY",
        "",
        "STRAIGHT_LINES"
    )

    od_layer = result.getOutput(0)
    msg(u"[OK] OD Cost Matrix 图层创建完成。")

    return od_layer


def add_origins(od_layer, class_names, supply_fc):
    origins_name = class_names["Origins"]

    msg(u"\n[LOAD] 加载 Origins：主仓库 + 3 个分发点")
    msg(u"       {}".format(supply_fc))

    fm = arcpy.na.NAClassFieldMappings(od_layer, origins_name)

    if "Name" in fm:
        fm["Name"].mappedFieldName = "supply_name"
        msg(u"  Origin Name 字段映射：supply_name")

    arcpy.na.AddLocations(
        od_layer,
        origins_name,
        supply_fc,
        fm,
        "1000 Meters",
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    origins_layer = get_sublayer(od_layer, origins_name)
    msg(u"  Origins 加载数量：{}".format(count_features(origins_layer)))

    return origins_layer


def add_destinations(od_layer, class_names):
    destinations_name = class_names["Destinations"]

    msg(u"\n[LOAD] 加载 Destinations：POP 需求点")
    msg(u"       {}".format(DEST_POINTS))

    if not field_exists(DEST_POINTS, DEST_ID_FIELD):
        raise Exception(u"[ERROR] 需求点缺少 ID 字段：{}".format(DEST_ID_FIELD))

    if not field_exists(DEST_POINTS, DEST_POP_FIELD):
        raise Exception(u"[ERROR] 需求点缺少人口字段：{}".format(DEST_POP_FIELD))

    fm = arcpy.na.NAClassFieldMappings(od_layer, destinations_name)

    if "Name" in fm:
        fm["Name"].mappedFieldName = DEST_ID_FIELD
        msg(u"  Destination Name 字段映射：{}".format(DEST_ID_FIELD))

    arcpy.na.AddLocations(
        od_layer,
        destinations_name,
        DEST_POINTS,
        fm,
        DEST_SEARCH_TOLERANCE,
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    dest_layer = get_sublayer(od_layer, destinations_name)
    msg(u"  Destinations 加载数量：{}".format(count_features(dest_layer)))

    return dest_layer


def solve_and_export_od(od_layer):
    msg(u"\n[SOLVE] 开始求解 OD Cost Matrix v2 ...")

    arcpy.na.Solve(
        od_layer,
        "SKIP",
        "TERMINATE"
    )

    msg(u"[OK] OD 求解完成。")

    lyr_path = os.path.join(OUT_DIR, "OD_v2_Supply_to_Demand.lyr")
    safe_delete(lyr_path)
    arcpy.SaveToLayerFile_management(od_layer, lyr_path, "RELATIVE")
    msg(u"[OUT] {}".format(lyr_path))

    class_names = arcpy.na.GetNAClassNames(od_layer)

    msg(u"\n[INFO] OD 子图层名称：")
    for key in sorted(class_names.keys()):
        msg(u"  {} -> {}".format(key, class_names[key]))

    origins_fc = copy_sublayer(
        od_layer,
        class_names["Origins"],
        os.path.join(OUT_GDB, "od_origins_supply_v2")
    )

    dest_fc = copy_sublayer(
        od_layer,
        class_names["Destinations"],
        os.path.join(OUT_GDB, "od_destinations_v2")
    )

    if "ODLines" not in class_names:
        raise Exception(u"[ERROR] 找不到 ODLines 子图层。当前子图层：{}".format(class_names))

    lines_fc = copy_sublayer(
        od_layer,
        class_names["ODLines"],
        os.path.join(OUT_GDB, "od_lines_all_v2")
    )

    write_field_report(
        origins_fc,
        os.path.join(OUT_DIR, "fields_od_origins_v2.csv")
    )

    write_field_report(
        dest_fc,
        os.path.join(OUT_DIR, "fields_od_destinations_v2.csv")
    )

    write_field_report(
        lines_fc,
        os.path.join(OUT_DIR, "fields_od_lines_v2.csv")
    )

    return origins_fc, dest_fc, lines_fc


# =========================================================
# 5. 映射与分类
# =========================================================

def build_origin_map(origins_fc):
    msg(u"\n[MAP] 构建 OriginID -> supply_name 映射")

    m = {}

    with arcpy.da.SearchCursor(origins_fc, ["OID@", "Name"]) as cursor:
        for oid, name in cursor:
            m[int(oid)] = to_text(name)

    msg(u"  Origins 数量：{}".format(len(m)))
    return m


def build_destination_map(destinations_fc):
    msg(u"\n[MAP] 构建 DestinationID -> demand_id 映射")

    m = {}

    with arcpy.da.SearchCursor(destinations_fc, ["OID@", "Name"]) as cursor:
        for oid, name in cursor:
            m[int(oid)] = norm_id(name)

    msg(u"  Destinations 数量：{}".format(len(m)))
    return m


def build_pop_map():
    msg(u"\n[MAP] 构建 demand_id -> pop 映射")

    m = {}

    with arcpy.da.SearchCursor(DEST_POINTS, [DEST_ID_FIELD, DEST_POP_FIELD]) as cursor:
        for did, pop in cursor:
            m[norm_id(did)] = to_float(pop, 0.0)

    msg(u"  原始需求点数量：{}".format(len(m)))
    return m


def get_time_field(lines_fc):
    possible = [
        "Total_Minutes",
        "Total_Minut",
        "Total_Min",
        "Total_Time",
        "Minutes",
        "Total_Impedance"
    ]

    f = get_first_existing_field(lines_fc, possible)

    if f is None:
        raise Exception(
            u"[ERROR] od_lines_all_v2 中找不到时间字段。现有字段：{}".format(
                u", ".join(list_field_names(lines_fc))
            )
        )

    msg(u"[OK] OD 时间字段：{}".format(f))
    return f


def compute_class_rows(origins_fc, destinations_fc, lines_fc):
    origin_map = build_origin_map(origins_fc)
    dest_map = build_destination_map(destinations_fc)
    pop_map = build_pop_map()
    time_field = get_time_field(lines_fc)

    msg(u"\n[CLASSIFY] 读取 OD Lines，计算每个需求点最短 T_post ...")

    nearest = {}

    with arcpy.da.SearchCursor(lines_fc, ["OriginID", "DestinationID", time_field]) as cursor:
        for origin_id, dest_id, t in cursor:
            if origin_id is None or dest_id is None or t is None:
                continue

            origin_id = int(origin_id)
            dest_id = int(dest_id)

            demand_id = dest_map.get(dest_id, None)
            supply_name = origin_map.get(origin_id, u"")

            if demand_id is None or demand_id == u"":
                continue

            t = float(t)

            if demand_id not in nearest:
                nearest[demand_id] = {
                    "T_post": t,
                    "near_supply": supply_name
                }
            else:
                if t < nearest[demand_id]["T_post"]:
                    nearest[demand_id] = {
                        "T_post": t,
                        "near_supply": supply_name
                    }

    msg(u"  有可达路径的需求点数量：{}".format(len(nearest)))

    rows = []

    for demand_id, pop in pop_map.items():
        if demand_id in nearest:
            t_post = nearest[demand_id]["T_post"]
            near_supply = nearest[demand_id]["near_supply"]
            path_ok = 1

            if t_post <= T_URGENT:
                access_cls = "I"
                serve_mode = "ground_urgent"
            elif t_post <= T_REGULAR:
                access_cls = "II"
                serve_mode = "ground_regular"
            else:
                access_cls = "LOW"
                serve_mode = "ground_low_eff"
        else:
            t_post = None
            near_supply = u""
            path_ok = 0
            access_cls = "III"
            serve_mode = "drone_needed"

        rows.append({
            "demand_id": demand_id,
            "pop": pop,
            "T_post": t_post,
            "near_supply": near_supply,
            "path_ok": path_ok,
            "access_cls": access_cls,
            "serve_mode": serve_mode
        })

    msg(u"  最终分类需求点数量：{}".format(len(rows)))

    return rows


# =========================================================
# 6. 输出分类结果
# =========================================================

def export_classified(rows):
    msg(u"\n[EXPORT] 输出 v2 OD 分类结果")

    out_fc = os.path.join(OUT_GDB, "demand_access_class_v2")
    safe_delete(out_fc)

    arcpy.CopyFeatures_management(DEST_POINTS, out_fc)

    add_field_if_not_exists(out_fc, "T_post", "DOUBLE")
    add_field_if_not_exists(out_fc, "near_sup", "TEXT", 100)
    add_field_if_not_exists(out_fc, "path_ok", "SHORT")
    add_field_if_not_exists(out_fc, "access_cls", "TEXT", 20)
    add_field_if_not_exists(out_fc, "serve_mode", "TEXT", 30)

    row_map = {}
    for r in rows:
        row_map[norm_id(r["demand_id"])] = r

    fields = [
        DEST_ID_FIELD,
        "T_post",
        "near_sup",
        "path_ok",
        "access_cls",
        "serve_mode"
    ]

    reachable_count = 0

    with arcpy.da.UpdateCursor(out_fc, fields) as cursor:
        for row in cursor:
            did = norm_id(row[0])
            info = row_map.get(did, None)

            if info is None:
                row[1] = None
                row[2] = u""
                row[3] = 0
                row[4] = "III"
                row[5] = "drone_needed"
            else:
                row[1] = info["T_post"]
                row[2] = info["near_supply"]
                row[3] = info["path_ok"]
                row[4] = info["access_cls"]
                row[5] = info["serve_mode"]

                if info["path_ok"] == 1:
                    reachable_count += 1

            cursor.updateRow(row)

    msg(u"[OUT] {}".format(out_fc))
    msg(u"[CHECK] 成功写入可达需求点数量：{}".format(reachable_count))

    fld = arcpy.AddFieldDelimiters(out_fc, "access_cls")

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_I_2h_v2"),
        "{} = 'I'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_II_2_4h_v2"),
        "{} = 'II'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_LOW_over4h_v2"),
        "{} = 'LOW'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_III_no_path_v2"),
        "{} = 'III'".format(fld)
    )

    return out_fc


def summarize(rows):
    msg(u"\n[SUMMARY] 输出 v2 OD 分类统计")

    stat = {}

    for r in rows:
        cls = r["access_cls"]

        if cls not in stat:
            stat[cls] = {
                "access_cls": cls,
                "demand_count": 0,
                "population": 0.0,
                "avg_T_post": ""
            }

        stat[cls]["demand_count"] += 1
        stat[cls]["population"] += float(r["pop"] if r["pop"] is not None else 0.0)

    for cls in stat.keys():
        vals = [
            float(r["T_post"]) for r in rows
            if r["access_cls"] == cls and r["T_post"] is not None
        ]

        if vals:
            stat[cls]["avg_T_post"] = sum(vals) / len(vals)

    order = ["I", "II", "LOW", "III"]
    summary_rows = []

    for cls in order:
        if cls in stat:
            summary_rows.append(stat[cls])

    summary_csv = os.path.join(OUT_DIR, "od_access_summary_v2.csv")
    detail_csv = os.path.join(OUT_DIR, "od_access_detail_v2.csv")

    write_csv(
        summary_csv,
        summary_rows,
        ["access_cls", "demand_count", "population", "avg_T_post"]
    )

    write_csv(
        detail_csv,
        rows,
        ["demand_id", "pop", "T_post", "near_supply", "path_ok", "access_cls", "serve_mode"]
    )

    for r in summary_rows:
        msg(
            u"  {0}: 数量={1}, 人口={2}, 平均时间={3}".format(
                r["access_cls"],
                r["demand_count"],
                r["population"],
                r["avg_T_post"]
            )
        )


# =========================================================
# 7. 主程序
# =========================================================

def main():
    arcpy.env.overwriteOutput = True

    msg(u"==========================================")
    msg(u"05 v2 OD Cost Matrix：主仓库 + 分发点可达性分类")
    msg(u"==========================================")

    check_exists(NETWORK_DATASET, "Network Dataset v2")
    check_exists(MAIN_WAREHOUSE, "main_warehouse")
    check_exists(SELECTED_HUBS, "selected_hubs_k3 v2")
    check_exists(DEST_POINTS, "POP 需求点")

    create_gdb_if_needed(OUT_GDB)

    arcpy.CheckOutExtension("Network")

    supply_fc = make_supply_origins()

    od_layer = make_od_layer()
    class_names = arcpy.na.GetNAClassNames(od_layer)

    msg(u"\n[INFO] 创建后 OD 子图层名称：")
    for key in sorted(class_names.keys()):
        msg(u"  {} -> {}".format(key, class_names[key]))

    add_origins(od_layer, class_names, supply_fc)
    add_destinations(od_layer, class_names)

    origins_fc, dest_fc, lines_fc = solve_and_export_od(od_layer)

    rows = compute_class_rows(origins_fc, dest_fc, lines_fc)

    classified_fc = export_classified(rows)

    summarize(rows)

    arcpy.CheckInExtension("Network")

    msg(u"\n==========================================")
    msg(u"05 v2 OD 分类完成")
    msg(u"==========================================")
    msg(u"输出目录：{}".format(OUT_DIR))
    msg(u"输出 GDB：{}".format(OUT_GDB))
    msg(u"核心结果：{}".format(classified_fc))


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