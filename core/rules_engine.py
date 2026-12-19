from typing import Any, Dict, List, Tuple
from core.data_cleaner import clean_text, format_qty, parse_number


def is_status_deleted(status: str, status_cfg: Dict[str, List[str]]) -> bool:
    """判断采购订单状态是否为删除/取消/作废状态"""
    if not status:
        return False
    deleted_kws = status_cfg.get("deleted", ["删除", "已删除", "取消", "作废", "冻结"])
    return any(kw in status for kw in deleted_kws)


def is_status_completed_or_received(status: str, status_cfg: Dict[str, List[str]]) -> bool:
    """判断采购订单状态是否显示为已完工或已收货"""
    if not status:
        return False
    comp_kws = status_cfg.get(
        "completed_or_received",
        ["已完工", "已收货", "全部收货", "交货完成", "入库完成", "已完成", "收货完成"],
    )
    # 注意避免“未收货”、“部分收货”被“已收货”误命中（由于关键词均为“已收货”等明确词，额外排除“未收货”）
    if "未收货" in status or "部分收货" in status or "部分到货" in status:
        return False
    return any(kw in status for kw in comp_kws)


def match_keywords(text: str, keywords: List[str]) -> List[str]:
    """返回文本中命中的关键词列表"""
    if not text:
        return []
    text_upper = text.upper()
    matched = []
    for kw in keywords:
        if kw.upper() in text_upper:
            matched.append(kw)
    return matched


