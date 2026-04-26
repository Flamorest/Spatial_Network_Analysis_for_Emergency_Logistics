# -*- coding: utf-8 -*-
from __future__ import print_function

import os
import sys
import csv
import traceback

reload(sys)
sys.setdefaultencoding("utf-8")

import arcpy


# =========================================================
# 0. 路径参数
# =========================================================

BASE_DIR = u"C:/Users/sunsh/Desktop/Yan_SecondS/四下_规划新技术/4"

LA_GDB = os.path.join(
    BASE_DIR,
    u"04_location_allocation_outputs_v2",
    u"location_allocation_v2.gdb"
)

FACILITIES_ALL = os.path.join(LA_GDB, u"facilities_all_k3")
SELECTED_HUBS = os.path.join(LA_GDB, u"selected_hubs_k3")
ALLOCATION_LINES = os.path.join(LA_GDB, u"allocation_lines_k3")

OUT_DIR = os.path.join(BASE_DIR, u"04_location_allocation_outputs_v2")

OUT_CSV = os.path.join(OUT_DIR, u"selected_hubs_time_summary_k3.csv")
OUT_DETAIL_CSV = os.path.join(OUT_DIR, u"selected_hubs_allocation_detail_k3.csv")
OUT_TABLE = os.path.join(LA_GDB, u"selected_hubs_time_summary_k3")


# =========================================================
# 1. 工具函数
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


def safe_delete(path):
    if arcpy.Exists(path):
        arcpy.Delete_management(path)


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


def to_int(v, default=0):
    if v is None:
        return default
    try:
        return int(v)
    except Exception:
        try:
            return int(float(v))
        except Exception:
            return default


def write_csv(path, rows, headers):
    """
    Python 2.7 下写 UTF-8 CSV。
    """
    with open(path, "wb") as f:
        # 写 BOM，方便 Excel 直接打开不乱码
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


# =========================================================
# 2. 读取设施点信息
# =========================================================

def build_facility_map():
    """
    构造 FacilityID -> 设施信息。
    一般 allocation_lines_k3 里的 FacilityID 对应 facilities_all_k3 的 ObjectID。
    """
    msg(u"\n[MAP] 构建 FacilityID -> 分发点信息映射")

    name_field = get_first_existing_field(
        FACILITIES_ALL,
        ["Name", "hub_name", "town_name", "NAME", "名称"]
    )

    fac_type_field = get_first_existing_field(
        FACILITIES_ALL,
        ["FacilityType"]
    )

    demand_count_field = get_first_existing_field(
        FACILITIES_ALL,
        ["DemandCount"]
    )

    demand_weight_field = get_first_existing_field(
        FACILITIES_ALL,
        ["DemandWeight", "DemandWei", "Demand_Wei"]
    )

    total_time_field = get_first_existing_field(
        FACILITIES_ALL,
        ["Total_Minutes", "Total_Minut", "Total_Min", "Total_Time", "Minutes"]
    )

    total_weighted_time_field = get_first_existing_field(
        FACILITIES_ALL,
        ["TotalWeighted_Minutes", "TotalWeighted_Minut", "TotalWeigh", "TotalWeighted"]
    )

    fields = ["OID@"]

    if name_field:
        fields.append(name_field)
    if fac_type_field:
        fields.append(fac_type_field)
    if demand_count_field:
        fields.append(demand_count_field)
    if demand_weight_field:
        fields.append(demand_weight_field)
    if total_time_field:
        fields.append(total_time_field)
    if total_weighted_time_field:
        fields.append(total_weighted_time_field)

    fac_map = {}

    with arcpy.da.SearchCursor(FACILITIES_ALL, fields) as cursor:
        for row in cursor:
            oid = int(row[0])

            idx = 1

            name = u""
            if name_field:
                name = to_text(row[idx])
                idx += 1

            fac_type = u""
            if fac_type_field:
                fac_type = to_text(row[idx])
                idx += 1

            demand_count = 0
            if demand_count_field:
                demand_count = to_int(row[idx], 0)
                idx += 1

            demand_weight = 0.0
            if demand_weight_field:
                demand_weight = to_float(row[idx], 0.0)
                idx += 1

            total_time = 0.0
            if total_time_field:
                total_time = to_float(row[idx], 0.0)
                idx += 1

            total_weighted_time = 0.0
            if total_weighted_time_field:
                total_weighted_time = to_float(row[idx], 0.0)
                idx += 1

            fac_map[oid] = {
                "facility_id": oid,
                "hub_name": name,
                "facility_type": fac_type,
                "facility_demand_count": demand_count,
                "facility_demand_weight": demand_weight,
                "facility_total_time": total_time,
                "facility_total_weighted_time": total_weighted_time
            }

    msg(u"  Facilities 数量：{}".format(len(fac_map)))

    return fac_map


# =========================================================
# 3. 汇总 allocation_lines
# =========================================================

