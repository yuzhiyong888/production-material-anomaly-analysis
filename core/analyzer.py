from typing import Any, Dict, List, Optional, Set, Tuple
from core.config_loader import load_config
from core.data_cleaner import (
    PLAN_COL_ALIASES,
    PO_COL_ALIASES,
    SHORTAGE_COL_ALIASES,
    clean_text,
    combine_sales_order,
    format_qty,
    parse_number,
    preprocess_shortage_records,
    read_excel_table,
    validate_full_order_id,
)
from core.rules_engine import analyze_single_po_record, build_multi_po_summary


def analyze_three_tables(
    plan_file: Any,
    po_file: Any,
    shortage_file: Any,
    custom_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    执行《生产作业计划表》、《采购明细表》、《缺件明细表》三表全量关联与异常识别。
    """
    config = load_config()
    if custom_config:
        for k, v in custom_config.items():
            if isinstance(v, dict) and isinstance(config.get(k), dict):
                config[k].update(v)
            else:
                config[k] = v

    order_cfg = config.get("order_combination", {})
    strip_ws = order_cfg.get("strip_whitespace", True)
    allow_fallback = order_cfg.get("allow_item_leading_zero_fallback", True)

    # 1. 全文本安全读取三张表
    plan_raw, plan_missing_cols = read_excel_table(
        plan_file,
        PLAN_COL_ALIASES,
        code_columns=["序号", "销售订单号"],
        strip_ws=strip_ws,
    )
    po_raw, po_missing_cols = read_excel_table(
        po_file,
        PO_COL_ALIASES,
        code_columns=["销售订单", "销售订单行项目", "采购订单", "采购订单行项目", "物料编码"],
        strip_ws=strip_ws,
    )
    shortage_raw, shortage_missing_cols = read_excel_table(
        shortage_file,
        SHORTAGE_COL_ALIASES,
        code_columns=["序号", "销售订单号", "物料编码"],
        strip_ws=strip_ws,
    )

    unmatched_and_quality_rows: List[Dict[str, Any]] = []

    # 2. 构建《生产作业计划表》索引（按销售订单号）
    plan_exact_map: Dict[str, Dict[str, Any]] = {}
    plan_fallback_map: Dict[str, Dict[str, Any]] = {}
    valid_plan_vehicles: List[Dict[str, Any]] = []

    for row in plan_raw:
        so_id = clean_text(row.get("销售订单号", ""), strip_ws=strip_ws, is_code_or_id=True)
        is_valid, fb_key, err_msg = validate_full_order_id(so_id, order_cfg)
        row["销售订单号"] = so_id
        row["_is_valid_so"] = is_valid
        row["_fallback_so"] = fb_key
        if not is_valid:
            unmatched_and_quality_rows.append(
                {
                    "来源表": "生产作业计划表",
                    "原表行号": row.get("_source_row", ""),
                    "销售订单号": so_id or "(空)",
                    "物料编码": "-",
                    "物料描述": row.get("合同详情", ""),
                    "数量信息": "-",
                    "异常类别": "数据质量异常-计划表订单号格式错误",
                    "问题详情": err_msg,
                    "人工核查建议": "请核查《生产作业计划表》该行销售订单号是否符合“订单-行项目”格式。",
                }
            )
        else:
            plan_exact_map[so_id] = row
            if fb_key not in plan_fallback_map:
                plan_fallback_map[fb_key] = row
            valid_plan_vehicles.append(row)

    # 3. 处理并索引《采购明细表》
    # 核心关联键：(完整销售订单号, 物料编码) -> List[PO]
    po_exact_index: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    po_fallback_index: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    po_by_material: Dict[str, Set[str]] = {}

    for row in po_raw:
        so_main = row.get("销售订单", "")
        so_item = row.get("销售订单行项目", "")
        mat_code = clean_text(row.get("物料编码", ""), strip_ws=strip_ws, is_code_or_id=True)
        full_so, fb_so, combine_warn = combine_sales_order(so_main, so_item, order_cfg)
        is_valid_so, _, so_err = validate_full_order_id(full_so, order_cfg)

        row["_full_sales_order"] = full_so
        row["_fallback_so"] = fb_so
        row["物料编码"] = mat_code
        row["_combine_warn"] = combine_warn or ""

        if not is_valid_so or not mat_code:
            err_parts = []
            if combine_warn:
                err_parts.append(combine_warn)
            if not is_valid_so:
                err_parts.append(so_err)
            if not mat_code:
                err_parts.append("采购表物料编码为空")
            unmatched_and_quality_rows.append(
                {
                    "来源表": "采购明细表",
                    "原表行号": row.get("_source_row", ""),
                    "销售订单号": full_so or "(空)",
                    "物料编码": mat_code or "(空)",
                    "物料描述": row.get("物料描述", ""),
                    "数量信息": f"采购:{row.get('采购数量', '')} / 收货:{row.get('收货数量', '')}",
                    "异常类别": "数据质量异常-采购表关键键缺失或格式错误",
                    "问题详情": "；".join(err_parts),
                    "人工核查建议": f"请核查《采购明细表》第 {row.get('_source_row', '')} 行（采购单号：{row.get('采购订单', '')}）的销售订单、行项目及物料编码。",
                }
            )
            continue

        po_exact_index.setdefault((full_so, mat_code), []).append(row)
        po_fallback_index.setdefault((fb_so, mat_code), []).append(row)
        po_by_material.setdefault(mat_code, set()).add(full_so)

    # 4. 预处理《缺件明细表》（格式校验、物料编码空值检测、重复导出去重 vs 真实重复需求识别）
    valid_shortages, invalid_shortages = preprocess_shortage_records(shortage_raw, config)

    detail_rows: List[Dict[str, Any]] = []
    material_summary_rows: List[Dict[str, Any]] = []

    # 统计计数器（对应首页八大指标，按报缺物料项维度统计主指标，同时提供明细行维度计数）
    stat_suspected_exception_count = 0
    stat_received_still_short_count = 0
    stat_design_change_count = 0
    stat_backlog_count = 0
    stat_substitution_count = 0
    stat_unmatched_count = 0
    stat_partial_received_count = 0
    stat_multi_po_count = 0
    stat_conflict_count = 0
    stat_shortage_gt_po_count = 0

    seq_counter = 1

    def _get_plan_info(so_id: str, fb_so: str) -> Tuple[Dict[str, Any], str]:
        """查找对应车辆的生产作业计划信息"""
        if so_id in plan_exact_map:
            return plan_exact_map[so_id], ""
        if allow_fallback and fb_so and fb_so in plan_fallback_map:
            # 确保订单主号严格一致（保留主订单号前导零）
            sep = order_cfg.get("separator", "-")
            if sep in so_id and sep in plan_fallback_map[fb_so]["销售订单号"]:
                if so_id.split(sep, 1)[0] == plan_fallback_map[fb_so]["销售订单号"].split(sep, 1)[0]:
                    return (
                        plan_fallback_map[fb_so],
                        f"计划表行项目前导零容错匹配(计划表原号:{plan_fallback_map[fb_so]['销售订单号']})",
                    )
        return {}, "该销售订单号未在《生产作业计划表》中找到对应车辆记录"

    # 5. 处理有效缺件记录的关联与规则引擎判定
    for sh in valid_shortages:
        so_id = sh["销售订单号"]
        fb_so = sh["_fallback_so"]
        mat_code = sh["物料编码"]
        mat_desc = sh["物料描述"]
        shortage_qty = sh["_shortage_qty"]
        vehicle_mat_total_shortage = sh.get("_vehicle_mat_total_shortage", shortage_qty)
        dup_note = sh.get("_dup_note", "")
        dup_type = sh.get("_dup_type", "")

        plan_info, plan_warn = _get_plan_info(so_id, fb_so)
        if plan_warn:
            unmatched_and_quality_rows.append(
                {
                    "来源表": "缺件明细表",
                    "原表行号": sh.get("_source_row", ""),
                    "销售订单号": so_id,
                    "物料编码": mat_code,
                    "物料描述": mat_desc,
                    "数量信息": f"报缺:{format_qty(shortage_qty)}",
                    "异常类别": "跨表未匹配-缺件车辆不在生产作业计划表中",
                    "问题详情": plan_warn,
                    "人工核查建议": "请核查该销售订单是否属于其他排产批次或计划表漏导。",
                }
            )

        plan_parts_summary = (
            f"大车:{plan_info.get('大车配套件', '-') or '-'} | "
            f"小车:{plan_info.get('小车配套件', '-') or '-'} | "
            f"电气:{plan_info.get('电气配套件', '-') or '-'}"
            if plan_info
            else "未关联到计划表部套信息"
        )

        # 查找匹配的采购记录（精确匹配优先，其次可选行项目前导零容错）
        matched_pos = po_exact_index.get((so_id, mat_code), [])
        match_mode_note = ""
        if not matched_pos and allow_fallback and fb_so:
            sep = order_cfg.get("separator", "-")
            candidates = po_fallback_index.get((fb_so, mat_code), [])
            # 严格校验销售订单主号必须完全相同（保护主订单前导零）
            so_main_part = so_id.split(sep, 1)[0] if sep in so_id else so_id
            filtered_candidates = [
                c
                for c in candidates
                if (
                    c["_full_sales_order"].split(sep, 1)[0]
                    if sep in c["_full_sales_order"]
                    else c["_full_sales_order"]
                )
                == so_main_part
            ]
            if filtered_candidates:
                matched_pos = filtered_candidates
                raw_po_so_set = sorted({c["_full_sales_order"] for c in filtered_candidates})
                match_mode_note = (
                    f"行项目前导零差异容错关联（缺件表:{so_id} <-> 采购表:{'/'.join(raw_po_so_set)}）"
                )

        # 情况 A：没有对应采购记录（类型六）
        if not matched_pos:
            tags = ["没有对应采购记录"]
            if dup_type:
                tags.append(dup_type)

            material_order_set = po_by_material.get(mat_code, set())
            total_other_orders = len(material_order_set) - (1 if so_id in material_order_set else 0)
            other_orders = sorted(material_order_set - {so_id})[:5]
            other_order_hint = ""
            if other_orders:
                sample_orders = "、".join(other_orders[:3])
                more_txt = f" 等{total_other_orders}台车" if total_other_orders > 3 else ""
                other_order_hint = (
                    f"（注：采购表中其他订单[{sample_orders}{more_txt}]存在该物料编码记录，"
                    f"系统已严格隔离未跨车关联，请核查是否下单挂错销售订单号）"
                )

            fact_text = (
                f"【已确认数据事实】缺件表（第{sh['_source_row']}行）报缺 {format_qty(shortage_qty)}；"
                f"采购明细表中未检索到（销售订单号={so_id} + 物料编码={mat_code}）的任何采购记录。"
            )
            if dup_note:
                fact_text += f" {dup_note}。"

            prompt_text = "未查询到对应采购记录。"
            suggestion_text = (
                f"建议核查采购申请（PR）、采购订单创建情况、是否为车间自制件，或核实数据导出范围。{other_order_hint}"
            )

            stat_suspected_exception_count += 1
            stat_unmatched_count += 1

            unmatched_and_quality_rows.append(
                {
                    "来源表": "缺件明细表",
                    "原表行号": sh.get("_source_row", ""),
                    "销售订单号": so_id,
                    "物料编码": mat_code,
                    "物料描述": mat_desc,
                    "数量信息": f"报缺:{format_qty(shortage_qty)}",
                    "异常类别": "没有对应采购记录",
                    "问题详情": f"在采购明细表中找不到订单 {so_id} + 物料 {mat_code} 的采购单",
                    "人工核查建议": suggestion_text,
                }
            )

            row_dict = {
                "结果序号": seq_counter,
                "销售订单号": so_id,
                "合同详情": plan_info.get("合同详情", "未在计划表中"),
                "计划交期": plan_info.get("计划交期", "-"),
                "计划周度": plan_info.get("计划周度", "-"),
                "计划表部套报缺概况": plan_parts_summary,
                "物料编码": mat_code,
                "物料描述": mat_desc,
                "采购表物料描述": "-",
                "缺件数量": format_qty(shortage_qty),
                "缺件表原行号": sh.get("_source_row", ""),
                "采购订单号": "无对应采购单",
                "采购订单行项目": "-",
                "采购创建日期": "-",
                "采购组描述": "-",
                "采购数量": 0,
                "收货数量": 0,
                "采购订单状态": "无采购记录",
                "采购申请文本": "-",
                "采购订单备注": "-",
                "采购表原行号": "-",
                "单行采购分类": "无对应采购记录",
                "关联采购单总数": 0,
                "有效采购单数": 0,
                "已删除采购单数": 0,
                "有效采购总数量": 0,
                "有效收货总数量": 0,
                "一对多采购分类明细": "无匹配采购记录",
                "已确认数据事实": fact_text,
                "异常类型": " | ".join(tags),
                "异常类型列表": tags,
                "系统提示": prompt_text,
                "建议排查方向": suggestion_text,
                "是否疑似异常": True,
            }
            detail_rows.append(row_dict)
            material_summary_rows.append(row_dict)
            seq_counter += 1
            continue

        # 情况 B：匹配到 1 条或多条采购记录
        po_analyses: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        for po in matched_pos:
            analysis = analyze_single_po_record(po, vehicle_mat_total_shortage, config)
            po_analyses.append((po, analysis))

        multi_summary = build_multi_po_summary(po_analyses)
        total_po_cnt = multi_summary["total_po_count"]
        valid_po_qty_sum = multi_summary["valid_po_qty_sum"]
        valid_rec_qty_sum = multi_summary["valid_rec_qty_sum"]

        # 汇总该（销售订单 + 物料编码）层面的全局异常标签
        agg_tags: List[str] = []
        agg_prompts: List[str] = []
        agg_suggestions: List[str] = []

        for _, ana in po_analyses:
            for t in ana["row_tags"]:
                if t not in agg_tags:
                    agg_tags.append(t)
            for p in ana["row_prompts"]:
                if p not in agg_prompts:
                    agg_prompts.append(p)
            for s in ana["row_suggestions"]:
                if s not in agg_suggestions:
                    agg_suggestions.append(s)

        # 若多笔有效采购的累计收货量已经 >= 报缺量，也触发类型一（采购已收货，但生产仍报缺）
        if (
            valid_rec_qty_sum >= vehicle_mat_total_shortage > 0
            and "采购已收货，但生产仍报缺" not in agg_tags
        ):
            agg_tags.insert(0, "采购已收货，但生产仍报缺")
            agg_prompts.append(
                f"有效采购单累计收货数量（{format_qty(valid_rec_qty_sum)}）已达到或超过当前报缺数量（{format_qty(vehicle_mat_total_shortage)}），疑似库存占用、物料分配或数据同步异常。"
            )
            agg_suggestions.append(
                "建议核查累计已收货实物的当前库位、领料记录及是否被他车借用。"
            )

        # 类型七：同一物料存在多条采购记录
        if total_po_cnt >= 2:
            if "同一物料存在多条采购记录" not in agg_tags:
                agg_tags.append("同一物料存在多条采购记录")
            agg_prompts.append(
                f"同一销售订单、同一物料编码存在 {total_po_cnt} 条采购记录"
                f"（有效 {multi_summary['valid_po_count']} 条，已删除 {multi_summary['deleted_po_count']} 条，已删除订单数量未计入有效采购量）。"
            )
            agg_suggestions.append(
                "建议分别核对有效采购单、已删除采购单、已收货与未收货记录及各自备注，确认删旧单补新单或分批交货执行情况。"
            )

        # 检查：缺件数量大于有效采购总数量（当存在有效采购单但有效采购总额小于报缺量时）
        if multi_summary["valid_po_count"] > 0 and vehicle_mat_total_shortage > valid_po_qty_sum:
            agg_tags.append("缺件数量大于采购数量")
            agg_prompts.append(
                f"当前报缺数量（{format_qty(vehicle_mat_total_shortage)}）大于有效采购总数量（{format_qty(valid_po_qty_sum)}，已剔除删除订单）。"
            )
            agg_suggestions.append(
                "建议核查是否存在漏下采购申请、分批采购尚未建单、损耗补料需求或 BOM 定额差异。"
            )

        # 若所有关联采购单均为已删除，且无有效采购单
        if multi_summary["valid_po_count"] == 0 and multi_summary["deleted_po_count"] > 0:
            agg_prompts.append(
                "注意：该缺件物料关联的所有采购订单均处于删除/取消状态，当前有效采购数量为 0。"
            )
            agg_suggestions.append(
                "必须人工核实删单后的替代方案（新物料编码采购单、利库调拨单或代用审批单）是否已实际落地。"
            )

        if dup_type:
            agg_tags.append(dup_type)
        if match_mode_note:
            agg_prompts.append(match_mode_note)

        is_exception = len(agg_tags) > 0
        if not is_exception:
            agg_tags_display = ["正常采购在途（正常缺件）"]
            agg_prompts.append("采购订单状态正常在途，尚未收货，属于正常待到货缺件。")
            agg_suggestions.append("按计划交期常规跟进供应商交货进度即可。")
        else:
            agg_tags_display = agg_tags

        # 更新统计指标（以每个缺件物料项为基准计数）
        if is_exception:
            stat_suspected_exception_count += 1
        if "采购已收货，但生产仍报缺" in agg_tags:
            stat_received_still_short_count += 1
        if "采购订单删除——设计变更" in agg_tags:
            stat_design_change_count += 1
        if "采购订单删除——利用积压" in agg_tags:
            stat_backlog_count += 1
        if "采购订单删除——代用" in agg_tags:
            stat_substitution_count += 1
        if "部分收货" in agg_tags:
            stat_partial_received_count += 1
        if "同一物料存在多条采购记录" in agg_tags:
            stat_multi_po_count += 1
        if "采购状态与备注冲突" in agg_tags:
            stat_conflict_count += 1
        if "缺件数量大于采购数量" in agg_tags:
            stat_shortage_gt_po_count += 1

        fact_summary_base = (
            f"【已确认数据事实】缺件表（第{sh['_source_row']}行）报缺 {format_qty(shortage_qty)}；"
            f"{multi_summary['breakdown_text']}"
        )
        if dup_note:
            fact_summary_base += f" | 【重复需求甄别】：{dup_note}"
        if match_mode_note:
            fact_summary_base += f" | 【匹配说明】：{match_mode_note}"

        # 生成物料级聚合行（1个缺件物料对应1行）
        po_numbers_joined = "；".join(
            f"{p.get('采购订单', '')}-{p.get('采购订单行项目', '')}" for p, _ in po_analyses
        )
        po_statuses_joined = "；".join(
            f"[{p.get('采购订单', '')}] {p.get('采购订单状态', '')}" for p, _ in po_analyses
        )
        pr_texts_joined = "；".join(
            f"[{p.get('采购订单', '')}] {p.get('采购申请行项目文本', '') or '-'}"
            for p, _ in po_analyses
        )
        po_remarks_joined = "；".join(
            f"[{p.get('采购订单', '')}] {p.get('采购订单备注', '') or '-'}"
            for p, _ in po_analyses
        )

        material_summary_rows.append(
            {
                "结果序号": len(material_summary_rows) + 1,
                "销售订单号": so_id,
                "合同详情": plan_info.get("合同详情", "未在计划表中"),
                "计划交期": plan_info.get("计划交期", "-"),
                "计划周度": plan_info.get("计划周度", "-"),
                "计划表部套报缺概况": plan_parts_summary,
                "物料编码": mat_code,
                "物料描述": mat_desc,
                "采购组描述": "多条采购/跨组待核查" if len({p.get("采购组描述", "") for p, _ in po_analyses}) > 1 else (po_analyses[0][0].get("采购组描述", "") if po_analyses else "-"),
                "缺件数量": format_qty(shortage_qty),
                "缺件表原行号": sh.get("_source_row", ""),
                "采购订单号": po_numbers_joined,
                "采购订单行项目": f"共{total_po_cnt}行",
                "采购数量": format_qty(valid_po_qty_sum),
                "收货数量": format_qty(valid_rec_qty_sum),
                "采购订单状态": po_statuses_joined,
                "采购申请文本": pr_texts_joined,
                "采购订单备注": po_remarks_joined,
                "关联采购单总数": total_po_cnt,
                "有效采购单数": multi_summary["valid_po_count"],
                "已删除采购单数": multi_summary["deleted_po_count"],
                "有效采购总数量": format_qty(valid_po_qty_sum),
                "有效收货总数量": format_qty(valid_rec_qty_sum),
                "已删除采购数量(不计入有效)": format_qty(multi_summary["deleted_po_qty_sum"]),
                "一对多采购分类明细": multi_summary["breakdown_text"],
                "已确认数据事实": fact_summary_base,
                "异常类型": " | ".join(agg_tags_display),
                "异常类型列表": agg_tags_display,
                "系统提示": " ".join(agg_prompts),
                "建议排查方向": " ".join(agg_suggestions),
                "是否疑似异常": is_exception,
            }
        )

        # 生成逐条保留原始采购记录的展开明细行（严禁只取第一条，严禁覆盖原始数据）
        for po_idx, (po_raw_item, po_ana) in enumerate(po_analyses, start=1):
            # 单行展示的异常标签：合并本行自身标签与同物料全局标签（如“同一物料存在多条采购记录”、“缺件数量大于采购数量”）
            combined_row_tags = list(po_ana["row_tags"])
            for global_tag in [
                "同一物料存在多条采购记录",
                "缺件数量大于采购数量",
                "采购已收货，但生产仍报缺",
            ]:
                if global_tag in agg_tags and global_tag not in combined_row_tags:
                    # 若本行是已删除单，不把“采购已收货”强加在已删除单上，但保留“同一物料存在多条采购记录”
                    if global_tag == "采购已收货，但生产仍报缺" and po_ana["is_deleted"]:
                        continue
                    combined_row_tags.append(global_tag)
            if dup_type and dup_type not in combined_row_tags:
                combined_row_tags.append(dup_type)

            if not combined_row_tags:
                if is_exception:
                    combined_row_tags = list(agg_tags_display)
                else:
                    combined_row_tags = ["正常采购在途（正常缺件）"]

            row_prompt_list = list(po_ana["row_prompts"])
            for gp in agg_prompts:
                if gp not in row_prompt_list:
                    row_prompt_list.append(gp)

            row_sugg_list = list(po_ana["row_suggestions"])
            for gs in agg_suggestions:
                if gs not in row_sugg_list:
                    row_sugg_list.append(gs)

            detail_rows.append(
                {
                    "结果序号": seq_counter,
                    "销售订单号": so_id,
                    "合同详情": plan_info.get("合同详情", "未在计划表中"),
                    "计划交期": plan_info.get("计划交期", "-"),
                    "计划周度": plan_info.get("计划周度", "-"),
                    "计划表部套报缺概况": plan_parts_summary,
                    "物料编码": mat_code,
                    "物料描述": mat_desc,
                    "采购表物料描述": po_raw_item.get("物料描述", ""),
                    "缺件数量": format_qty(shortage_qty),
                    "缺件表原行号": sh.get("_source_row", ""),
                    "采购订单号": po_raw_item.get("采购订单", ""),
                    "采购订单行项目": po_raw_item.get("采购订单行项目", ""),
                    "采购创建日期": po_raw_item.get("采购订单创建日期", ""),
                    "采购组描述": po_raw_item.get("采购组描述", ""),
                    "采购数量": format_qty(po_ana["po_qty"]),
                    "收货数量": format_qty(po_ana["rec_qty"]),
                    "采购订单状态": po_raw_item.get("采购订单状态", ""),
                    "采购申请文本": po_raw_item.get("采购申请行项目文本", ""),
                    "采购订单备注": po_raw_item.get("采购订单备注", ""),
                    "采购表原行号": po_raw_item.get("_source_row", ""),
                    "单行采购分类": f"({po_idx}/{total_po_cnt}) {po_ana['record_category']}",
                    "关联采购单总数": total_po_cnt,
                    "有效采购单数": multi_summary["valid_po_count"],
                    "已删除采购单数": multi_summary["deleted_po_count"],
                    "有效采购总数量": format_qty(valid_po_qty_sum),
                    "有效收货总数量": format_qty(valid_rec_qty_sum),
                    "一对多采购分类明细": multi_summary["breakdown_text"],
                    "已确认数据事实": fact_summary_base,
                    "异常类型": " | ".join(combined_row_tags),
                    "异常类型列表": combined_row_tags,
                    "系统提示": " ".join(row_prompt_list) if row_prompt_list else "正常采购在途。",
                    "建议排查方向": " ".join(row_sugg_list)
                    if row_sugg_list
                    else "按计划交期常规跟进供应商交货进度即可。",
                    "是否疑似异常": is_exception,
                }
            )
            seq_counter += 1

    # 6. 处理《缺件明细表》中因物料编码为空或订单号格式错误而无法直接标准匹配的异常记录
    for inv in invalid_shortages:
        so_id = inv.get("销售订单号", "") or "(订单号为空)"
        mat_code = inv.get("物料编码", "") or "(物料编码为空)"
        mat_desc = inv.get("物料描述", "")
        shortage_qty = inv.get("_shortage_qty", 0.0)
        q_err = inv.get("_quality_error", "关键字段缺失或格式错误")

        tags = []
        if not inv.get("_is_valid_so", False):
            tags.append("订单号格式错误")
        if not inv.get("物料编码", ""):
            tags.append("物料编码为空")
        tags.append("没有对应采购记录")

        plan_info = plan_exact_map.get(so_id, {})
        plan_parts_summary = (
            f"大车:{plan_info.get('大车配套件', '-') or '-'} | "
            f"小车:{plan_info.get('小车配套件', '-') or '-'} | "
            f"电气:{plan_info.get('电气配套件', '-') or '-'}"
            if plan_info
            else "未关联到计划表部套信息"
        )

        fact_text = (
            f"【已确认数据事实】缺件表（第{inv.get('_source_row', '')}行）报缺数量 {format_qty(shortage_qty)}，"
            f"物料描述“{mat_desc}”，但存在基础数据质量问题：{q_err}。"
        )
        prompt_text = f"无法精确匹配采购记录（{q_err}；注意：系统严禁仅依靠物料名称进行模糊匹配）。"
        sugg_text = (
            f"建议人工核查《缺件明细表》第 {inv.get('_source_row', '')} 行，"
            f"修正销售订单号格式（应为“销售订单-行项目”）并补全标准物料编码后重新分析。"
        )

        stat_suspected_exception_count += 1
        stat_unmatched_count += 1

        unmatched_and_quality_rows.append(
            {
                "来源表": "缺件明细表",
                "原表行号": inv.get("_source_row", ""),
                "销售订单号": so_id,
                "物料编码": mat_code,
                "物料描述": mat_desc,
                "数量信息": f"报缺:{format_qty(shortage_qty)}",
                "异常类别": " | ".join(tags),
                "问题详情": q_err,
                "人工核查建议": sugg_text,
            }
        )

        err_row = {
            "结果序号": seq_counter,
            "销售订单号": so_id,
            "合同详情": plan_info.get("合同详情", "格式错误/未匹配"),
            "计划交期": plan_info.get("计划交期", "-"),
            "计划周度": plan_info.get("计划周度", "-"),
            "计划表部套报缺概况": plan_parts_summary,
            "物料编码": mat_code,
            "物料描述": mat_desc,
            "采购表物料描述": "-",
            "缺件数量": format_qty(shortage_qty),
            "缺件表原行号": inv.get("_source_row", ""),
            "采购订单号": "无法匹配(数据异常)",
            "采购订单行项目": "-",
            "采购创建日期": "-",
            "采购组描述": "-",
            "采购数量": 0,
            "收货数量": 0,
            "采购订单状态": "未匹配",
            "采购申请文本": "-",
            "采购订单备注": "-",
            "采购表原行号": "-",
            "单行采购分类": "数据质量异常未匹配",
            "关联采购单总数": 0,
            "有效采购单数": 0,
            "已删除采购单数": 0,
            "有效采购总数量": 0,
            "有效收货总数量": 0,
            "一对多采购分类明细": q_err,
            "已确认数据事实": fact_text,
            "异常类型": " | ".join(tags),
            "异常类型列表": tags,
            "系统提示": prompt_text,
            "建议排查方向": sugg_text,
            "是否疑似异常": True,
        }
        detail_rows.append(err_row)
        material_summary_rows.append(err_row)
        seq_counter += 1

    # 7. 构建按车辆汇总视图（方便查看每台车的大车/小车/电气报缺描述与缺件异常全景）
    vehicle_map: Dict[str, Dict[str, Any]] = {}
    for vp in valid_plan_vehicles:
        so_id = vp["销售订单号"]
        vehicle_map[so_id] = {
            "销售订单号": so_id,
            "合同详情": vp.get("合同详情", ""),
            "计划交期": vp.get("计划交期", ""),
            "计划周度": vp.get("计划周度", ""),
            "大车配套件": vp.get("大车配套件", ""),
            "小车配套件": vp.get("小车配套件", ""),
            "电气配套件": vp.get("电气配套件", ""),
            "报缺物料项数": 0,
            "疑似异常项数": 0,
            "已收货仍报缺项数": 0,
            "设计变更项数": 0,
            "利用积压项数": 0,
            "代用项数": 0,
            "无采购记录项数": 0,
            "部分收货项数": 0,
            "多条采购记录项数": 0,
            "车辆状态结论": "无缺件明细记录",
        }

    for m_row in material_summary_rows:
        so_id = m_row["销售订单号"]
        if so_id not in vehicle_map:
            vehicle_map[so_id] = {
                "销售订单号": so_id,
                "合同详情": m_row.get("合同详情", "未在计划表中"),
                "计划交期": m_row.get("计划交期", "-"),
                "计划周度": m_row.get("计划周度", "-"),
                "大车配套件": "-",
                "小车配套件": "-",
                "电气配套件": "-",
                "报缺物料项数": 0,
                "疑似异常项数": 0,
                "已收货仍报缺项数": 0,
                "设计变更项数": 0,
                "利用积压项数": 0,
                "代用项数": 0,
                "无采购记录项数": 0,
                "部分收货项数": 0,
                "多条采购记录项数": 0,
                "车辆状态结论": "",
            }
        v_entry = vehicle_map[so_id]
        v_entry["报缺物料项数"] += 1
        t_list = m_row.get("异常类型列表", [])
        if m_row.get("是否疑似异常"):
            v_entry["疑似异常项数"] += 1
        if "采购已收货，但生产仍报缺" in t_list:
            v_entry["已收货仍报缺项数"] += 1
        if "采购订单删除——设计变更" in t_list:
            v_entry["设计变更项数"] += 1
        if "采购订单删除——利用积压" in t_list:
            v_entry["利用积压项数"] += 1
        if "采购订单删除——代用" in t_list:
            v_entry["代用项数"] += 1
        if "没有对应采购记录" in t_list:
            v_entry["无采购记录项数"] += 1
        if "部分收货" in t_list:
            v_entry["部分收货项数"] += 1
        if "同一物料存在多条采购记录" in t_list:
            v_entry["多条采购记录项数"] += 1

    vehicle_summary_rows: List[Dict[str, Any]] = []
    for so_id, v_entry in vehicle_map.items():
        if v_entry["报缺物料项数"] == 0:
            v_entry["车辆状态结论"] = "正常（缺件明细表无报缺）"
        elif v_entry["疑似异常项数"] == 0:
            v_entry["车辆状态结论"] = f"正常缺件在途（共{v_entry['报缺物料项数']}项在途）"
        else:
            v_entry["车辆状态结论"] = (
                f"需人工排查（共{v_entry['报缺物料项数']}项报缺，其中{v_entry['疑似异常项数']}项疑似异常）"
            )
        vehicle_summary_rows.append(v_entry)

    # 计算本次分析车辆数量（优先采用计划表有效车辆数；若计划表为空则采用缺件表涉及的有效车辆数）
    analyzed_vehicle_count = (
        len({v["销售订单号"] for v in valid_plan_vehicles})
        if valid_plan_vehicles
        else len({m["销售订单号"] for m in material_summary_rows if m["销售订单号"] != "(订单号为空)"})
    )

    total_shortage_items_count = len(material_summary_rows)

    stats = {
        "本次分析车辆数量": analyzed_vehicle_count,
        "报缺物料记录数量": total_shortage_items_count,
        "报缺表原始总行数": len(shortage_raw),
        "采购表原始总行数": len(po_raw),
        "展开后结果总行数": len(detail_rows),
        "疑似异常数量": stat_suspected_exception_count,
        "正常在途缺件数量": total_shortage_items_count - stat_suspected_exception_count,
        "已收货仍报缺数量": stat_received_still_short_count,
        "设计变更数量": stat_design_change_count,
        "利用积压数量": stat_backlog_count,
        "代用数量": stat_substitution_count,
        "未匹配记录数量": stat_unmatched_count,
        "部分收货数量": stat_partial_received_count,
        "多条采购记录数量": stat_multi_po_count,
        "状态与备注冲突数量": stat_conflict_count,
        "缺件大于采购数量": stat_shortage_gt_po_count,
        "独立未匹配与质量问题条数": len(unmatched_and_quality_rows),
    }

    return {
        "stats": stats,
        "detail_rows": detail_rows,
        "material_summary_rows": material_summary_rows,
        "vehicle_summary_rows": vehicle_summary_rows,
        "unmatched_and_quality_rows": unmatched_and_quality_rows,
        "missing_columns": {
            "plan": plan_missing_cols,
            "po": po_missing_cols,
            "shortage": shortage_missing_cols,
        },
        "applied_config": config,
    }