def analyze_single_po_record(
    po: Dict[str, Any],
    shortage_qty: float,
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """
    对单条采购记录进行独立的状态分类与异常标签识别。
    绝不修改原始字段，仅附加结构化分析属性。
    """
    status_cfg = config.get("status_keywords", {})
    remark_cfg = config.get("remark_keywords", {})

    status_str = clean_text(po.get("采购订单状态", ""))
    pr_text = clean_text(po.get("采购申请行项目文本", ""))
    po_remark = clean_text(po.get("采购订单备注", ""))
    combined_remark = f"{pr_text} {po_remark}".strip()

    po_qty = parse_number(po.get("采购数量", 0))
    rec_qty = parse_number(po.get("收货数量", 0))

    deleted = is_status_deleted(status_str, status_cfg)
    comp_or_rec_status = is_status_completed_or_received(status_str, status_cfg)

    design_kws = match_keywords(combined_remark, remark_cfg.get("design_change", []))
    backlog_kws = match_keywords(combined_remark, remark_cfg.get("backlog_utilization", []))
    sub_kws = match_keywords(combined_remark, remark_cfg.get("substitution", []))
    cancel_kws = match_keywords(combined_remark, remark_cfg.get("cancel_intent_in_remark", []))

    row_tags: List[str] = []
    row_prompts: List[str] = []
    row_suggestions: List[str] = []

    # 1. 删除订单细分判定（类型二、类型三、类型四）
    if deleted:
        if design_kws:
            row_tags.append("采购订单删除——设计变更")
            row_prompts.append(
                f"疑似设计变更导致原采购订单取消（命中关键词：{'/'.join(design_kws)}）。"
            )
            row_suggestions.append(
                "建议核查变更后的物料编码、设计变更通知单（ECN）及新物料重新采购情况，确认车间缺件表是否仍按旧物料报缺。"
            )
        if backlog_kws:
            row_tags.append("采购订单删除——利用积压")
            row_prompts.append(
                f"疑似计划利用已有库存而取消采购（命中关键词：{'/'.join(backlog_kws)}）。"
            )
            row_suggestions.append(
                "建议核查库存数量、可用状态及实际分配/调拨情况，切勿因备注利库即直接认定实物已到位。"
            )
        if sub_kws:
            row_tags.append("采购订单删除——代用")
            row_prompts.append(
                f"疑似使用替代物料导致原采购订单取消（命中关键词：{'/'.join(sub_kws)}）。"
            )
            row_suggestions.append(
                "建议核查代用审批单、替代物料编码及实际齐套情况，确认车间是否知晓代用方案。"
            )
        if not (design_kws or backlog_kws or sub_kws):
            row_tags.append("采购订单已删除(原因待核查)")
            row_prompts.append("采购订单状态为删除，但申请文本与备注未明确标注变更/利库/代用原因。")
            row_suggestions.append("建议联系采购员核查删单原因，确认是否已另行下单或取消需求。")

        # 检查删除状态与收货数量的冲突
        if rec_qty > 0:
            row_tags.append("采购状态与备注冲突")
            row_prompts.append(
                f"采购订单状态为“{status_str}”，但实际收货数量为 {format_qty(rec_qty)}（大于0），状态与收货数据冲突。"
            )
            row_suggestions.append(
                "建议核查是否存在先收货后删单、冲销未完成或 ERP 状态导出异常。"
            )
    else:
        # 2. 有效（非删除）采购订单判定
        # 类型五：部分收货（采购数量 > 收货数量 > 0）
        is_partial = po_qty > rec_qty > 0
        if is_partial:
            row_tags.append("部分收货")
            row_prompts.append(
                f"采购部分收货（采购数量 {format_qty(po_qty)}，实际收货 {format_qty(rec_qty)}）。"
                "注意：不能简单用采购数量减收货数量来认定生产缺件数量。"
            )
            row_suggestions.append(
                "建议核查已收货部分是否已发放至本车位或被其他订单占用，并向采购跟进剩余未交货数量的预计到货期。"
            )

        # 类型一：采购已收货，但生产仍报缺
        # 判断条件：采购订单显示已完工、已收货，或存在实际收货数量（收货>=采购>0，或虽未改状态但已收货>=缺件数，或状态显示已完工/已收货）
        if comp_or_rec_status or (po_qty > 0 and rec_qty >= po_qty):
            row_tags.append("采购已收货，但生产仍报缺")
            row_prompts.append(
                "疑似库存占用、物料分配、库存地点、数据同步或其他业务异常（注意：采购已收货不代表物料一定可以用于该台车，不得直接判断为库存错误）。"
            )
            row_suggestions.append(
                "建议核查 ERP/WMS 库存地点、是否被其他车辆借用/占用、质检（IQC）是否待检未入库，或车间领料后未更新缺件明细表。"
            )
        elif is_partial and rec_qty >= shortage_qty > 0:
            # 部分收货但已收货数量已经大于等于当前报缺数量
            row_tags.append("采购已收货，但生产仍报缺")
            row_prompts.append(
                f"虽为部分收货，但已收货数量（{format_qty(rec_qty)}）已不小于当前报缺数量（{format_qty(shortage_qty)}）而生产仍报缺，疑似库存占用、分配或同步异常。"
            )
            row_suggestions.append(
                "建议核查已收货的实物去向及库位分配情况，确认是否被挪用或待检。"
            )

        # 检查有效订单下的“采购状态与备注/数量冲突”
        conflict_reasons = []
        if comp_or_rec_status and rec_qty <= 0:
            conflict_reasons.append(f"订单状态显示“{status_str}”，但收货数量为 0")
        if "未收货" in status_str and rec_qty > 0:
            conflict_reasons.append(f"订单状态显示“{status_str}”，但实际收货数量为 {format_qty(rec_qty)}")
        if cancel_kws or (
            (design_kws or backlog_kws or sub_kws)
            and any(w in combined_remark for w in ["取消", "删除", "不采", "作废", "停采", "改用"])
        ):
            conflict_reasons.append(
                f"订单状态为有效（“{status_str}”），但备注/申请文本含取消或变更替代描述（“{combined_remark}”）"
            )

        if conflict_reasons:
            row_tags.append("采购状态与备注冲突")
            row_prompts.append("；".join(conflict_reasons) + "。")
            row_suggestions.append(
                "建议人工核对采购订单审批流与最新变更通知，确认该采购单是否应作删单处理或收货数据漏录。"
            )

    # 分类标识（用于类型七多条采购记录拆解展示）
    if deleted:
        record_category = "已删除采购记录"
    elif rec_qty > 0 and rec_qty >= po_qty > 0:
        record_category = "有效采购-全部收货"
    elif rec_qty > 0:
        record_category = "有效采购-部分收货"
    elif comp_or_rec_status:
        record_category = "有效采购-状态已收货/完工"
    else:
        record_category = "有效采购-未收货(在途)"

    return {
        "po_qty": po_qty,
        "rec_qty": rec_qty,
        "is_deleted": deleted,
        "is_comp_or_rec_status": comp_or_rec_status,
        "record_category": record_category,
        "row_tags": row_tags,
        "row_prompts": row_prompts,
        "row_suggestions": row_suggestions,
        "combined_remark": combined_remark,
    }


def build_multi_po_summary(
    po_analyses: List[ Tuple[Dict[str, Any], Dict[str, Any]] ]
) -> Dict[str, Any]:
    """
    针对同一（销售订单号 + 物料编码）下的所有采购记录进行汇总统计：
    严格遵守：
    1. 不得将已删除采购订单的数量直接计入有效采购数量。
    2. 分别统计并展示：有效采购记录、已删除采购记录、已收货记录、未收货记录、各条记录对应的备注。
    """
    total_count = len(po_analyses)
    valid_records = []
    deleted_records = []
    received_records = []
    unreceived_records = []
    remark_items = []

    valid_po_qty_sum = 0.0
    valid_rec_qty_sum = 0.0
    deleted_po_qty_sum = 0.0

    for po_raw, analysis in po_analyses:
        po_no = po_raw.get("采购订单", "") or "无单号"
        po_item = po_raw.get("采购订单行项目", "") or "-"
        po_id_label = f"{po_no}/{po_item}"
        p_qty = analysis["po_qty"]
        r_qty = analysis["rec_qty"]
        status = po_raw.get("采购订单状态", "") or "未标状态"
        rmk = analysis["combined_remark"] or "无备注"

        if analysis["is_deleted"]:
            deleted_po_qty_sum += p_qty
            deleted_records.append(
                f"{po_id_label}(状态:{status}, 原采购量:{format_qty(p_qty)}, 收货:{format_qty(r_qty)})"
            )
        else:
            valid_po_qty_sum += p_qty
            valid_rec_qty_sum += r_qty
            valid_records.append(
                f"{po_id_label}(状态:{status}, 采购:{format_qty(p_qty)}, 收货:{format_qty(r_qty)})"
            )
            if r_qty > 0 or analysis["is_comp_or_rec_status"]:
                received_records.append(
                    f"{po_id_label}(采购:{format_qty(p_qty)}, 已收:{format_qty(r_qty)}, 状态:{status})"
                )
            else:
                unreceived_records.append(
                    f"{po_id_label}(采购:{format_qty(p_qty)}, 未收货, 状态:{status})"
                )

        remark_items.append(f"[{po_id_label}] {rmk}")

    breakdown_text = (
        f"共关联 {total_count} 条采购记录 —— "
        f"【有效采购记录({len(valid_records)}条，有效采购合计:{format_qty(valid_po_qty_sum)}，有效收货合计:{format_qty(valid_rec_qty_sum)})】："
        f"{'；'.join(valid_records) if valid_records else '无'} | "
        f"【已删除采购记录({len(deleted_records)}条，已删单数量:{format_qty(deleted_po_qty_sum)}[未计入有效采购])】："
        f"{'；'.join(deleted_records) if deleted_records else '无'} | "
        f"【已收货记录({len(received_records)}条)】："
        f"{'；'.join(received_records) if received_records else '无'} | "
        f"【未收货记录({len(unreceived_records)}条)】："
        f"{'；'.join(unreceived_records) if unreceived_records else '无'} | "
        f"【各单备注】：{'；'.join(remark_items)}"
    )

    return {
        "total_po_count": total_count,
        "valid_po_count": len(valid_records),
        "deleted_po_count": len(deleted_records),
        "received_po_count": len(received_records),
        "unreceived_po_count": len(unreceived_records),
        "valid_po_qty_sum": valid_po_qty_sum,
        "valid_rec_qty_sum": valid_rec_qty_sum,
        "deleted_po_qty_sum": deleted_po_qty_sum,
        "valid_records_list": valid_records,
        "deleted_records_list": deleted_records,
        "received_records_list": received_records,
        "unreceived_records_list": unreceived_records,
        "remarks_list": remark_items,
        "breakdown_text": breakdown_text,
    }
