import io
import os
import openpyxl
from app import create_app
from core.analyzer import analyze_three_tables
from core.exporter import export_analysis_to_excel_bytes
from generate_mock_data import generate_all_mock_files


def test_mock_data_generation_and_scale():
    """验证第二阶段模拟数据规模：100台车、300~500条缺件、500~1000条采购记录，且全部含【测试数据】标识"""
    info = generate_all_mock_files()
    assert info["plan_count"] == 100
    assert 300 <= info["shortage_count"] <= 500
    assert 500 <= info["po_count"] <= 1000

    res = analyze_three_tables(info["plan_path"], info["po_path"], info["shortage_path"])
    stats = res["stats"]

    assert stats["本次分析车辆数量"] == 100
    assert stats["报缺物料记录数量"] > 300
    assert stats["疑似异常数量"] > 0
    assert stats["已收货仍报缺数量"] > 0
    assert stats["设计变更数量"] > 0
    assert stats["利用积压数量"] > 0
    assert stats["代用数量"] > 0
    assert stats["未匹配记录数量"] > 0
    assert stats["部分收货数量"] > 0
    assert stats["多条采购记录数量"] > 0
    assert stats["状态与备注冲突数量"] > 0
    assert stats["缺件大于采购数量"] > 0
    assert stats["正常在途缺件数量"] > 0

    # 验证所有模拟数据均标注了测试数据字样
    for v in res["vehicle_summary_rows"]:
        if v["合同详情"] and v["合同详情"] != "格式错误/未匹配":
            assert "测试数据" in v["合同详情"]


def test_export_excel_structure_and_file_save():
    """验证导出异常清单生成多工作表 Excel，并写入 output 目录供直接核验"""
    info = generate_all_mock_files()
    res = analyze_three_tables(info["plan_path"], info["po_path"], info["shortage_path"])
    excel_bytes = export_analysis_to_excel_bytes(res)
    assert len(excel_bytes) > 10000

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(base_dir, "output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "生产物料异常排查清单_模拟测试验证版.xlsx")
    with open(out_path, "wb") as f:
        f.write(excel_bytes)

    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
    expected_sheets = [
        "1_异常排查结果明细表",
        "2_按缺件物料一对多汇总表",
        "3_按车辆排查汇总表",
        "4_未匹配与数据质量异常表",
        "5_本次分析统计概览",
    ]
    for s_name in expected_sheets:
        assert s_name in wb.sheetnames

    ws1 = wb["1_异常排查结果明细表"]
    assert ws1.max_row == len(res["detail_rows"]) + 1
    # 验证销售订单号与物料编码列均为文本格式 '@'
    assert ws1.cell(row=2, column=2).number_format == "@"
    assert ws1.cell(row=2, column=3).number_format == "@"
    wb.close()


def test_flask_web_endpoints():
    """验证本地 Web 工具各接口正常运行"""
    app = create_app()
    client = app.test_client()

    # 首页中文标题检查
    resp_idx = client.get("/")
    assert resp_idx.status_code == 200
    html_text = resp_idx.data.decode("utf-8")
    assert "生产物料异常指挥台" in html_text
    assert "生产作业计划表" in html_text
    assert "采购明细表" in html_text
    assert "缺件明细表" in html_text

    # 模拟数据分析接口
    resp_ana = client.post("/api/analyze", data={"use_mock": "true"})
    assert resp_ana.status_code == 200
    payload = resp_ana.get_json()
    assert payload["ok"] is True
    assert payload["data"]["stats"]["本次分析车辆数量"] == 100
    assert payload["data"]["summary"]["compressed_issue_count"] > 0
    assert payload["data"]["summary"]["compressed_issue_count"] < payload["data"]["summary"]["material_rows"]

    resp_overview = client.get("/api/overview")
    assert resp_overview.status_code == 200
    assert resp_overview.get_json()["ok"] is True

    resp_issues = client.get("/api/issues?page=1&page_size=10")
    assert resp_issues.status_code == 200
    issue_payload = resp_issues.get_json()
    assert issue_payload["ok"] is True
    assert issue_payload["total"] == payload["data"]["summary"]["compressed_issue_count"]
    assert len(issue_payload["rows"]) <= 10

    if issue_payload["rows"]:
        issue_key = issue_payload["rows"][0]["issue_key"]
        resp_detail = client.get("/api/issue-detail?issue_key=" + issue_key + "&page=1&page_size=5")
        assert resp_detail.status_code == 200
        assert resp_detail.get_json()["ok"] is True

    resp_export_issues = client.get("/api/export-issues")
    assert resp_export_issues.status_code == 200
    assert len(resp_export_issues.data) > 3000
    export_wb = openpyxl.load_workbook(io.BytesIO(resp_export_issues.data), read_only=True, data_only=True)
    assert export_wb.sheetnames == ["优先处理问题清单", "问题订单明细"]
    issue_ws = export_wb["优先处理问题清单"]
    detail_ws = export_wb["问题订单明细"]
    issue_headers = [cell.value for cell in next(issue_ws.iter_rows(min_row=1, max_row=1))]
    detail_headers = [cell.value for cell in next(detail_ws.iter_rows(min_row=1, max_row=1))]
    assert "销售订单号" in issue_headers
    assert "销售订单号" in detail_headers
    sales_order_col = issue_headers.index("销售订单号") + 1
    issue_sales_orders = [row[sales_order_col - 1].value for row in issue_ws.iter_rows(min_row=2) if row[sales_order_col - 1].value]
    assert issue_sales_orders
    assert any("-" in str(value) for value in issue_sales_orders)
    detail_sales_orders = [row[0] for row in detail_ws.iter_rows(min_row=2, min_col=5, max_col=5, values_only=True)]
    assert any(str(value).startswith("010000") for value in detail_sales_orders)

    # 真实文件上传分析接口
    info = generate_all_mock_files()
    with (
        open(info["plan_path"], "rb") as f1,
        open(info["po_path"], "rb") as f2,
        open(info["shortage_path"], "rb") as f3,
    ):
        resp_upload = client.post(
            "/api/analyze",
            data={
                "plan_file": (io.BytesIO(f1.read()), "plan.xlsx"),
                "po_file": (io.BytesIO(f2.read()), "po.xlsx"),
                "shortage_file": (io.BytesIO(f3.read()), "shortage.xlsx"),
            },
            content_type="multipart/form-data",
        )
    assert resp_upload.status_code == 200
    assert resp_upload.get_json()["ok"] is True

    # 导出接口（需先执行分析）
    client.post("/api/analyze", data={"use_mock": "true"})
    resp_exp = client.get("/api/export?only_exceptions=true")
    assert resp_exp.status_code == 200
    assert len(resp_exp.data) > 5000

    # 下载模拟数据接口
    resp_mock = client.get("/api/download-mock?table=all")
    assert resp_mock.status_code == 200
    assert resp_mock.mimetype == "application/zip"

    # 清空数据接口
    resp_clr = client.post("/api/clear")
    assert resp_clr.status_code == 200
    assert resp_clr.get_json()["ok"] is True
