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

# =========================================================
# 重要：
# 这里默认使用你重新创建的 v2 Network Dataset。
# 如果你的 GDB 名字不是 linshui_network_v2.gdb，请在这里改。
# =========================================================

NETWORK_DATASET = os.path.join(
    BASE_DIR,
    u"linshui_network_v2.gdb",
    u"transport_fd",
    u"transport_fd_ND"
)

CANDIDATE_HUBS = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"candidate_hubs.shp"
)

DEMAND_POINTS = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"pop_demand_points_1km.shp"
)

OUT_DIR = os.path.join(BASE_DIR, u"04_location_allocation_outputs_v2")
OUT_GDB = os.path.join(OUT_DIR, u"location_allocation_v2.gdb")

if not os.path.exists(OUT_DIR):
    os.makedirs(OUT_DIR)


# =========================================================
# 1. 分析参数
# =========================================================

IMPEDANCE = "Minutes"
RESTRICTION = "ClosedRoad"

# 4 小时覆盖
CUTOFF_MIN = 240

# 主方案 K=3
K_LIST = [3]

# 如果想顺便做 K=2 / K=4 对比，可改为：
# K_LIST = [2, 3, 4]

FACILITY_SEARCH_TOLERANCE = "1000 Meters"
DEMAND_SEARCH_TOLERANCE = "1500 Meters"

# 网络源名称，需与你 Network Dataset 里的源名称一致
NETWORK_SOURCE_ROAD = "roads_post"
NETWORK_SOURCE_JUNCTION = "transport_fd_ND_Junctions"

SEARCH_CRITERIA = [
    [NETWORK_SOURCE_ROAD, "SHAPE"],
    [NETWORK_SOURCE_JUNCTION, "NONE"]
]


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


# =========================================================
# 3. 创建 Location-Allocation 图层
# =========================================================

def make_la_layer(k):
    layer_name = "LA_v2_K{}".format(k)

    msg(u"\n[LA] 创建 Location-Allocation 图层：{}".format(layer_name))

    # ArcGIS 10.8 参数顺序：
    # in_network_dataset,
    # out_network_analysis_layer,
    # impedance_attribute,
    # travel_from_to,
    # problem_type,
    # number_facilities_to_find,
    # default_cutoff,
    # impedance_transformation,
    # impedance_parameter,
    # target_market_share,
    # accumulate_attribute_name,
    # UTurn_policy,
    # restriction_attribute_name,
    # hierarchy

    result = arcpy.MakeLocationAllocationLayer_na(
        NETWORK_DATASET,
        layer_name,
        IMPEDANCE,
        "FACILITY_TO_DEMAND",
        "MAXIMIZE_COVERAGE",
        str(k),
        str(CUTOFF_MIN),
        "LINEAR",
        "",
        "",
        "",
        "ALLOW_UTURNS",
        RESTRICTION,
        "NO_HIERARCHY"
    )

    la_layer = result.getOutput(0)

    msg(u"[OK] Location-Allocation 图层创建完成。")

    return la_layer


# =========================================================
# 4. 加载候选设施点
# =========================================================