def summarize_allocation_lines(fac_map):
    msg(u"\n[SUMMARY] 汇总 allocation_lines_k3 时间统计")

    fields_now = list_field_names(ALLOCATION_LINES)
    msg(u"  allocation_lines_k3 字段：{}".format(u", ".join(fields_now)))

    facility_id_field = get_first_existing_field(
        ALLOCATION_LINES,
        ["FacilityID", "FacilityID_1"]
    )

    demand_id_field = get_first_existing_field(
        ALLOCATION_LINES,
        ["DemandID", "DemandOID", "DemandID_1"]
    )

    weight_field = get_first_existing_field(
        ALLOCATION_LINES,
        ["Weight", "DemandWeight", "DemandWei", "pop", "POP"]
    )

    time_field = get_first_existing_field(
        ALLOCATION_LINES,
        ["Total_Minutes", "Total_Minut", "Total_Min", "Total_Time", "Minutes", "Total_Impedance"]
    )

    weighted_time_field = get_first_existing_field(
        ALLOCATION_LINES,
        ["TotalWeighted_Minutes", "TotalWeighted_Minut", "TotalWeighted", "TotalWeigh"]
    )

    if facility_id_field is None:
        raise Exception(u"[ERROR] allocation_lines_k3 中找不到 FacilityID 字段。")

    if time_field is None:
        raise Exception(
            u"[ERROR] allocation_lines_k3 中找不到时间字段。现有字段：{}".format(
                u", ".join(fields_now)
            )
        )

    msg(u"[OK] FacilityID 字段：{}".format(facility_id_field))
    msg(u"[OK] 时间字段：{}".format(time_field))

    if weight_field:
        msg(u"[OK] 权重字段：{}".format(weight_field))
    else:
        msg(u"[WARN] 未找到 Weight 字段，将按每个需求点权重=1 统计。")

    if weighted_time_field:
        msg(u"[OK] 加权时间字段：{}".format(weighted_time_field))
    else:
        msg(u"[WARN] 未找到 TotalWeighted 字段，将用 time × weight 计算。")

    read_fields = [facility_id_field, time_field]

    if demand_id_field:
        read_fields.append(demand_id_field)

    if weight_field:
        read_fields.append(weight_field)

    if weighted_time_field:
        read_fields.append(weighted_time_field)

    stats = {}
    detail_rows = []

    with arcpy.da.SearchCursor(ALLOCATION_LINES, read_fields) as cursor:
        for row in cursor:
            idx = 0

            fid = to_int(row[idx], None)
            idx += 1

            t = to_float(row[idx], None)
            idx += 1

            if fid is None or t is None:
                continue

            demand_id = u""
            if demand_id_field:
                demand_id = to_text(row[idx])
                idx += 1

            weight = 1.0
            if weight_field:
                weight = to_float(row[idx], 0.0)
                idx += 1

            weighted_time = None
            if weighted_time_field:
                weighted_time = to_float(row[idx], None)
                idx += 1

            if weighted_time is None:
                weighted_time = t * weight

            if fid not in stats:
                fac_info = fac_map.get(fid, {})

                stats[fid] = {
                    "facility_id": fid,
                    "hub_name": fac_info.get("hub_name", u""),
                    "facility_type": fac_info.get("facility_type", u""),
                    "line_count": 0,
                    "total_weight": 0.0,
                    "sum_time": 0.0,
                    "sum_weighted_time": 0.0,
                    "min_time": None,
                    "max_time": None,
                    "count_0_120": 0,
                    "count_120_240": 0,
                    "count_over_240": 0
                }

            s = stats[fid]

            s["line_count"] += 1
            s["total_weight"] += weight
            s["sum_time"] += t
            s["sum_weighted_time"] += weighted_time

            if s["min_time"] is None or t < s["min_time"]:
                s["min_time"] = t

            if s["max_time"] is None or t > s["max_time"]:
                s["max_time"] = t

            if t <= 120:
                s["count_0_120"] += 1
            elif t <= 240:
                s["count_120_240"] += 1
            else:
                s["count_over_240"] += 1

            detail_rows.append({
                "facility_id": fid,
                "hub_name": s["hub_name"],
                "demand_id": demand_id,
                "minutes": t,
                "weight": weight,
                "weighted_minutes": weighted_time
            })

    summary_rows = []

    for fid in sorted(stats.keys()):
        s = stats[fid]

        avg_time = ""
        weighted_avg_time = ""

        if s["line_count"] > 0:
            avg_time = s["sum_time"] / float(s["line_count"])

        if s["total_weight"] > 0:
            weighted_avg_time = s["sum_weighted_time"] / float(s["total_weight"])

        summary_rows.append({
            "facility_id": s["facility_id"],
            "hub_name": s["hub_name"],
            "facility_type": s["facility_type"],
            "demand_count": s["line_count"],
            "demand_weight": s["total_weight"],
            "avg_minutes": avg_time,
            "weighted_avg_minutes": weighted_avg_time,
            "min_minutes": s["min_time"],
            "max_minutes": s["max_time"],
            "count_0_120": s["count_0_120"],
            "count_120_240": s["count_120_240"],
            "count_over_240": s["count_over_240"],
            "sum_minutes": s["sum_time"],
            "sum_weighted_minutes": s["sum_weighted_time"]
        })

    return summary_rows, detail_rows


