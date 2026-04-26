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
    u"linshui_network.gdb",
    u"transport_fd",
    u"transport_fd_ND"
)

# 上一步 Location-Allocation 选出的 3 个分发点
SELECTED_HUBS = os.path.join(
    BASE_DIR,
    u"04_location_allocation_outputs",
    u"location_allocation.gdb",
    u"selected_hubs_k3"
)

# 当前先用 1km POP 需求点作为分类对象
DEST_POINTS = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"pop_demand_points_1km.shp"
)

OUT_DIR = os.path.join(BASE_DIR, u"05_od_classify_outputs")
OUT_GDB = os.path.join(OUT_DIR, u"od_classify.gdb")

if not os.path.exists(OUT_DIR):
    os.makedirs(OUT_DIR)


# =========================================================
# 1. 分析参数
# =========================================================

IMPEDANCE = "Minutes"
RESTRICTION = "ClosedRoad"

# 不设置 240 cutoff。这里需要区分：
# 1. 有路径但超过 4h；
# 2. 完全无路径。
# 所以 OD 不设 cutoff，求所有可达路径。
OD_CUTOFF = ""

# 不限制目的地数量，计算 3 个分发点到所有需求点。
NUMBER_DESTINATIONS_TO_FIND = ""

# 加载位置容差
HUB_SEARCH_TOLERANCE = "1000 Meters"
DEST_SEARCH_TOLERANCE = "1500 Meters"

NETWORK_SOURCE_ROAD = "roads_post"
NETWORK_SOURCE_JUNCTION = "transport_fd_ND_Junctions"

SEARCH_CRITERIA = [
    [NETWORK_SOURCE_ROAD, "SHAPE"],
    [NETWORK_SOURCE_JUNCTION, "NONE"]
]

# 字段设置
HUB_NAME_CANDIDATES = ["Name", "hub_name", "town_name", "NAME", "名称"]
DEST_ID_FIELD = "demand_id"
DEST_POP_FIELD = "pop"

# 时间分类阈值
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


def count_features(layer_or_fc):
    return int(arcpy.GetCount_management(layer_or_fc).getOutput(0))


def list_field_names(table):
    return [f.name for f in arcpy.ListFields(table)]


def field_exists(table, field_name):
    for f in arcpy.ListFields(table):
        if f.name.lower() == field_name.lower():
            return True
    return False


def get_first_existing_field(table, candidates):
    fields = arcpy.ListFields(table)
    lower_to_real = {}

    for f in fields:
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


# =========================================================
# 3. 创建 OD Cost Matrix 图层
# =========================================================

def make_od_layer():
    layer_name = "OD_Hub_to_Demand"

    msg(u"\n[OD] 创建 OD Cost Matrix 图层：{}".format(layer_name))

    # ArcGIS 10.8 MakeODCostMatrixLayer_na 参数顺序：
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
        NETWORK_DATASET,                  # in_network_dataset
        layer_name,                       # out_network_analysis_layer
        IMPEDANCE,                        # impedance_attribute: Minutes
        OD_CUTOFF,                        # default_cutoff: 空，表示不设 cutoff
        NUMBER_DESTINATIONS_TO_FIND,      # default_number_destinations_to_find: 空，表示全部
        "",                               # accumulate_attribute_name
        "ALLOW_UTURNS",                   # UTurn_policy
        RESTRICTION,                      # restriction_attribute_name: ClosedRoad
        "NO_HIERARCHY",                   # hierarchy
        "",                               # hierarchy_settings，关键：这里必须补一个空值
        "STRAIGHT_LINES"                  # output_path_shape
    )

    od_layer = result.getOutput(0)

    msg(u"[OK] OD Cost Matrix 图层创建完成。")

    return od_layer


# =========================================================
# 4. 加载 Origins：选中的分发点
# =========================================================

