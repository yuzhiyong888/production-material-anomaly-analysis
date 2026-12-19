import io
from typing import Any, List
import openpyxl
from core.analyzer import analyze_three_tables


def _make_excel_stream(headers: List[str], rows: List[List[Any]]) -> io.BytesIO:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    buf.seek(0)
    return buf


PLAN_HEADERS = [
    "序号",
    "合同详情",
    "销售订单号",
    "计划交期",
    "计划周度",
    "大车配套件",
    "小车配套件",
    "电气配套件",
]
PO_HEADERS = [
    "销售订单",
    "销售订单行项目",
    "采购订单创建日期",
    "采购订单",
    "采购订单行项目",
    "采购组描述",
    "物料编码",
    "物料描述",
    "采购数量",
    "收货数量",
    "采购订单状态",
    "采购申请行项目文本",
    "采购订单备注",
]
SHORTAGE_HEADERS = [
    "序号",
    "销售订单号",
    "物料编码",
    "物料描述",
    "缺件数量",
]


def test_multi_po_deleted_excluded_and_all_rows_preserved():
    """
    专项验证：
    1. 同一销售订单、同一物料编码存在多条采购记录时，必须保留所有匹配记录（不能只取第一条）。
    2. 已删除采购订单的数量绝不能计入有效采购数量。
    3. 允许同一物料同时显示多个异常标签（如：同一物料多条采购记录 + 设计变更 + 部分收货/已收货仍报缺）。
    """
    plan_s = _make_excel_stream(
        PLAN_HEADERS,
        [["1", "【测试数据】50t桥机", "100001-10", "2026-11-20", "47周", "缺车轮", "正常", "正常"]],
    )
    po_s = _make_excel_stream(
        PO_HEADERS,
        [
            # 第1条：已删除（设计变更），采购数量10，绝不能计入有效采购量
            ["100001", "10", "2026-10-01", "45001", "10", "一组", "00101001", "车轮组", 10, 0, "删除", "因设计变更取消", "图纸变更"],
            # 第2条：有效且已收货4件
            ["100001", "10", "2026-10-05", "45002", "10", "一组", "00101001", "车轮组", 4, 4, "已收货", "二次申购首批", "已入库"],
            # 第3条：有效且部分收货（采购6件，收货2件）
            ["100001", "10", "2026-10-06", "45003", "20", "一组", "00101001", "车轮组", 6, 2, "部分收货", "二次申购二批", "余量在途"],
        ],
    )
    short_s = _make_excel_stream(
        SHORTAGE_HEADERS,
        [["1", "100001-10", "00101001", "车轮组", 6]],
    )

    res = analyze_three_tables(plan_s, po_s, short_s)
    # 明细表必须完整保留 3 条采购记录
    assert len(res["detail_rows"]) == 3
    assert len(res["material_summary_rows"]) == 1

    mat_row = res["material_summary_rows"][0]
    # 有效采购总数量应为 4 + 6 = 10（剔除已删除的 10），有效收货总数量为 4 + 2 = 6
    assert mat_row["有效采购总数量"] == 10
    assert mat_row["有效收货总数量"] == 6
    assert mat_row["已删除采购数量(不计入有效)"] == 10
    assert mat_row["有效采购单数"] == 2
    assert mat_row["已删除采购单数"] == 1

    tags = mat_row["异常类型列表"]
    assert "同一物料存在多条采购记录" in tags
    assert "采购订单删除——设计变更" in tags
    assert "部分收货" in tags
    assert "采购已收货，但生产仍报缺" in tags


def test_strict_vehicle_isolation_and_leading_zeros():
    """
    专项验证：
    1. 不得把其他销售订单的采购记录错误关联进来（防跨车串单）。
    2. 严格保留订单号与物料编码前导零（如 0100001-10 与 100001-10 为不同订单，绝不混淆）。
    3. 自动清除前后空格。
    """
    plan_s = _make_excel_stream(
        PLAN_HEADERS,
        [
            ["1", "【测试】一号车", "0100001-0010", "2026-11-20", "47周", "缺减速机", "-", "-"],
            ["2", "【测试】二号车", "100001-0010", "2026-11-21", "47周", "缺减速机", "-", "-"],
        ],
    )
    # 采购表中只有二号车 100001-0010 有采购单，一号车 0100001-0010 无采购单
    po_s = _make_excel_stream(
        PO_HEADERS,
        [
            [" 100001 ", " 0010 ", "2026-10-01", "45009", "10", "一组", " 00202002 ", "减速机", 2, 2, "已完工", "正常", "完工"],
        ],
    )
    short_s = _make_excel_stream(
        SHORTAGE_HEADERS,
        [
            ["1", " 0100001-0010 ", "00202002", "减速机", 2],
            ["2", "100001-0010", " 00202002 ", "减速机", 2],
        ],
    )

    res = analyze_three_tables(plan_s, po_s, short_s)
    by_so = {r["销售订单号"]: r for r in res["material_summary_rows"]}

    # 0100001-0010 必须识别为“没有对应采购记录”，绝不能串入 100001-0010 的采购单
    assert "0100001-0010" in by_so
    assert "没有对应采购记录" in by_so["0100001-0010"]["异常类型列表"]
    assert by_so["0100001-0010"]["有效采购总数量"] == 0

    # 100001-0010 必须正常关联到已完工采购单，并保留物料编码前导零 00202002
    assert "100001-0010" in by_so
    assert by_so["100001-0010"]["物料编码"] == "00202002"
    assert "采购已收货，但生产仍报缺" in by_so["100001-0010"]["异常类型列表"]


