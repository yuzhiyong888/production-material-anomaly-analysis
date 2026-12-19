import datetime
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional


ISSUE_TYPE_CONFIG: Dict[str, Dict[str, Any]] = {
    "采购已收货，但生产仍报缺": {
        "code": "RECEIVED_STILL_SHORT",
        "title": "已收货仍报缺",
        "owner": "仓库",
        "team": "仓库 / 物流",
        "action": "核查实物库位、领料记录和跨车借用",
        "severity": 10,
    },
    "没有对应采购记录": {
        "code": "NO_PO",
        "title": "无对应采购单",
        "owner": "采购",
        "team": "采购计划",
        "action": "核查 PR、建单状态及订单号是否挂错",
        "severity": 9,
    },
    "采购状态与备注冲突": {
        "code": "STATUS_CONFLICT",
        "title": "状态与备注冲突",
        "owner": "采购",
        "team": "采购计划",
        "action": "确认系统状态、删单申请与收货实绩",
        "severity": 8,
    },
    "缺件数量大于采购数量": {
        "code": "QTY_GAP",
        "title": "采购数量不足",
        "owner": "采购",
        "team": "采购计划",
        "action": "核查补单、损耗补料及 BOM 定额差异",
        "severity": 7,
    },
    "部分收货": {
        "code": "PARTIAL",
        "title": "部分到货待齐",
        "owner": "采购",
        "team": "采购跟单",
        "action": "催交未到货数量，确认供应商交付计划",
        "severity": 5,
    },
    "采购订单删除——设计变更": {
        "code": "DESIGN_CHANGE",
        "title": "设计变更待闭环",
        "owner": "技术",
        "team": "技术 / 工艺",
        "action": "确认新图号、替代方案及重新采购闭环",
        "severity": 6,
    },
    "采购订单删除——代用": {
        "code": "SUBSTITUTION",
        "title": "代用方案待确认",
        "owner": "技术",
        "team": "技术 / 工艺",
        "action": "核查代用审批、新物料编码及领用记录",
        "severity": 5,
    },
    "采购订单删除——利用积压": {
        "code": "BACKLOG_USE",
        "title": "利库调拨待确认",
        "owner": "仓库",
        "team": "仓库 / 物控",
        "action": "核查积压件出库、改制和调拨记录",
        "severity": 5,
    },
    "同一物料存在多条采购记录": {
        "code": "MULTI_PO",
        "title": "一对多采购需核对",
        "owner": "采购",
        "team": "采购计划",
        "action": "核对删旧补新、分批交货及有效数量",
        "severity": 4,
    },
    "重复导出数据": {
        "code": "DUPLICATE_EXPORT",
        "title": "重复报缺导出",
        "owner": "计划",
        "team": "计划 / 车间",
        "action": "修正缺件表导出逻辑，避免重复统计",
        "severity": 3,
    },
    "同车同料多笔报缺": {
        "code": "REPEAT_DEMAND",
        "title": "同车同料多笔报缺",
        "owner": "计划",
        "team": "计划 / 车间",
        "action": "确认是否为不同部套或工序的真实叠加需求",
        "severity": 3,
    },
    "物料编码为空": {
        "code": "EMPTY_MATERIAL",
        "title": "物料编码缺失",
        "owner": "计划",
        "team": "主数据 / 车间",
        "action": "补全标准物料编码后重新分析",
        "severity": 7,
    },
    "订单号格式错误": {
        "code": "BAD_ORDER",
        "title": "订单号格式错误",
        "owner": "计划",
        "team": "主数据 / 车间",
        "action": "修正订单号格式后重新分析",
        "severity": 7,
    },
}

OWNER_ORDER = ["全部", "仓库", "采购", "技术", "计划"]
ISSUE_TYPE_ORDER = [item["title"] for item in ISSUE_TYPE_CONFIG.values()]


def _to_float(value: Any) -> float:
    try:
        return float(str(value).replace(",", "").strip() or 0)
    except (TypeError, ValueError):
        return 0.0


def _parse_date(value: Any) -> Optional[datetime.date]:
    text = str(value or "").strip()
    match = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", text)
    if not match:
        return None
    try:
        return datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _short_label(tag: str) -> str:
    cfg = ISSUE_TYPE_CONFIG.get(tag)
    if cfg:
        return cfg["title"]
    return str(tag or "其他异常")


def _pick_primary_tag(tags: List[str]) -> str:
    if not tags:
        return "其他异常"
    ranked = sorted(
        tags,
        key=lambda tag: ISSUE_TYPE_CONFIG.get(tag, {}).get("severity", 1),
        reverse=True,
    )
    return ranked[0]


