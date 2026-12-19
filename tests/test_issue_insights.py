from core.insights import build_issue_insights, get_issue_detail, query_issue_list


def _sample_result():
    material_rows = []
    detail_rows = []
    for idx in range(1, 41):
        sales_order = "100%03d-10" % idx
        row = {
            "销售订单号": sales_order,
            "合同详情": "【测试数据】项目",
            "计划交期": "2026-11-%02d" % ((idx % 20) + 1),
            "计划周度": "2026年第45周" if idx % 2 else "2026年第46周",
            "物料编码": "00101001",
            "物料描述": "【测试数据】大车锻造车轮组",
            "缺件数量": 4,
            "缺件表原行号": idx,
            "有效采购总数量": 4,
            "有效收货总数量": 4,
            "建议排查方向": "核查库位与领料记录",
            "已确认数据事实": "已收货但生产仍报缺",
            "异常类型列表": ["采购已收货，但生产仍报缺"],
            "是否疑似异常": True,
        }
        material_rows.append(row)
        detail_rows.append(dict(row, 采购订单号="45000%04d" % idx, 采购组描述="采购一组(传动与减速机)", 采购订单状态="已收货", 采购申请文本="正常申购", 采购订单备注="已收货", 采购数量=4, 收货数量=4, 单行采购分类="有效-已收货"))
    return {
        "stats": {"报缺表原始总行数": 50, "疑似异常数量": 40},
        "detail_rows": detail_rows,
        "material_summary_rows": material_rows,
        "vehicle_summary_rows": [{"销售订单号": "100%03d-10" % idx} for idx in range(1, 41)],
        "unmatched_and_quality_rows": [],
    }


def test_build_issue_insights_compresses_records_and_assigns_owner():
    result = _sample_result()
    insights = build_issue_insights(result)
    summary = insights["summary"]
    assert summary["compressed_issue_count"] == 1
    assert summary["compression_rate"] == 97.5
    assert summary["p1_count"] + summary["p2_count"] + summary["p3_count"] == 1
    issue = insights["issues"][0]
    assert issue["owner"] == "仓库"
    assert issue["vehicle_count"] == 40
    assert issue["risk_level"] == "P1"
    assert issue["purchase_group"] == "采购一组(传动与减速机)"
    assert insights["heatmap"]["week_type"]
    assert insights["pareto"]


def test_query_and_detail_are_paged_and_drill_down_to_original_rows():
    result = _sample_result()
    insights = build_issue_insights(result)
    query = query_issue_list(insights, owner="仓库", page=1, page_size=10)
    assert query["ok"] is True
    assert query["total"] == 1
    issue_key = query["rows"][0]["issue_key"]
    detail = get_issue_detail(insights, result, issue_key, page=1, page_size=5)
    assert detail["ok"] is True
    assert detail["total"] == 40
    assert len(detail["rows"]) == 5
    assert detail["issue"]["issue_key"] == issue_key