def test_duplicate_shortage_export_vs_real_repeat_demand():
    """
    专项验证：
    区分《缺件明细表》中的“重复导出数据”（完全相同的行 -> 防重去重）与“同车同料不同报缺记录”（保留并提示人工核实）。
    """
    plan_s = _make_excel_stream(
        PLAN_HEADERS,
        [["1", "【测试】起重机", "100005-10", "2026-11-20", "47周", "-", "-", "-"]],
    )
    po_s = _make_excel_stream(
        PO_HEADERS,
        [
            ["100005", "10", "2026-10-01", "45010", "10", "一组", "00101001", "车轮组", 4, 0, "在途", "", ""],
            ["100005", "10", "2026-10-01", "45011", "10", "二组", "00202001", "卷筒组", 5, 0, "在途", "", ""],
        ],
    )
    short_s = _make_excel_stream(
        SHORTAGE_HEADERS,
        [
            # 00101001 的两行完全一致 -> 重复导出数据，去重后只算 1 条且缺件数量保持为 4（不翻倍成8）
            ["1", "100005-10", "00101001", "车轮组", 4],
            ["2", "100005-10", "00101001", "车轮组", 4],
            # 00202001 的两行数量/描述不同 -> 疑似不同部套真实重复报缺（3 + 4 = 7 > 采购量 5）
            ["3", "100005-10", "00202001", "卷筒组(主起升)", 3],
            ["4", "100005-10", "00202001", "卷筒组(副起升)", 4],
        ],
    )

    res = analyze_three_tables(plan_s, po_s, short_s)
    mat_rows = res["material_summary_rows"]
    # 4 行原表记录：前 2 行合并为 1 条，后 2 行保留为 2 条，合计 3 条
    assert len(mat_rows) == 3

    wheel_rows = [r for r in mat_rows if r["物料编码"] == "00101001"]
    assert len(wheel_rows) == 1
    assert wheel_rows[0]["缺件数量"] == 4
    assert "重复导出数据" in wheel_rows[0]["异常类型列表"]
    assert "缺件数量大于采购数量" not in wheel_rows[0]["异常类型列表"]

    drum_rows = [r for r in mat_rows if r["物料编码"] == "00202001"]
    assert len(drum_rows) == 2
    assert "缺件数量大于采购数量" in drum_rows[0]["异常类型列表"]


def test_empty_material_code_malformed_order_and_custom_separator():
    """
    专项验证：
    1. 物料编码为空、订单号格式错误不会导致程序崩溃，且单独输出到未匹配异常表。
    2. 订单组合规则支持自定义配置（如将分隔符改为 '/'）。
    """
    plan_s = _make_excel_stream(
        PLAN_HEADERS,
        [["1", "【测试】门机", "100008/20", "2026-11-25", "48周", "-", "-", "-"]],
    )
    po_s = _make_excel_stream(
        PO_HEADERS,
        [
            ["100008", "20", "2026-10-02", "45088", "10", "三组", "00303001", "变频器", 2, 0, "删除", "", "利用积压库存调拨"],
        ],
    )
    short_s = _make_excel_stream(
        SHORTAGE_HEADERS,
        [
            ["1", "100008/20", "00303001", "变频器", 2],
            ["2", "100008/20", "", "无物料编码的电气辅件", 5],
            ["3", "BAD_ORDER_NO_SEP", "00303002", "PLC柜", 1],
        ],
    )

    custom_cfg = {
        "order_combination": {
            "separator": "/",
            "template": "{sales_order}{sep}{sales_item}",
            "valid_order_regex": r"^[A-Za-z0-9]+/[A-Za-z0-9]+$",
        }
    }
    res = analyze_three_tables(plan_s, po_s, short_s, custom_config=custom_cfg)
    assert res["stats"]["利用积压数量"] == 1
    assert res["stats"]["未匹配记录数量"] == 2

    unm_categories = [u["异常类别"] for u in res["unmatched_and_quality_rows"]]
    assert any("物料编码为空" in c for c in unm_categories)
    assert any("订单号格式错误" in c for c in unm_categories)
