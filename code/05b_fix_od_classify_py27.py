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

OD_GDB = os.path.join(
    BASE_DIR,
    u"05_od_classify_outputs",
    u"od_classify.gdb"
)

ORIGINS_FC = os.path.join(OD_GDB, u"od_origins_hubs")
DESTINATIONS_FC = os.path.join(OD_GDB, u"od_destinations")
OD_LINES_FC = os.path.join(OD_GDB, u"od_lines_all")

# 原始需求点，用来保留 POP 点原始字段和几何
DEST_POINTS = os.path.join(
    BASE_DIR,
    u"01_prepare_outputs",
    u"vector",
    u"pop_demand_points_1km.shp"
)

OUT_DIR = os.path.join(BASE_DIR, u"05_od_classify_outputs")
OUT_GDB = OD_GDB

DEST_ID_FIELD = "demand_id"
DEST_POP_FIELD = "pop"

T_URGENT = 120.0
T_REGULAR = 240.0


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


def count_features(fc):
    return int(arcpy.GetCount_management(fc).getOutput(0))


def add_field_if_not_exists(fc, field_name, field_type, field_length=None):
    if field_exists(fc, field_name):
        return

    if field_length:
        arcpy.AddField_management(fc, field_name, field_type, field_length=field_length)
    else:
        arcpy.AddField_management(fc, field_name, field_type)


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
# 2. 构建映射
# =========================================================

def build_origin_map():
    """
    OriginID -> hub_name
    """
    msg(u"\n[MAP] 构建 OriginID -> hub_name 映射")

    m = {}

    with arcpy.da.SearchCursor(ORIGINS_FC, ["OID@", "Name"]) as cursor:
        for oid, name in cursor:
            m[int(oid)] = to_text(name)

    msg(u"  Origins 数量：{}".format(len(m)))
    return m


def build_destination_map():
    """
    DestinationID -> demand_id
    这里使用 od_destinations 的 OID@ 与 Name。
    ODLines.DestinationID 对应的就是这个 OID。
    """
    msg(u"\n[MAP] 构建 DestinationID -> demand_id 映射")

    m = {}

    with arcpy.da.SearchCursor(DESTINATIONS_FC, ["OID@", "Name"]) as cursor:
        for oid, name in cursor:
            m[int(oid)] = norm_id(name)

    msg(u"  Destinations 数量：{}".format(len(m)))
    return m


def build_pop_map():
    """
    demand_id -> pop
    """
    msg(u"\n[MAP] 构建 demand_id -> pop 映射")

    m = {}

    with arcpy.da.SearchCursor(DEST_POINTS, [DEST_ID_FIELD, DEST_POP_FIELD]) as cursor:
        for did, pop in cursor:
            m[norm_id(did)] = to_float(pop, 0.0)

    msg(u"  原始需求点数量：{}".format(len(m)))
    return m


def get_time_field():
    possible = [
        "Total_Minutes",
        "Total_Minut",
        "Total_Min",
        "Total_Time",
        "Minutes",
        "Total_Impedance"
    ]

    f = get_first_existing_field(OD_LINES_FC, possible)

    if f is None:
        raise Exception(
            u"[ERROR] od_lines_all 中找不到时间字段。现有字段：{}".format(
                u", ".join(list_field_names(OD_LINES_FC))
            )
        )

    msg(u"[OK] OD 时间字段：{}".format(f))
    return f


# =========================================================
# 3. 计算每个需求点的最近分发点和分类
# =========================================================