# =========================================================
# 4. 输出 GDB 表
# =========================================================

def export_gdb_table(summary_rows):
    msg(u"\n[EXPORT] 输出 GDB 统计表")

    safe_delete(OUT_TABLE)

    arcpy.CreateTable_management(LA_GDB, "selected_hubs_time_summary_k3")

    arcpy.AddField_management(OUT_TABLE, "facility_id", "LONG")
    arcpy.AddField_management(OUT_TABLE, "hub_name", "TEXT", field_length=100)
    arcpy.AddField_management(OUT_TABLE, "fac_type", "TEXT", field_length=50)
    arcpy.AddField_management(OUT_TABLE, "dem_count", "LONG")
    arcpy.AddField_management(OUT_TABLE, "dem_weight", "DOUBLE")
    arcpy.AddField_management(OUT_TABLE, "avg_min", "DOUBLE")
    arcpy.AddField_management(OUT_TABLE, "wavg_min", "DOUBLE")
    arcpy.AddField_management(OUT_TABLE, "min_min", "DOUBLE")
    arcpy.AddField_management(OUT_TABLE, "max_min", "DOUBLE")
    arcpy.AddField_management(OUT_TABLE, "cnt_0_120", "LONG")
    arcpy.AddField_management(OUT_TABLE, "cnt_120_240", "LONG")
    arcpy.AddField_management(OUT_TABLE, "cnt_over240", "LONG")
    arcpy.AddField_management(OUT_TABLE, "sum_min", "DOUBLE")
    arcpy.AddField_management(OUT_TABLE, "sum_wmin", "DOUBLE")

    fields = [
        "facility_id",
        "hub_name",
        "fac_type",
        "dem_count",
        "dem_weight",
        "avg_min",
        "wavg_min",
        "min_min",
        "max_min",
        "cnt_0_120",
        "cnt_120_240",
        "cnt_over240",
        "sum_min",
        "sum_wmin"
    ]

    with arcpy.da.InsertCursor(OUT_TABLE, fields) as cursor:
        for r in summary_rows:
            cursor.insertRow([
                r["facility_id"],
                r["hub_name"],
                r["facility_type"],
                r["demand_count"],
                r["demand_weight"],
                r["avg_minutes"],
                r["weighted_avg_minutes"],
                r["min_minutes"],
                r["max_minutes"],
                r["count_0_120"],
                r["count_120_240"],
                r["count_over_240"],
                r["sum_minutes"],
                r["sum_weighted_minutes"]
            ])

    msg(u"[OUT] {}".format(OUT_TABLE))


# =========================================================
# 5. 主程序
# =========================================================

def main():
    arcpy.env.overwriteOutput = True

    msg(u"==========================================")
    msg(u"04b K=3 分发点时间计算表生成")
    msg(u"==========================================")

    check_exists(LA_GDB, "Location-Allocation GDB")
    check_exists(FACILITIES_ALL, "facilities_all_k3")
    check_exists(SELECTED_HUBS, "selected_hubs_k3")
    check_exists(ALLOCATION_LINES, "allocation_lines_k3")

    fac_map = build_facility_map()

    summary_rows, detail_rows = summarize_allocation_lines(fac_map)

    headers_summary = [
        "facility_id",
        "hub_name",
        "facility_type",
        "demand_count",
        "demand_weight",
        "avg_minutes",
        "weighted_avg_minutes",
        "min_minutes",
        "max_minutes",
        "count_0_120",
        "count_120_240",
        "count_over_240",
        "sum_minutes",
        "sum_weighted_minutes"
    ]

    headers_detail = [
        "facility_id",
        "hub_name",
        "demand_id",
        "minutes",
        "weight",
        "weighted_minutes"
    ]

    write_csv(OUT_CSV, summary_rows, headers_summary)
    write_csv(OUT_DETAIL_CSV, detail_rows, headers_detail)

    export_gdb_table(summary_rows)

    msg(u"\n[SUMMARY]")
    for r in summary_rows:
        msg(
            u"  {0}: 需求点={1}, 人口权重={2}, 平均时间={3}, 加权平均时间={4}, 最大时间={5}".format(
                r["hub_name"],
                r["demand_count"],
                r["demand_weight"],
                r["avg_minutes"],
                r["weighted_avg_minutes"],
                r["max_minutes"]
            )
        )

    msg(u"\n==========================================")
    msg(u"04b 完成")
    msg(u"==========================================")
    msg(u"CSV：{}".format(OUT_CSV))
    msg(u"明细 CSV：{}".format(OUT_DETAIL_CSV))
    msg(u"GDB 表：{}".format(OUT_TABLE))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        msg(u"\n[ERROR] 脚本运行失败：{}".format(e))
        msg(traceback.format_exc())
        raise