def build_issue_insights(result: Dict[str, Any], reference_date: Optional[datetime.date] = None) -> Dict[str, Any]:
    """将逐行分析结果加工为问题清单、责任队列、热力矩阵与帕累托数据。"""
    rows = result.get("material_summary_rows", [])
    detail_rows = result.get("detail_rows", [])
    vehicle_rows = result.get("vehicle_summary_rows", [])
    stats = result.get("stats", {})

    purchase_group_map: Dict[tuple, str] = {}
    for detail in detail_rows:
        key = (
            str(detail.get("销售订单号") or ""),
            str(detail.get("物料编码") or ""),
        )
        group = str(detail.get("采购组描述") or "-")
        if group != "-":
            purchase_group_map[key] = group

    groups: Dict[tuple, Dict[str, Any]] = {}
    type_counter: Counter = Counter()
    owner_counter: Counter = Counter()
    severity_counter: Counter = Counter()

    for row in rows:
        if not row.get("是否疑似异常"):
            continue
        tags = list(row.get("异常类型列表") or [])
        if not tags:
            tags = ["其他异常"]
        primary = _pick_primary_tag(tags)
        cfg = ISSUE_TYPE_CONFIG.get(
            primary,
            {"code": "OTHER", "title": _short_label(primary), "owner": "计划", "team": "物控", "action": "人工核查该异常", "severity": 2},
        )
        owner = cfg["owner"]
        mat_code = str(row.get("物料编码") or "(未知物料)")
        mat_desc = str(row.get("物料描述") or "-")
        purchase_group = str(row.get("采购组描述") or "-")
        if purchase_group == "-":
            purchase_group = purchase_group_map.get(
                (str(row.get("销售订单号") or ""), str(row.get("物料编码") or "")),
                "-",
            )
        plan_week = str(row.get("计划周度") or "未排周度")
        group_key = (primary, mat_code, cfg["owner"])

        group = groups.get(group_key)
        if not group:
            group = {
                "issue_key": "ISS-%06d" % (len(groups) + 1),
                "type_code": cfg["code"],
                "primary_type": primary,
                "type_title": cfg["title"],
                "owner": owner,
                "owner_team": cfg["team"],
                "action": cfg["action"],
                "material_code": mat_code,
                "material_desc": mat_desc,
                "purchase_group": purchase_group,
                "plan_week": plan_week,
                "earliest_plan_week": plan_week,
                "week_values": set(),
                "purchase_group_values": set(),
                "vehicle_count": 0,
                "vehicle_ids": set(),
                "record_count": 0,
                "shortage_qty": 0.0,
                "received_qty": 0.0,
                "po_qty": 0.0,
                "tags": set(),
                "earliest_date_text": "",
                "earliest_date": None,
                "sample_suggestion": str(row.get("建议排查方向") or cfg["action"]),
                "sample_fact": str(row.get("已确认数据事实") or ""),
                "severity": cfg["severity"],
                "source_keys": [],
            }
            groups[group_key] = group

        group["vehicle_count"] += 1
        group["vehicle_ids"].add(str(row.get("销售订单号") or "-"))
        group["record_count"] += 1
        group["shortage_qty"] += _to_float(row.get("缺件数量"))
        group["received_qty"] += _to_float(row.get("有效收货总数量"))
        group["po_qty"] += _to_float(row.get("有效采购总数量"))
        group["tags"].update(tags)
        group["week_values"].add(plan_week)
        group["purchase_group_values"].add(purchase_group)
        group["source_keys"].append(
            {
                "sales_order": str(row.get("销售订单号") or ""),
                "material_code": str(row.get("物料编码") or ""),
                "shortage_row": str(row.get("缺件表原行号") or ""),
            }
        )
        plan_date = _parse_date(row.get("计划交期"))
        if plan_date and (group["earliest_date"] is None or plan_date < group["earliest_date"]):
            group["earliest_date"] = plan_date
            group["earliest_date_text"] = str(row.get("计划交期") or "")
            group["earliest_plan_week"] = plan_week

    today = reference_date or datetime.date.today()
    issues: List[Dict[str, Any]] = []
    for group in groups.values():
        days_left = 999
        if group["earliest_date"]:
            days_left = (group["earliest_date"] - today).days
        urgency = 30 if days_left <= 0 else (18 if days_left <= 7 else (10 if days_left <= 21 else 4))
        spread = min(25, group["vehicle_count"] * 2.5)
        score = int(round(group["severity"] * 5 + urgency + spread + min(group["record_count"], 20)))
        level = "P1" if score >= 100 else ("P2" if score >= 70 else "P3")
        vehicle_ids = sorted(group["vehicle_ids"])
        week_values = sorted(group["week_values"])
        purchase_group_values = sorted(group["purchase_group_values"])
        purchase_group_display = (
            purchase_group_values[0]
            if len(purchase_group_values) == 1
            else ("跨 " + str(len(purchase_group_values)) + " 个采购组" if purchase_group_values else "-")
        )
        plan_week_display = (
            group["earliest_plan_week"]
            if len(week_values) <= 1
            else "跨 " + str(len(week_values)) + " 个周度"
        )
        issues.append(
            {
                "issue_key": group["issue_key"],
                "type_code": group["type_code"],
                "primary_type": group["primary_type"],
                "type_title": group["type_title"],
                "owner": group["owner"],
                "owner_team": group["owner_team"],
                "action": group["action"],
                "material_code": group["material_code"],
                "material_desc": group["material_desc"],
                "purchase_group": purchase_group_display,
                "plan_week": plan_week_display,
                "week_values": week_values,
                "purchase_group_values": purchase_group_values,
                "vehicle_count": group["vehicle_count"],
                "record_count": group["record_count"],
                "shortage_qty": round(group["shortage_qty"], 2),
                "received_qty": round(group["received_qty"], 2),
                "po_qty": round(group["po_qty"], 2),
                "tags": sorted(group["tags"]),
                "earliest_due": group["earliest_date_text"] or "-",
                "days_left": days_left if days_left != 999 else None,
                "risk_score": score,
                "risk_level": level,
                "vehicle_ids": vehicle_ids,
                "sample_suggestion": group["sample_suggestion"],
                "sample_fact": group["sample_fact"],
                "source_keys": group["source_keys"],
            }
        )

    issues.sort(key=lambda item: (-item["risk_score"], item["earliest_due"], item["issue_key"]))
    for idx, issue in enumerate(issues, start=1):
        issue["rank"] = idx
        issue["issue_key"] = "ISS-%06d" % idx
        type_counter[issue["type_title"]] += issue["record_count"]
        owner_counter[issue["owner"]] += 1
        severity_counter[issue["risk_level"]] += 1

    heatmap: Dict[str, List[Dict[str, Any]]] = {}
    week_issue_map: Dict[tuple, int] = defaultdict(int)
    group_issue_map: Dict[tuple, int] = defaultdict(int)
    for issue in issues:
        week_share = max(1, round(issue["record_count"] / max(1, len(issue["week_values"]))))
        group_share = max(1, round(issue["record_count"] / max(1, len(issue["purchase_group_values"]))))
        for week in issue["week_values"]:
            week_issue_map[(week, issue["type_title"])] += week_share
        for purchase_group in issue["purchase_group_values"]:
            group_issue_map[(purchase_group, issue["type_title"])] += group_share

    heatmap["week_type"] = [
        {"row": week, "col": typ, "value": value}
        for (week, typ), value in sorted(week_issue_map.items())
    ]
    heatmap["group_type"] = [
        {"row": group, "col": typ, "value": value}
        for (group, typ), value in sorted(group_issue_map.items())
    ]

    material_totals: Counter = Counter()
    for row in rows:
        material_totals[str(row.get("物料编码") or "(未知物料)")] += _to_float(row.get("缺件数量"))
    pareto_items = sorted(material_totals.items(), key=lambda item: (-item[1], item[0]))[:20]
    grand_total = sum(material_totals.values()) or 1.0
    cumulative = 0.0
    pareto: List[Dict[str, Any]] = []
    for mat_code, qty in pareto_items:
        cumulative += qty
        pareto.append(
            {
                "name": mat_code,
                "value": round(qty, 2),
                "cumulative_pct": round(cumulative / grand_total * 100, 1),
            }
        )

    queue_summary = [
        {"owner": owner, "issue_count": owner_counter.get(owner, 0) if owner != "全部" else len(issues)}
        for owner in OWNER_ORDER
    ]
    summary = {
        "raw_shortage_records": stats.get("报缺表原始总行数", len(rows)),
        "material_rows": len(rows),
        "detail_rows": len(detail_rows),
        "vehicle_count": stats.get("本次分析车辆数量", len(vehicle_rows)),
        "queue_vehicle_count": len(vehicle_rows),
        "exception_count": stats.get("疑似异常数量", 0),
        "compressed_issue_count": len(issues),
        "compression_rate": round((1 - len(issues) / max(1, len(rows))) * 100, 1),
        "p1_count": severity_counter.get("P1", 0),
        "p2_count": severity_counter.get("P2", 0),
        "p3_count": severity_counter.get("P3", 0),
        "owner_summary": queue_summary,
        "type_summary": [
            {"name": name, "value": type_counter.get(name, 0)} for name in ISSUE_TYPE_ORDER
        ],
        "top_materials": pareto[:10],
    }

    return {
        "summary": summary,
        "issues": issues,
        "heatmap": heatmap,
        "pareto": pareto,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def get_issue_detail(insights: Dict[str, Any], result: Dict[str, Any], issue_key: str, page: int = 1, page_size: int = 20) -> Dict[str, Any]:
    issue = next((item for item in insights.get("issues", []) if item["issue_key"] == issue_key), None)
    if not issue:
        return {"ok": False, "error": "未找到该问题编号", "rows": [], "total": 0}
    keys = {(item["sales_order"], item["material_code"], item["shortage_row"]) for item in issue["source_keys"]}
    material_rows = []
    for row in result.get("material_summary_rows", []):
        key = (
            str(row.get("销售订单号") or ""),
            str(row.get("物料编码") or ""),
            str(row.get("缺件表原行号") or ""),
        )
        if key in keys:
            material_rows.append(row)
    detail_rows = []
    for row in result.get("detail_rows", []):
        key = (
            str(row.get("销售订单号") or ""),
            str(row.get("物料编码") or ""),
            str(row.get("缺件表原行号") or ""),
        )
        if key in keys:
            detail_rows.append(row)
    page = max(1, page)
    page_size = max(1, min(200, page_size))
    total = len(detail_rows)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, total_pages)
    start = (page - 1) * page_size
    return {
        "ok": True,
        "issue": {key: value for key, value in issue.items() if key != "source_keys"},
        "rows": detail_rows[start : start + page_size],
        "material_rows": material_rows,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def filter_issue_list(
    issues: List[Dict[str, Any]],
    owner: str = "全部",
    risk_level: str = "ALL",
    issue_type: str = "ALL",
    search: str = "",
    week: str = "ALL",
    purchase_group: str = "ALL",
) -> List[Dict[str, Any]]:
    query = search.strip().lower()
    result: List[Dict[str, Any]] = []
    for issue in issues:
        if owner != "全部" and issue["owner"] != owner:
            continue
        if risk_level != "ALL" and issue["risk_level"] != risk_level:
            continue
        if issue_type != "ALL" and issue["type_title"] != issue_type:
            continue
        if week != "ALL" and week not in issue.get("week_values", [issue.get("plan_week", "")]):
            continue
        if purchase_group != "ALL" and purchase_group not in issue.get("purchase_group_values", [issue.get("purchase_group", "")]):
            continue
        if query:
            haystack = " ".join(
                [
                    issue["issue_key"],
                    issue["type_title"],
                    issue["material_code"],
                    issue["material_desc"],
                    issue["purchase_group"],
                    issue["plan_week"],
                    " ".join(issue["vehicle_ids"][:20]),
                    issue["action"],
                ]
            ).lower()
            if query not in haystack:
                continue
        result.append(issue)
    return result


def query_issue_list(
    insights: Dict[str, Any],
    owner: str = "全部",
    risk_level: str = "ALL",
    issue_type: str = "ALL",
    search: str = "",
    week: str = "ALL",
    purchase_group: str = "ALL",
    page: int = 1,
    page_size: int = 50,
    sort_by: str = "risk",
) -> Dict[str, Any]:
    filtered = filter_issue_list(issues=insights.get("issues", []), owner=owner, risk_level=risk_level, issue_type=issue_type, search=search, week=week, purchase_group=purchase_group)
    if sort_by == "vehicles":
        filtered.sort(key=lambda item: (-item["vehicle_count"], -item["risk_score"], item["issue_key"]))
    elif sort_by == "due":
        filtered.sort(key=lambda item: (item["days_left"] if item["days_left"] is not None else 9999, -item["risk_score"], item["issue_key"]))
    else:
        filtered.sort(key=lambda item: (-item["risk_score"], item["issue_key"]))
    page = max(1, page)
    page_size = max(1, min(200, page_size))
    total = len(filtered)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, total_pages)
    start = (page - 1) * page_size
    return {
        "ok": True,
        "rows": filtered[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "facets": {
            "owners": OWNER_ORDER,
            "risk_levels": ["ALL", "P1", "P2", "P3"],
            "issue_types": ["ALL"] + ISSUE_TYPE_ORDER,
            "weeks": ["ALL"] + sorted({week for item in insights.get("issues", []) for week in item.get("week_values", [])}),
            "purchase_groups": ["ALL"] + sorted({group for item in insights.get("issues", []) for group in item.get("purchase_group_values", [])}),
        },
    }