def add_origins(od_layer, class_names):
    origins_name = class_names["Origins"]

    msg(u"\n[LOAD] 加载 Origins：选中的分发点")
    msg(u"       {}".format(SELECTED_HUBS))

    fm = arcpy.na.NAClassFieldMappings(od_layer, origins_name)

    hub_name_field = get_first_existing_field(SELECTED_HUBS, HUB_NAME_CANDIDATES)

    if hub_name_field and "Name" in fm:
        fm["Name"].mappedFieldName = hub_name_field
        msg(u"  Origin Name 字段映射：{}".format(hub_name_field))
    else:
        msg(u"[WARN] 未找到分发点名称字段，将使用默认 Name。")

    arcpy.na.AddLocations(
        od_layer,
        origins_name,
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

    origins_layer = get_sublayer(od_layer, origins_name)

    msg(u"  Origins 加载数量：{}".format(count_features(origins_layer)))

    return origins_layer


# =========================================================
# 5. 加载 Destinations：POP 需求点 / 村庄点
# =========================================================

def add_destinations(od_layer, class_names):
    destinations_name = class_names["Destinations"]

    msg(u"\n[LOAD] 加载 Destinations：需求点")
    msg(u"       {}".format(DEST_POINTS))

    fm = arcpy.na.NAClassFieldMappings(od_layer, destinations_name)

    if not field_exists(DEST_POINTS, DEST_ID_FIELD):
        raise Exception(u"[ERROR] 需求点缺少 ID 字段：{}".format(DEST_ID_FIELD))

    if not field_exists(DEST_POINTS, DEST_POP_FIELD):
        raise Exception(u"[ERROR] 需求点缺少人口字段：{}".format(DEST_POP_FIELD))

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


# =========================================================
# 6. 求解 OD 并导出子图层
# =========================================================

def solve_and_export_od(od_layer):
    msg(u"\n[SOLVE] 开始求解 OD Cost Matrix ...")

    arcpy.na.Solve(
        od_layer,
        "SKIP",
        "TERMINATE"
    )

    msg(u"[OK] OD 求解完成。")

    lyr_path = os.path.join(OUT_DIR, "OD_Hub_to_Demand.lyr")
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
        os.path.join(OUT_GDB, "od_origins_hubs")
    )

    dest_fc = copy_sublayer(
        od_layer,
        class_names["Destinations"],
        os.path.join(OUT_GDB, "od_destinations")
    )

    # OD Lines 的 key 通常是 ODLines
    if "ODLines" not in class_names:
        raise Exception(u"[ERROR] 找不到 ODLines 子图层。当前子图层：{}".format(class_names))

    lines_fc = copy_sublayer(
        od_layer,
        class_names["ODLines"],
        os.path.join(OUT_GDB, "od_lines_all")
    )

    write_field_report(
        origins_fc,
        os.path.join(OUT_DIR, "fields_od_origins.csv")
    )

    write_field_report(
        dest_fc,
        os.path.join(OUT_DIR, "fields_od_destinations.csv")
    )

    write_field_report(
        lines_fc,
        os.path.join(OUT_DIR, "fields_od_lines.csv")
    )

    return origins_fc, dest_fc, lines_fc


# =========================================================
# 7. 构建映射关系
# =========================================================

def build_origin_map(origins_fc):
    """
    返回：
    OriginID -> origin name
    """
    msg(u"\n[MAP] 构建 OriginID → hub_name 映射 ...")

    origin_map = {}

    fields = ["OID@", "Name"]

    with arcpy.da.SearchCursor(origins_fc, fields) as cursor:
        for oid, name in cursor:
            origin_map[int(oid)] = to_text(name)

    msg(u"  Origins 数量：{}".format(len(origin_map)))

    return origin_map


def build_destination_map(destinations_fc):
    """
    返回：
    DestinationID -> demand_id
    """
    msg(u"\n[MAP] 构建 DestinationID → demand_id 映射 ...")

    dest_map = {}

    fields = ["OID@", "Name"]

    with arcpy.da.SearchCursor(destinations_fc, fields) as cursor:
        for oid, name in cursor:
            dest_map[int(oid)] = to_text(name)

    msg(u"  Destinations 数量：{}".format(len(dest_map)))

    return dest_map


def build_demand_pop_map():
    """
    返回：
    demand_id -> pop
    """
    msg(u"\n[MAP] 构建 demand_id → pop 映射 ...")

    pop_map = {}

    fields = [DEST_ID_FIELD, DEST_POP_FIELD]

    with arcpy.da.SearchCursor(DEST_POINTS, fields) as cursor:
        for did, pop in cursor:
            did_text = to_text(did)
            pop_map[did_text] = to_float(pop, 0.0)

    msg(u"  原始需求点数量：{}".format(len(pop_map)))

    return pop_map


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
            u"[ERROR] OD Lines 中找不到时间字段。字段包括：{}".format(
                u", ".join(list_field_names(lines_fc))
            )
        )

    msg(u"[OK] OD 时间字段：{}".format(f))

    return f


# =========================================================
# 8. 从 OD Lines 计算每个需求点最近分发点与 T_post
# =========================================================

def compute_nearest_hub(origins_fc, destinations_fc, lines_fc):
    origin_map = build_origin_map(origins_fc)
    dest_map = build_destination_map(destinations_fc)
    pop_map = build_demand_pop_map()

    time_field = get_time_field(lines_fc)

    required = ["OriginID", "DestinationID", time_field]
    missing = [f for f in required if not field_exists(lines_fc, f)]

    if missing:
        raise Exception(
            u"[ERROR] OD Lines 缺少字段：{}。现有字段：{}".format(
                missing,
                list_field_names(lines_fc)
            )
        )

    msg(u"\n[CLASSIFY] 读取 OD Lines，计算每个需求点最短 T_post ...")

    # demand_id -> dict
    nearest = {}

    with arcpy.da.SearchCursor(lines_fc, ["OriginID", "DestinationID", time_field]) as cursor:
        for origin_id, dest_id, t in cursor:
            if origin_id is None or dest_id is None or t is None:
                continue

            origin_id = int(origin_id)
            dest_id = int(dest_id)

            demand_id = dest_map.get(dest_id, None)
            hub_name = origin_map.get(origin_id, u"")

            if demand_id is None:
                continue

            t = float(t)

            if demand_id not in nearest:
                nearest[demand_id] = {
                    "T_post": t,
                    "near_hub": hub_name
                }
            else:
                if t < nearest[demand_id]["T_post"]:
                    nearest[demand_id] = {
                        "T_post": t,
                        "near_hub": hub_name
                    }

    msg(u"  有可达路径的需求点数量：{}".format(len(nearest)))

    # 对所有原始需求点分类
    rows = []

    for demand_id, pop in pop_map.items():
        if demand_id in nearest:
            t_post = nearest[demand_id]["T_post"]
            near_hub = nearest[demand_id]["near_hub"]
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
            near_hub = u""
            path_ok = 0
            access_cls = "III"
            serve_mode = "drone_needed"

        rows.append({
            "demand_id": demand_id,
            "pop": pop,
            "T_post": t_post,
            "near_hub": near_hub,
            "path_ok": path_ok,
            "access_cls": access_cls,
            "serve_mode": serve_mode
        })

    msg(u"  最终分类需求点数量：{}".format(len(rows)))

    return rows


