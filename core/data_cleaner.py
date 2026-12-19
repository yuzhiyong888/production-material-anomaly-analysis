import datetime
import itertools
import re
from typing import Any, Dict, List, Optional, Tuple
import openpyxl

# 常见空白及不可见字符正则
WHITESPACE_RE = re.compile(r"^[\s\u3000\xa0\u200b\u200c\u200d\ufeff]+|[\s\u3000\xa0\u200b\u200c\u200d\ufeff]+$")
FLOAT_INT_STR_RE = re.compile(r"^([+-]?\d+)\.0+$")

# 三张表的标准列名及常见同义列名映射（增强对实际业务导出的兼容性）
PLAN_COL_ALIASES = {
    "序号": ["序号", "行号", "NO", "No"],
    "合同详情": ["合同详情", "合同名称", "项目名称", "合同信息", "客户及项目"],
    "销售订单号": ["销售订单号", "销售订单-行项目", "完整销售订单号", "生产令号"],
    "计划交期": ["计划交期", "交货期", "合同交期", "计划完工日期"],
    "计划周度": ["计划周度", "周度计划", "排产周度", "周次"],
    "大车配套件": ["大车配套件", "大车缺件", "大车配套情况"],
    "小车配套件": ["小车配套件", "小车缺件", "小车配套情况"],
    "电气配套件": ["电气配套件", "电气缺件", "电气配套情况"],
}

PO_COL_ALIASES = {
    "销售订单": ["销售订单", "销售订单号(主)", "销售凭证"],
    "销售订单行项目": ["销售订单行项目", "销售订单项目", "销售行项目", "行项目"],
    "采购订单创建日期": ["采购订单创建日期", "创建日期", "下单日期", "采购日期"],
    "采购订单": ["采购订单", "采购订单号", "采购凭证"],
    "采购订单行项目": ["采购订单行项目", "采购行项目", "采购订单项目"],
    "采购组描述": ["采购组描述", "采购组", "采购员/采购组"],
    "物料编码": ["物料编码", "物料号", "物料代码", "图号/物料编码"],
    "物料描述": ["物料描述", "物料名称", "名称及规格"],
    "采购数量": ["采购数量", "订单数量", "下单数量"],
    "收货数量": ["收货数量", "实际收货数量", "已收货数量", "到货数量"],
    "采购订单状态": ["采购订单状态", "订单状态", "采购状态", "状态"],
    "采购申请行项目文本": ["采购申请行项目文本", "采购申请文本", "申请文本", "PR行文本"],
    "采购订单备注": ["采购订单备注", "订单备注", "采购备注", "备注"],
}

SHORTAGE_COL_ALIASES = {
    "序号": ["序号", "行号", "NO", "No"],
    "销售订单号": ["销售订单号", "完整销售订单号", "销售订单-行项目"],
    "物料编码": ["物料编码", "物料号", "物料代码"],
    "物料描述": ["物料描述", "物料名称", "缺件名称"],
    "缺件数量": ["缺件数量", "报缺数量", "短缺数量", "需求缺口"],
}


def clean_text(val: Any, strip_ws: bool = True, is_code_or_id: bool = False) -> str:
    """
    将任意单元格值安全转换为文本：
    1. 清除无意义的前后空格（含全角空格、零宽字符）
    2. 避免 Excel 数字格式产生 .0 后缀或科学计数法
    3. 严格保留前导零
    """
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer():
            return str(int(round(val)))
        return f"{val:.4f}".rstrip("0").rstrip(".")

    text = str(val)
    if strip_ws:
        text = WHITESPACE_RE.sub("", text)

    if is_code_or_id and text:
        # 处理诸如 "100001.0" 或 "0010.0" 的 Excel 浮点字符串化残留，同时保留前导零
        m = FLOAT_INT_STR_RE.match(text)
        if m:
            text = m.group(1)
    return text


def parse_number(val: Any) -> float:
    """安全解析数量字段，遇到空值或异常字符返回 0.0"""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    text = clean_text(val, strip_ws=True, is_code_or_id=False)
    if not text:
        return 0.0
    text = text.replace(",", "").replace("，", "")
    # 提取首个有效数值
    m = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    if m:
        try:
            return float(m.group(0))
        except ValueError:
            return 0.0
    return 0.0