def add_facilities(la_layer, class_names):
    facilities_name = class_names["Facilities"]

    msg(u"\n[LOAD] 加载候选分发点 Facilities：{}".format(CANDIDATE_HUBS))

    fm = arcpy.na.NAClassFieldMappings(la_layer, facilities_name)

    name_field = get_first_existing_field(
        CANDIDATE_HUBS,
        ["hub_name", "town_name", "name", "Name", "NAME", "名称"]
    )

    if name_field and "Name" in fm:
        fm["Name"].mappedFieldName = name_field
        msg(u"  Facilities Name 字段映射：{}".format(name_field))

    # FacilityType:
    # 0 = Candidate
    # 1 = Required
    # 2 = Competitor
    # 3 = Chosen
    if "FacilityType" in fm:
        fm["FacilityType"].defaultValue = 0
        msg(u"  Facilities FacilityType 默认设置为 Candidate。")

    arcpy.na.AddLocations(
        la_layer,
        facilities_name,
        CANDIDATE_HUBS,
        fm,
        FACILITY_SEARCH_TOLERANCE,
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    fac_layer = get_sublayer(la_layer, facilities_name)
    msg(u"  Facilities 加载数量：{}".format(count_features(fac_layer)))

    return fac_layer


# =========================================================
# 5. 加载 POP 需求点
# =========================================================

def add_demand_points(la_layer, class_names):
    demand_name = class_names["DemandPoints"]

    msg(u"\n[LOAD] 加载人口需求点 Demand Points：{}".format(DEMAND_POINTS))

    fm = arcpy.na.NAClassFieldMappings(la_layer, demand_name)

    name_field = get_first_existing_field(
        DEMAND_POINTS,
        ["demand_id", "Name", "name", "ID", "id"]
    )

    if name_field and "Name" in fm:
        fm["Name"].mappedFieldName = name_field
        msg(u"  Demand Name 字段映射：{}".format(name_field))

    pop_field = get_first_existing_field(
        DEMAND_POINTS,
        ["pop", "POP", "Pop"]
    )

    if pop_field is None:
        raise Exception(u"[ERROR] 需求点中找不到人口字段 pop。")

    if "Weight" in fm:
        fm["Weight"].mappedFieldName = pop_field
        msg(u"  Demand Weight 字段映射：{}".format(pop_field))
    else:
        msg(u"[WARN] DemandPoints 中未找到 Weight 映射项。")

    arcpy.na.AddLocations(
        la_layer,
        demand_name,
        DEMAND_POINTS,
        fm,
        DEMAND_SEARCH_TOLERANCE,
        "",
        SEARCH_CRITERIA,
        "MATCH_TO_CLOSEST",
        "CLEAR",
        "SNAP",
        "5 Meters",
        "EXCLUDE"
    )

    demand_layer = get_sublayer(la_layer, demand_name)
    msg(u"  Demand Points 加载数量：{}".format(count_features(demand_layer)))

    return demand_layer


# =========================================================
# 6. 求解并导出结果
# =========================================================

def solve_and_export(la_layer, k):
    msg(u"\n[SOLVE] 开始求解 K={} Location-Allocation v2 ...".format(k))

    arcpy.na.Solve(
        la_layer,
        "SKIP",
        "TERMINATE"
    )

    msg(u"[OK] 求解完成。")

    lyr_path = os.path.join(OUT_DIR, "LA_v2_K{}.lyr".format(k))
    safe_delete(lyr_path)
    arcpy.SaveToLayerFile_management(la_layer, lyr_path, "RELATIVE")
    msg(u"[OUT] {}".format(lyr_path))

    class_names = arcpy.na.GetNAClassNames(la_layer)

    msg(u"\n[INFO] NA 子图层名称：")
    for key in sorted(class_names.keys()):
        msg(u"  {} -> {}".format(key, class_names[key]))

    facilities_fc = copy_sublayer(
        la_layer,
        class_names["Facilities"],
        os.path.join(OUT_GDB, "facilities_all_k{}".format(k))
    )

    demand_fc = copy_sublayer(
        la_layer,
        class_names["DemandPoints"],
        os.path.join(OUT_GDB, "demand_points_k{}".format(k))
    )

    lines_fc = None
    line_key = None

    if "LALines" in class_names:
        line_key = "LALines"
    elif "Lines" in class_names:
        line_key = "Lines"

    if line_key:
        lines_fc = copy_sublayer(
            la_layer,
            class_names[line_key],
            os.path.join(OUT_GDB, "allocation_lines_k{}".format(k))
        )
    else:
        msg(u"[WARN] 未找到 LALines / Lines 子图层，跳过分配连线导出。")

    write_field_report(
        facilities_fc,
        os.path.join(OUT_DIR, "fields_facilities_all_k{}.csv".format(k))
    )

    write_field_report(
        demand_fc,
        os.path.join(OUT_DIR, "fields_demand_points_k{}.csv".format(k))
    )

    if lines_fc:
        write_field_report(
            lines_fc,
            os.path.join(OUT_DIR, "fields_allocation_lines_k{}.csv".format(k))
        )

    chosen_fc = os.path.join(OUT_GDB, "selected_hubs_k{}".format(k))

    selected_count = select_chosen_facilities(facilities_fc, chosen_fc, k)

    covered_fc = os.path.join(OUT_GDB, "covered_demand_k{}".format(k))
    uncovered_fc = os.path.join(OUT_GDB, "uncovered_demand_k{}".format(k))

    split_covered_demand(demand_fc, covered_fc, uncovered_fc)

    summary_rows = summarize_solution(k, facilities_fc, demand_fc, lines_fc, chosen_fc)

    summary_csv = os.path.join(OUT_DIR, "la_summary_k{}.csv".format(k))
    headers = [
        "scenario",
        "k",
        "facilities_all_count",
        "selected_facilities_count",
        "demand_count",
        "covered_demand_count",
        "uncovered_demand_count",
        "covered_population",
        "uncovered_population",
        "avg_minutes"
    ]

    write_csv(summary_csv, summary_rows, headers)

    return {
        "facilities_fc": facilities_fc,
        "demand_fc": demand_fc,
        "lines_fc": lines_fc,
        "chosen_fc": chosen_fc,
        "covered_fc": covered_fc,
        "uncovered_fc": uncovered_fc
    }


# =========================================================
# 7. 筛选被选中的设施点
# =========================================================

def select_chosen_facilities(facilities_fc, chosen_fc, k):
    msg(u"\n[SELECT] 筛选被选中的 K={} 个分发点 ...".format(k))

    fields = list_field_names(facilities_fc)
    msg(u"  Facilities 字段：{}".format(u", ".join(fields)))

    selected_count = 0

    # 1. 英文 / 数值型 FacilityType
    if field_exists(facilities_fc, "FacilityType"):
        fld = arcpy.AddFieldDelimiters(facilities_fc, "FacilityType")

        # 尝试数值型 3
        try:
            selected_count = export_selected(facilities_fc, chosen_fc, "{} = 3".format(fld))
        except Exception:
            selected_count = 0

        # 尝试中文“已选项”
        if selected_count == 0:
            try:
                selected_count = export_selected(facilities_fc, chosen_fc, "{} = '已选项'".format(fld))
            except Exception:
                selected_count = 0

        # 尝试英文 Chosen
        if selected_count == 0:
            try:
                selected_count = export_selected(facilities_fc, chosen_fc, "{} = 'Chosen'".format(fld))
            except Exception:
                selected_count = 0

    # 2. 按 DemandCount > 0 筛选
    if selected_count == 0 and field_exists(facilities_fc, "DemandCount"):
        fld = arcpy.AddFieldDelimiters(facilities_fc, "DemandCount")
        selected_count = export_selected(facilities_fc, chosen_fc, "{} > 0".format(fld))

    # 3. 按 DemandWeight > 0 筛选
    if selected_count == 0:
        weight_field = get_first_existing_field(
            facilities_fc,
            ["DemandWeight", "DemandWei", "Demand_Wei", "Weight"]
        )

        if weight_field:
            fld = arcpy.AddFieldDelimiters(facilities_fc, weight_field)
            selected_count = export_selected(facilities_fc, chosen_fc, "{} > 0".format(fld))

    if selected_count == 0:
        msg(u"[WARN] 未能自动筛出 selected_hubs_k{}。".format(k))
        msg(u"       请打开 facilities_all_k{}，检查哪个字段表示被选中。".format(k))
    else:
        msg(u"[OK] 自动筛出选中分发点数量：{}".format(selected_count))

    return selected_count


# =========================================================
# 8. 分离覆盖 / 未覆盖需求点
# =========================================================

def split_covered_demand(demand_fc, covered_fc, uncovered_fc):
    msg(u"\n[SELECT] 分离 covered / uncovered demand points ...")

    fields = list_field_names(demand_fc)
    msg(u"  DemandPoints 字段：{}".format(u", ".join(fields)))

    if field_exists(demand_fc, "FacilityID"):
        fld = arcpy.AddFieldDelimiters(demand_fc, "FacilityID")

        try:
            export_selected(
                demand_fc,
                uncovered_fc,
                "({0} IS NULL) OR ({0} < 0)".format(fld)
            )

            export_selected(
                demand_fc,
                covered_fc,
                "({0} IS NOT NULL) AND ({0} >= 0)".format(fld)
            )

            return

        except Exception as e:
            msg(u"[WARN] 按 FacilityID 分离失败：{}".format(e))

    msg(u"[WARN] 未能自动分离 covered / uncovered。请在 demand_points 输出中检查 FacilityID 或相关字段。")


# =========================================================
# 9. 统计结果
# =========================================================

def summarize_solution(k, facilities_fc, demand_fc, lines_fc, chosen_fc):
    msg(u"\n[SUMMARY] 统计 K={} v2 结果 ...".format(k))

    facilities_count = count_features(facilities_fc)
    demand_count = count_features(demand_fc)
    selected_count = count_features(chosen_fc) if arcpy.Exists(chosen_fc) else 0

    covered_demand_count = ""
    uncovered_demand_count = ""
    covered_population = ""
    uncovered_population = ""
    avg_minutes = ""

    # 统计 covered / uncovered
    if field_exists(demand_fc, "FacilityID"):
        pop_field = get_first_existing_field(demand_fc, ["Weight", "pop", "POP", "Pop"])

        covered_n = 0
        uncovered_n = 0
        covered_pop = 0.0
        uncovered_pop = 0.0

        fields = ["FacilityID"]
        if pop_field:
            fields.append(pop_field)

        with arcpy.da.SearchCursor(demand_fc, fields) as cursor:
            for row in cursor:
                fac_id = row[0]

                pop_val = 1.0
                if pop_field:
                    pop_val = row[1] if row[1] is not None else 0.0

                if fac_id is None or fac_id < 0:
                    uncovered_n += 1
                    uncovered_pop += float(pop_val)
                else:
                    covered_n += 1
                    covered_pop += float(pop_val)

        covered_demand_count = covered_n
        uncovered_demand_count = uncovered_n
        covered_population = covered_pop
        uncovered_population = uncovered_pop

    # 统计平均时间
    if lines_fc and arcpy.Exists(lines_fc):
        time_field = get_first_existing_field(
            lines_fc,
            [
                "Total_Minutes",
                "Total_Minut",
                "Total_Min",
                "Total_Time",
                "Minutes",
                "Total_Impedance"
            ]
        )

        if time_field:
            vals = []
            with arcpy.da.SearchCursor(lines_fc, [time_field]) as cursor:
                for row in cursor:
                    if row[0] is not None:
                        vals.append(float(row[0]))

            if vals:
                avg_minutes = sum(vals) / len(vals)

    row = {
        "scenario": "v2_calibrated_road_damage",
        "k": k,
        "facilities_all_count": facilities_count,
        "selected_facilities_count": selected_count,
        "demand_count": demand_count,
        "covered_demand_count": covered_demand_count,
        "uncovered_demand_count": uncovered_demand_count,
        "covered_population": covered_population,
        "uncovered_population": uncovered_population,
        "avg_minutes": avg_minutes
    }

    msg(u"  候选设施数：{}".format(facilities_count))
    msg(u"  选中设施数：{}".format(selected_count))
    msg(u"  需求点数：{}".format(demand_count))
    msg(u"  覆盖需求点数：{}".format(covered_demand_count))
    msg(u"  未覆盖需求点数：{}".format(uncovered_demand_count))
    msg(u"  覆盖人口：{}".format(covered_population))
    msg(u"  未覆盖人口：{}".format(uncovered_population))
    msg(u"  平均时间：{}".format(avg_minutes))

    return [row]


# =========================================================
# 10. 主程序
# =========================================================

def main():
    arcpy.env.overwriteOutput = True

    msg(u"==========================================")
    msg(u"04 v2 Location-Allocation：K=3 地面分发点选址")
    msg(u"==========================================")

    check_exists(NETWORK_DATASET, "Network Dataset v2")
    check_exists(CANDIDATE_HUBS, "候选分发点")
    check_exists(DEMAND_POINTS, "POP 需求点")

    create_gdb_if_needed(OUT_GDB)

    arcpy.CheckOutExtension("Network")

    for k in K_LIST:
        msg(u"\n------------------------------------------")
        msg(u"开始求解 K = {}".format(k))
        msg(u"------------------------------------------")

        la_layer = make_la_layer(k)

        class_names = arcpy.na.GetNAClassNames(la_layer)

        msg(u"\n[INFO] 创建后 NA 子图层名称：")
        for key in sorted(class_names.keys()):
            msg(u"  {} -> {}".format(key, class_names[key]))

        add_facilities(la_layer, class_names)
        add_demand_points(la_layer, class_names)

        solve_and_export(la_layer, k)

    arcpy.CheckInExtension("Network")

    msg(u"\n==========================================")
    msg(u"04 v2 Location-Allocation 完成")
    msg(u"==========================================")
    msg(u"输出目录：{}".format(OUT_DIR))
    msg(u"输出 GDB：{}".format(OUT_GDB))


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