def compute_class_rows():
    origin_map = build_origin_map()
    dest_map = build_destination_map()
    pop_map = build_pop_map()
    time_field = get_time_field()

    required = ["OriginID", "DestinationID", time_field]
    missing = [f for f in required if not field_exists(OD_LINES_FC, f)]

    if missing:
        raise Exception(
            u"[ERROR] od_lines_all 缺少字段：{}。现有字段：{}".format(
                missing,
                u", ".join(list_field_names(OD_LINES_FC))
            )
        )

    msg(u"\n[CLASSIFY] 读取 OD Lines，计算每个需求点最短 T_post")

    nearest = {}

    with arcpy.da.SearchCursor(OD_LINES_FC, ["OriginID", "DestinationID", time_field]) as cursor:
        for origin_id, dest_id, t in cursor:
            if origin_id is None or dest_id is None or t is None:
                continue

            origin_id = int(origin_id)
            dest_id = int(dest_id)

            demand_id = dest_map.get(dest_id, None)
            hub_name = origin_map.get(origin_id, u"")

            if demand_id is None or demand_id == u"":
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
# 4. 输出分类图层
# =========================================================

def export_classified(rows):
    msg(u"\n[EXPORT] 输出修正后的需求点分类结果")

    out_fc = os.path.join(OUT_GDB, "demand_access_class_fixed")
    safe_delete(out_fc)

    arcpy.CopyFeatures_management(DEST_POINTS, out_fc)

    add_field_if_not_exists(out_fc, "T_post", "DOUBLE")
    add_field_if_not_exists(out_fc, "near_hub", "TEXT", 100)
    add_field_if_not_exists(out_fc, "path_ok", "SHORT")
    add_field_if_not_exists(out_fc, "access_cls", "TEXT", 20)
    add_field_if_not_exists(out_fc, "serve_mode", "TEXT", 30)

    row_map = {}
    for r in rows:
        row_map[norm_id(r["demand_id"])] = r

    fields = [
        DEST_ID_FIELD,
        "T_post",
        "near_hub",
        "path_ok",
        "access_cls",
        "serve_mode"
    ]

    updated_reachable = 0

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
                row[2] = info["near_hub"]
                row[3] = info["path_ok"]
                row[4] = info["access_cls"]
                row[5] = info["serve_mode"]

                if info["path_ok"] == 1:
                    updated_reachable += 1

            cursor.updateRow(row)

    msg(u"[OUT] {}".format(out_fc))
    msg(u"[CHECK] 成功写入可达需求点数量：{}".format(updated_reachable))

    fld = arcpy.AddFieldDelimiters(out_fc, "access_cls")

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_I_2h_fixed"),
        "{} = 'I'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_II_2_4h_fixed"),
        "{} = 'II'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_LOW_over4h_fixed"),
        "{} = 'LOW'".format(fld)
    )

    export_selected(
        out_fc,
        os.path.join(OUT_GDB, "demand_III_no_path_fixed"),
        "{} = 'III'".format(fld)
    )

    return out_fc


# =========================================================
# 5. 输出统计
# =========================================================

def summarize(rows):
    msg(u"\n[SUMMARY] 输出修正后的 OD 分类统计")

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

    summary_csv = os.path.join(OUT_DIR, "od_access_summary_fixed.csv")
    detail_csv = os.path.join(OUT_DIR, "od_access_detail_fixed.csv")

    write_csv(
        summary_csv,
        summary_rows,
        ["access_cls", "demand_count", "population", "avg_T_post"]
    )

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


# =========================================================
# 6. 主程序
# =========================================================

def main():
    arcpy.env.overwriteOutput = True

    msg(u"==========================================")
    msg(u"05b 修复 OD 分类结果")
    msg(u"==========================================")

    check_exists(OD_GDB, "OD 输出 GDB")
    check_exists(ORIGINS_FC, "od_origins_hubs")
    check_exists(DESTINATIONS_FC, "od_destinations")
    check_exists(OD_LINES_FC, "od_lines_all")
    check_exists(DEST_POINTS, "原始 POP 需求点")

    rows = compute_class_rows()
    out_fc = export_classified(rows)
    summarize(rows)

    msg(u"\n==========================================")
    msg(u"05b 修复完成")
    msg(u"==========================================")
    msg(u"核心结果：{}".format(out_fc))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        msg(u"\n[ERROR] 脚本运行失败：{}".format(e))
        msg(traceback.format_exc())
        raise