def format_qty(val: float) -> Any:
    """如果数量为整数则返回 int，否则保留最多 2 位小数，便于界面与 Excel 展示"""
    if val is None:
        return 0
    if abs(val - round(val)) < 1e-6:
        return int(round(val))
    return round(val, 2)


def _extract_cell_text(cell: Any, is_code_or_id: bool = False, strip_ws: bool = True) -> str:
    """
    从 openpyxl Cell 对象提取文本，同时识别自定义前导零数字格式（如 '0000'）
    """
    val = cell.value
    if val is None:
        return ""
    if is_code_or_id and isinstance(val, (int, float)):
        num_fmt = getattr(cell, "number_format", "") or ""
        if isinstance(val, int) or (isinstance(val, float) and val.is_integer()):
            int_val = int(round(val))
            # 如果单元格设置了诸如 "0000" 的纯零数字格式，按格式补齐前导零
            if re.fullmatch(r"0{2,}", num_fmt.strip()):
                return str(int_val).zfill(len(num_fmt.strip()))
            return str(int_val)
    return clean_text(val, strip_ws=strip_ws, is_code_or_id=is_code_or_id)


def read_excel_table(
    file_source: Any,
    col_aliases: Dict[str, List[str]],
    code_columns: List[str],
    strip_ws: bool = True,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    读取 Excel 首个有效工作表，自动匹配标准列名，保留原始行号 `_source_row`。
    返回：(标准化记录列表, 缺失的标准列名列表)

    为支持企业级数万行数据，采用 openpyxl read_only 流式读取，
    仅缓存前 5 行用于表头定位，避免把整张表一次性载入内存。
    """
    wb = openpyxl.load_workbook(file_source, data_only=True, read_only=True)
    try:
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=False)

        header_candidates: List[List[Any]] = []
        for _ in range(5):
            try:
                header_candidates.append(list(next(rows_iter)))
            except StopIteration:
                break
        if not header_candidates:
            return [], list(col_aliases.keys())

        best_header_idx = 0
        best_match_count = -1
        all_alias_set = {alias for aliases in col_aliases.values() for alias in aliases}
        for idx, row_cells in enumerate(header_candidates):
            headers = [clean_text(c.value, strip_ws=True) for c in row_cells]
            match_count = sum(1 for h in headers if h in all_alias_set)
            if match_count > best_match_count:
                best_match_count = match_count
                best_header_idx = idx

        header_cells = header_candidates[best_header_idx]
        raw_headers = [clean_text(c.value, strip_ws=True) for c in header_cells]

        col_index_map: Dict[str, int] = {}
        missing_cols: List[str] = []
        for std_col, aliases in col_aliases.items():
            found_idx = None
            for alias in aliases:
                if alias in raw_headers:
                    found_idx = raw_headers.index(alias)
                    break
            if found_idx is not None:
                col_index_map[std_col] = found_idx
            else:
                missing_cols.append(std_col)

        records: List[Dict[str, Any]] = []
        code_col_set = set(code_columns)

        def append_record(row_cells: List[Any], source_row: int) -> None:
            if all(c.value is None or clean_text(c.value) == "" for c in row_cells):
                return
            record: Dict[str, Any] = {"_source_row": source_row}
            for std_col in col_aliases.keys():
                c_idx = col_index_map.get(std_col)
                if c_idx is not None and c_idx < len(row_cells):
                    record[std_col] = _extract_cell_text(
                        row_cells[c_idx],
                        is_code_or_id=(std_col in code_col_set),
                        strip_ws=strip_ws,
                    )
                else:
                    record[std_col] = ""
            records.append(record)

        data_rows = itertools.chain(
            header_candidates[best_header_idx + 1 :],
            rows_iter,
        )
        for offset, row_cells in enumerate(data_rows, start=best_header_idx + 2):
            append_record(list(row_cells), offset)

        return records, missing_cols
    finally:
        wb.close()


def combine_sales_order(
    sales_order: str,
    sales_item: str,
    order_cfg: Dict[str, Any],
) -> Tuple[str, str, Optional[str]]:
    """
    根据可配置规则将采购明细表中的 `销售订单` 与 `销售订单行项目` 组合为完整销售订单号。
    返回：(完整销售订单号, 行项目前导零归一化容错键, 格式异常提示或None)
    """
    strip_ws = order_cfg.get("strip_whitespace", True)
    sep = order_cfg.get("separator", "-")
    template = order_cfg.get("template", "{sales_order}{sep}{sales_item}")

    so = clean_text(sales_order, strip_ws=strip_ws, is_code_or_id=True)
    item = clean_text(sales_item, strip_ws=strip_ws, is_code_or_id=True)

    if not so and not item:
        return "", "", "采购表销售订单与行项目均为空"

    # 如果销售订单中已经包含了横杠和行项目且行项目列为空
    if sep and sep in so and not item:
        parts = so.split(sep, 1)
        norm_item = parts[1].lstrip("0") or "0" if len(parts) > 1 else ""
        fallback_key = f"{parts[0]}{sep}{norm_item}" if len(parts) > 1 else so
        return so, fallback_key, "采购表销售订单列已含横杠且行项目列为空"

    if not so:
        return f"{sep}{item}", "", "采购表销售订单主号为空"
    if not item:
        return so, so, "采购表销售订单行项目为空"

    full_order = template.format(sales_order=so, sep=sep, sales_item=item)
    norm_item = item.lstrip("0") or "0"
    fallback_key = template.format(sales_order=so, sep=sep, sales_item=norm_item)
    return full_order, fallback_key, None


def validate_full_order_id(
    full_order_id: str,
    order_cfg: Dict[str, Any],
) -> Tuple[bool, str, str]:
    """
    校验完整销售订单号是否符合规范，并生成行项目前导零归一化键。
    返回：(是否格式合法, 行项目归一化键, 错误说明)
    """
    strip_ws = order_cfg.get("strip_whitespace", True)
    sep = order_cfg.get("separator", "-")
    regex_pattern = order_cfg.get("valid_order_regex", r"^[A-Za-z0-9]+-[A-Za-z0-9]+$")

    cleaned = clean_text(full_order_id, strip_ws=strip_ws, is_code_or_id=True)
    if not cleaned:
        return False, "", "销售订单号为空"

    if sep and sep not in cleaned:
        return False, cleaned, f"订单号格式错误：缺少分隔符“{sep}”（原始值：{cleaned}）"

    if regex_pattern:
        if not re.match(regex_pattern, cleaned):
            return False, cleaned, f"订单号格式错误：不符合“销售订单{sep}行项目”编码规范（原始值：{cleaned}）"

    if sep and sep in cleaned:
        parts = cleaned.split(sep, 1)
        if not parts[0] or not parts[1]:
            return False, cleaned, f"订单号格式错误：订单主号或行项目缺失（原始值：{cleaned}）"
        norm_item = parts[1].lstrip("0") or "0"
        fallback_key = f"{parts[0]}{sep}{norm_item}"
        return True, fallback_key, ""

    return True, cleaned, ""


def preprocess_shortage_records(
    raw_shortages: List[Dict[str, Any]],
    config: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    预处理《缺件明细表》记录：
    1. 校验销售订单号格式与物料编码是否为空
    2. 区分“重复导出数据”（全关键字段相同 -> 去重防重复计算）与“同车同料多笔报缺”（真实重复需求或不同部套报缺 -> 保留但标记累计值）
    返回：(有效待分析缺件记录列表, 数据质量异常/无法直接标准匹配的缺件记录列表)
    """
    order_cfg = config.get("order_combination", {})
    dup_cfg = config.get("duplicate_shortage_policy", {})
    dedup_exact = dup_cfg.get("deduplicate_exact_export_rows", True)

    valid_candidates: List[Dict[str, Any]] = []
    invalid_records: List[Dict[str, Any]] = []

    for row in raw_shortages:
        so_raw = row.get("销售订单号", "")
        mat_code = clean_text(row.get("物料编码", ""), is_code_or_id=True)
        mat_desc = clean_text(row.get("物料描述", ""))
        qty_str = clean_text(row.get("缺件数量", ""))
        qty_val = parse_number(qty_str)

        is_valid_so, fallback_so, err_msg = validate_full_order_id(so_raw, order_cfg)

        enriched = dict(row)
        enriched["销售订单号"] = clean_text(so_raw, is_code_or_id=True)
        enriched["物料编码"] = mat_code
        enriched["物料描述"] = mat_desc
        enriched["_shortage_qty"] = qty_val
        enriched["_fallback_so"] = fallback_so
        enriched["_is_valid_so"] = is_valid_so
        enriched["_so_error"] = err_msg

        if not is_valid_so or not mat_code:
            reasons = []
            if not is_valid_so:
                reasons.append(err_msg)
            if not mat_code:
                reasons.append("物料编码为空（不能仅靠物料名称精确匹配）")
            enriched["_quality_error"] = "；".join(reasons)
            invalid_records.append(enriched)
        else:
            valid_candidates.append(enriched)

    # 第一步：识别并去重“完全一致的重复导出数据”
    after_exact_dedup: List[Dict[str, Any]] = []
    if dedup_exact:
        exact_groups: Dict[Tuple[str, str, str, float], List[Dict[str, Any]]] = {}
        for item in valid_candidates:
            key = (
                item["销售订单号"],
                item["物料编码"],
                item["物料描述"],
                item["_shortage_qty"],
            )
            exact_groups.setdefault(key, []).append(item)

        for key, group in exact_groups.items():
            primary = dict(group[0])
            if len(group) > 1:
                rows_str = "、".join(str(g["_source_row"]) for g in group)
                primary["_dup_type"] = "重复导出数据"
                primary["_dup_note"] = (
                    f"检测到缺件表第 {rows_str} 行订单、物料、描述与数量完全相同，"
                    f"已识别为重复导出数据并去重合并（未重复累加缺件数量）"
                )
                primary["_merged_source_rows"] = [g["_source_row"] for g in group]
            else:
                primary["_dup_type"] = ""
                primary["_dup_note"] = ""
                primary["_merged_source_rows"] = [primary["_source_row"]]
            after_exact_dedup.append(primary)
    else:
        for item in valid_candidates:
            c = dict(item)
            c["_dup_type"] = ""
            c["_dup_note"] = ""
            c["_merged_source_rows"] = [c["_source_row"]]
            after_exact_dedup.append(c)

    # 第二步：识别同一（销售订单号 + 物料编码）下仍然存在的多笔不同报缺记录（真实重复需求/多工序报缺）
    so_mat_groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for item in after_exact_dedup:
        so_mat_groups.setdefault((item["销售订单号"], item["物料编码"]), []).append(item)

    final_valid_shortages: List[Dict[str, Any]] = []
    for (so, mat), group in so_mat_groups.items():
        total_shortage_qty = sum(g["_shortage_qty"] for g in group)
        all_rows_str = "、".join(str(g["_source_row"]) for g in group)
        for idx, g in enumerate(group, start=1):
            g["_vehicle_mat_total_shortage"] = total_shortage_qty
            g["_vehicle_mat_shortage_count"] = len(group)
            if len(group) > 1:
                note = (
                    f"同一订单({so})同一物料({mat})存在 {len(group)} 笔不同报缺记录"
                    f"（原缺件表第 {all_rows_str} 行，本行第{idx}笔报缺 {format_qty(g['_shortage_qty'])}，"
                    f"同车累计报缺 {format_qty(total_shortage_qty)}），请核实是否为不同部套/工序的真实叠加需求"
                )
                if g["_dup_note"]:
                    g["_dup_note"] = f"{g['_dup_note']}；{note}"
                else:
                    g["_dup_note"] = note
                g["_dup_type"] = "同车同料多笔报缺" if not g["_dup_type"] else f"{g['_dup_type']}+多笔报缺"
            final_valid_shortages.append(g)

    return final_valid_shortages, invalid_records
