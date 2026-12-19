import io
from typing import Any, Dict, List, Optional
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def _style_worksheet(
    ws: Any,
    headers: List[str],
    rows: List[List[Any]],
    text_col_indices: List[int],
    highlight_col_idx: Optional[int] = None,
    col_widths: Optional[Dict[int, int]] = None,
) -> None:
    """为工作表应用工业级专业表格样式、冻结首行、开启自动筛选并锁定文本格式"""
    header_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=9, color="1F2937")
    warn_fill = PatternFill(start_color="FFF7ED", end_color="FFF7ED", fill_type="solid")
    danger_fill = PatternFill(start_color="FEF2F2", end_color="FEF2F2", fill_type="solid")
    ok_fill = PatternFill(start_color="F0FDF4", end_color="F0FDF4", fill_type="solid")

    thin_side = Side(border_style="thin", color="D1D5DB")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # 写入表头
    ws.append(headers)
    ws.row_dimensions[1].height = 28
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    # 写入数据行
    text_col_set = set(text_col_indices)
    for r_idx, row_vals in enumerate(rows, start=2):
        ws.row_dimensions[r_idx].height = 24
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx)
            if c_idx in text_col_set:
                cell.number_format = "@"
                cell.value = "" if val is None else str(val)
            else:
                cell.value = val
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(
                horizontal="center" if c_idx <= 4 else "left",
                vertical="center",
                wrap_text=True,
            )

        if highlight_col_idx and highlight_col_idx <= len(row_vals):
            tag_str = str(row_vals[highlight_col_idx - 1] or "")
            row_fill = None
            if "正常采购在途" in tag_str or tag_str.startswith("正常"):
                row_fill = ok_fill
            elif any(
                k in tag_str
                for k in ["已收货", "没有对应采购记录", "冲突", "格式错误", "编码为空", "大于采购数量"]
            ):
                row_fill = danger_fill
            elif tag_str:
                row_fill = warn_fill

            if row_fill:
                for c_idx in range(1, len(headers) + 1):
                    ws.cell(row=r_idx, column=c_idx).fill = row_fill

    # 冻结首行与开启筛选
    ws.freeze_panes = "A2"
    if rows:
        last_col_letter = get_column_letter(len(headers))
        ws.auto_filter.ref = f"A1:{last_col_letter}{len(rows) + 1}"

    # 设置列宽
    for c_idx in range(1, len(headers) + 1):
        col_letter = get_column_letter(c_idx)
        if col_widths and c_idx in col_widths:
            ws.column_dimensions[col_letter].width = col_widths[c_idx]
        else:
            header_len = len(str(headers[c_idx - 1])) * 2 + 4
            ws.column_dimensions[col_letter].width = max(14, min(42, header_len))