# =========================================================
# 9. 输出分类后的需求点图层
# =========================================================

def export_classified_demand(rows):
    msg(u"\n[EXPORT] 输出需求点分类结果 ...")

    out_fc = os.path.join(OUT_GDB, "demand_access_class")
    safe_delete(out_fc)

    arcpy.CopyFeatures_management(DEST_POINTS, out_fc)

    add_field_if_not_exists(out_fc, "T_post", "DOUBLE")
    add_field_if_not_exists(out_fc, "near_hub", "TEXT", 100)
    add_field_if_not_exists(out_fc, "path_ok", "SHORT")
    add_field_if_not_exists(out_fc, "access_cls", "TEXT", 20)
    add_field_if_not_exists(out_fc, "serve_mode", "TEXT", 30)

    row_map = {}
    for r in rows:
        row_map[to_text(r["demand_id"])] = r

    fields = [
        DEST_ID_FIELD,
        "T_post",
        "near_hub",
        "path_ok",
        "access_cls",
        "serve_mode"
    ]

    with arcpy.da.UpdateCursor(out_fc, fields) as cursor:
        for row in cursor:
            did = to_text(row[0])
            info = row_map.get(did, None)

            if info is None:
                row[1] = None
                row[2] = u""
                row[3] = 0
                row[4] = "III"
                row[5] = "drone_needed"
            else:
                row[1] = info["T_post"]
                row[2] = info["near_hub"]
                row[3] = info["path_ok"]
                row[4] = info["access_cls"]
                row[5] = info["serve_mode"]

            cursor.updateRow(row)

    msg(u"[OUT] {}".format(out_fc))

    # 分类型输出
    fld = arcpy.AddFieldDelimiters(out_fc, "access_cls")

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_I_2h"),
        "{} = 'I'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_II_2_4h"),
        "{} = 'II'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_LOW_over4h"),
        "{} = 'LOW'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_III_no_path"),
        "{} = 'III'".format(fld)
    )

    return out_fc


# =========================================================
# 10. 输出统计表
# =========================================================

def summarize_rows(rows):
    msg(u"\n[SUMMARY] 输出 OD 分类统计 ...")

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

    # 平均时间，只对有路径的类别统计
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

    summary_csv = os.path.join(OUT_DIR, "od_access_summary.csv")
    write_csv(
        summary_csv,
        summary_rows,
        ["access_cls", "demand_count", "population", "avg_T_post"]
    )

    detail_csv = os.path.join(OUT_DIR, "od_access_detail.csv")
    write_csv(
        detail_csv,
        rows,
        ["demand_id", "pop", "T_post", "near_hub", "path_ok", "access_cls", "serve_mode"]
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

    return summary_csv, detail_csv


# =========================================================
# 11. 主程序
# =========================================================

def main():
    arcpy.env.overwriteOutput = True

    msg(u"==========================================")
    msg(u"05 OD Cost Matrix：需求点可达性分类")
    msg(u"==========================================")

    check_exists(NETWORK_DATASET, "Network Dataset")
    check_exists(SELECTED_HUBS, "selected_hubs_k3")
    check_exists(DEST_POINTS, "需求点")

    create_gdb_if_needed(OUT_GDB)

    arcpy.CheckOutExtension("Network")

    od_layer = make_od_layer()
    class_names = arcpy.na.GetNAClassNames(od_layer)

    msg(u"\n[INFO] 创建后 OD 子图层名称：")
    for key in sorted(class_names.keys()):
        msg(u"  {} -> {}".format(key, class_names[key]))

    add_origins(od_layer, class_names)
    add_destinations(od_layer, class_names)

    origins_fc, dest_fc, lines_fc = solve_and_export_od(od_layer)

    rows = compute_nearest_hub(origins_fc, dest_fc, lines_fc)

    classified_fc = export_classified_demand(rows)

    summarize_rows(rows)

    arcpy.CheckInExtension("Network")

    msg(u"\n==========================================")
    msg(u"05 OD Cost Matrix 完成")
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