def export_analysis_to_excel_bytes(
    analysis_result: Dict[str, Any],
    filtered_detail_rows: Optional[List[Dict[str, Any]]] = None,
) -> bytes:
    """
    将分析结果导出为多工作表 Excel 字节流：
    Sheet 1: 异常排查结果明细表（保留全部原始采购行）
    Sheet 2: 按缺件物料一对多汇总表
    Sheet 3: 按车辆排查汇总表
    Sheet 4: 未匹配与数据质量异常表（单独输出）
    Sheet 5: 分析统计概览与规则说明
    """
    wb = openpyxl.Workbook()
    # 移除默认空白页，按顺序创建
    ws_detail = wb.active
    ws_detail.title = "1_异常排查结果明细表"

    detail_source = (
        filtered_detail_rows
        if filtered_detail_rows is not None
        else analysis_result.get("detail_rows", [])
    )

    detail_headers = [
        "结果序号",
        "销售订单号",
        "物料编码",
        "物料描述",
        "缺件数量",
        "采购订单号",
        "采购订单行项目",
        "采购数量",
        "收货数量",
        "采购订单状态",
        "采购申请文本",
        "采购订单备注",
        "异常类型",
        "建议排查方向",
        "系统提示",
        "已确认数据事实",
        "一对多采购分类明细",
        "单行采购分类",
        "有效采购总数量(剔除删除单)",
        "有效收货总数量",
        "合同详情",
        "计划交期",
        "计划周度",
        "计划表部套报缺概况",
        "缺件表原行号",
        "采购表原行号",
    ]

    detail_matrix = []
    for r in detail_source:
        detail_matrix.append(
            [
                r.get("结果序号", ""),
                r.get("销售订单号", ""),
                r.get("物料编码", ""),
                r.get("物料描述", ""),
                r.get("缺件数量", 0),
                r.get("采购订单号", ""),
                r.get("采购订单行项目", ""),
                r.get("采购数量", 0),
                r.get("收货数量", 0),
                r.get("采购订单状态", ""),
                r.get("采购申请文本", ""),
                r.get("采购订单备注", ""),
                r.get("异常类型", ""),
                r.get("建议排查方向", ""),
                r.get("系统提示", ""),
                r.get("已确认数据事实", ""),
                r.get("一对多采购分类明细", ""),
                r.get("单行采购分类", ""),
                r.get("有效采购总数量", 0),
                r.get("有效收货总数量", 0),
                r.get("合同详情", ""),
                r.get("计划交期", ""),
                r.get("计划周度", ""),
                r.get("计划表部套报缺概况", ""),
                r.get("缺件表原行号", ""),
                r.get("采购表原行号", ""),
            ]
        )

    _style_worksheet(
        ws_detail,
        detail_headers,
        detail_matrix,
        text_col_indices=[2, 3, 6, 7, 25, 26],
        highlight_col_idx=13,
        col_widths={
            1: 10,
            2: 16,
            3: 18,
            4: 24,
            5: 12,
            6: 16,
            7: 15,
            8: 12,
            9: 12,
            10: 15,
            11: 26,
            12: 26,
            13: 32,
            14: 44,
            15: 38,
            16: 46,
            17: 46,
            18: 22,
            19: 22,
            20: 16,
            21: 26,
            22: 14,
            23: 14,
            24: 36,
            25: 14,
            26: 14,
        },
    )

    # Sheet 2: 按缺件物料一对多汇总表
    ws_mat = wb.create_sheet(title="2_按缺件物料一对多汇总表")
    mat_headers = [
        "汇总序号",
        "销售订单号",
        "物料编码",
        "物料描述",
        "缺件数量",
        "关联采购单总数",
        "有效采购单数",
        "已删除采购单数",
        "有效采购总数量",
        "有效收货总数量",
        "已删除采购数量(不计入有效)",
        "异常类型",
        "建议排查方向",
        "一对多采购分类明细",
        "采购订单号汇总",
        "采购状态汇总",
        "申请文本汇总",
        "采购备注汇总",
    ]
    mat_matrix = []
    for m in analysis_result.get("material_summary_rows", []):
        mat_matrix.append(
            [
                m.get("结果序号", ""),
                m.get("销售订单号", ""),
                m.get("物料编码", ""),
                m.get("物料描述", ""),
                m.get("缺件数量", 0),
                m.get("关联采购单总数", 0),
                m.get("有效采购单数", 0),
                m.get("已删除采购单数", 0),
                m.get("有效采购总数量", 0),
                m.get("有效收货总数量", 0),
                m.get("已删除采购数量(不计入有效)", 0),
                m.get("异常类型", ""),
                m.get("建议排查方向", ""),
                m.get("一对多采购分类明细", ""),
                m.get("采购订单号", ""),
                m.get("采购订单状态", ""),
                m.get("采购申请文本", ""),
                m.get("采购订单备注", ""),
            ]
        )
    _style_worksheet(
        ws_mat,
        mat_headers,
        mat_matrix,
        text_col_indices=[2, 3, 15],
        highlight_col_idx=12,
        col_widths={12: 32, 13: 44, 14: 48, 15: 24, 16: 24, 17: 28, 18: 28},
    )

    # Sheet 3: 按车辆排查汇总表
    ws_veh = wb.create_sheet(title="3_按车辆排查汇总表")
    veh_headers = [
        "销售订单号",
        "合同详情",
        "计划交期",
        "计划周度",
        "大车配套件(计划表描述)",
        "小车配套件(计划表描述)",
        "电气配套件(计划表描述)",
        "报缺物料项数",
        "疑似异常项数",
        "已收货仍报缺项数",
        "设计变更项数",
        "利用积压项数",
        "代用项数",
        "无采购记录项数",
        "部分收货项数",
        "多条采购记录项数",
        "车辆状态结论",
    ]
    veh_matrix = []
    for v in analysis_result.get("vehicle_summary_rows", []):
        veh_matrix.append(
            [
                v.get("销售订单号", ""),
                v.get("合同详情", ""),
                v.get("计划交期", ""),
                v.get("计划周度", ""),
                v.get("大车配套件", ""),
                v.get("小车配套件", ""),
                v.get("电气配套件", ""),
                v.get("报缺物料项数", 0),
                v.get("疑似异常项数", 0),
                v.get("已收货仍报缺项数", 0),
                v.get("设计变更项数", 0),
                v.get("利用积压项数", 0),
                v.get("代用项数", 0),
                v.get("无采购记录项数", 0),
                v.get("部分收货项数", 0),
                v.get("多条采购记录项数", 0),
                v.get("车辆状态结论", ""),
            ]
        )
    _style_worksheet(
        ws_veh,
        veh_headers,
        veh_matrix,
        text_col_indices=[1],
        highlight_col_idx=17,
        col_widths={1: 16, 2: 28, 5: 24, 6: 24, 7: 24, 17: 34},
    )

    # Sheet 4: 未匹配与数据质量异常表（单独输出）
    ws_unm = wb.create_sheet(title="4_未匹配与数据质量异常表")
    unm_headers = [
        "序号",
        "来源表",
        "原表行号",
        "销售订单号",
        "物料编码",
        "物料描述",
        "数量信息",
        "异常类别",
        "问题详情",
        "人工核查建议",
    ]
    unm_matrix = []
    for idx, u in enumerate(analysis_result.get("unmatched_and_quality_rows", []), start=1):
        unm_matrix.append(
            [
                idx,
                u.get("来源表", ""),
                u.get("原表行号", ""),
                u.get("销售订单号", ""),
                u.get("物料编码", ""),
                u.get("物料描述", ""),
                u.get("数量信息", ""),
                u.get("异常类别", ""),
                u.get("问题详情", ""),
                u.get("人工核查建议", ""),
            ]
        )
    _style_worksheet(
        ws_unm,
        unm_headers,
        unm_matrix,
        text_col_indices=[3, 4, 5],
        highlight_col_idx=8,
        col_widths={1: 8, 2: 18, 3: 12, 4: 18, 5: 18, 6: 26, 7: 18, 8: 30, 9: 40, 10: 46},
    )

    # Sheet 5: 分析统计概览
    ws_stat = wb.create_sheet(title="5_本次分析统计概览")
    stat_headers = ["统计指标名称", "指标数值", "口径与业务说明"]
    st = analysis_result.get("stats", {})
    stat_rows = [
        ["本次分析车辆数量", st.get("本次分析车辆数量", 0), "生产作业计划表中纳入分析的有效台车（销售订单号）总数"],
        ["报缺物料记录数量", st.get("报缺物料记录数量", 0), "缺件明细表经重复导出防重合并后的报缺物料记录总数"],
        ["疑似异常数量", st.get("疑似异常数量", 0), "触发至少一项异常识别规则、需要人工核查的报缺物料记录数"],
        ["已收货仍报缺数量", st.get("已收货仍报缺数量", 0), "类型一：采购订单显示已完工/已收货或实际收货已满足，但生产仍报缺"],
        ["设计变更数量", st.get("设计变更数量", 0), "类型二：采购订单状态为删除，且申请文本或备注含设计变更/图纸变更/技术变更"],
        ["利用积压数量", st.get("利用积压数量", 0), "类型三：采购订单状态为删除，且备注含利用积压/库存利用/利库"],
        ["代用数量", st.get("代用数量", 0), "类型四：采购订单状态为删除，且备注含代用/替代物料/物料替换"],
        ["未匹配记录数量", st.get("未匹配记录数量", 0), "类型六：缺件表存在报缺，但采购明细表无对应采购记录（含关键键缺失/格式错误无法匹配项）"],
        ["部分收货数量", st.get("部分收货数量", 0), "类型五：有效采购订单中，采购数量 > 收货数量 > 0"],
        ["同一物料多条采购记录数量", st.get("多条采购记录数量", 0), "类型七：同一销售订单+同一物料编码对应 2 条及以上采购记录"],
        ["采购状态与备注冲突数量", st.get("状态与备注冲突数量", 0), "扩展规则：有效订单但备注写取消/变更，或删除订单但存在收货数量等矛盾情形"],
        ["缺件数量大于采购数量", st.get("缺件大于采购数量", 0), "扩展规则：报缺数量大于剔除删除单后的有效采购总数量"],
        ["正常采购在途数量", st.get("正常在途缺件数量", 0), "采购单正常在途未到货，无状态冲突与删单异常的常规缺件"],
    ]
    _style_worksheet(
        ws_stat,
        stat_headers,
        stat_rows,
        text_col_indices=[],
        col_widths={1: 28, 2: 16, 3: 68},
    )

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()
