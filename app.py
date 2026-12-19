import argparse
import io
import os
import socket
import sys
import threading
import time
import webbrowser
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional
from flask import Flask, jsonify, render_template, request, send_file

from core.analyzer import analyze_three_tables
from core.config_loader import get_base_dir, get_writable_dir, load_config, save_config
from core.exporter import export_analysis_to_excel_bytes
from core.insights import build_issue_insights, get_issue_detail, query_issue_list
from generate_mock_data import generate_all_mock_files, generate_enterprise_mock_files


def create_app() -> Flask:
    base_dir = get_base_dir()
    template_dir = os.path.join(base_dir, "templates")
    static_dir = os.path.join(base_dir, "static")

    app = Flask(
        __name__,
        template_folder=template_dir,
        static_folder=static_dir,
    )
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 支持最大 64MB Excel 上传
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

    # 轻量级本地内存缓存（单机办公使用，低内存占用）
    state: Dict[str, Optional[Dict[str, Any]]] = {
        "last_result": None,
        "last_insights": None,
        "last_scale": "demo",
        "last_elapsed_ms": 0,
    }

    def _ensure_mock_files() -> Dict[str, Any]:
        mock_dir = os.path.join(get_writable_dir(), "mock_data")
        p1 = os.path.join(mock_dir, "1_生产作业计划表_模拟测试数据.xlsx")
        p2 = os.path.join(mock_dir, "2_采购明细表_模拟测试数据.xlsx")
        p3 = os.path.join(mock_dir, "3_缺件明细表_模拟测试数据.xlsx")
        if not (os.path.exists(p1) and os.path.exists(p2) and os.path.exists(p3)):
            return generate_all_mock_files(mock_dir)
        return {
            "plan_path": p1,
            "po_path": p2,
            "shortage_path": p3,
        }

    def _ensure_enterprise_mock_files() -> Dict[str, Any]:
        scale_dir = os.path.join(get_writable_dir(), "scale_data")
        e1 = os.path.join(scale_dir, "1_生产作业计划表_企业级压力测试.xlsx")
        e2 = os.path.join(scale_dir, "2_采购明细表_企业级压力测试.xlsx")
        e3 = os.path.join(scale_dir, "3_缺件明细表_企业级压力测试.xlsx")
        if not (os.path.exists(e1) and os.path.exists(e2) and os.path.exists(e3)):
            return generate_enterprise_mock_files(scale_dir)
        return {
            "plan_path": e1,
            "po_path": e2,
            "shortage_path": e3,
        }

    def _slim_issue(issue: Dict[str, Any]) -> Dict[str, Any]:
        return {
            key: value
            for key, value in issue.items()
            if key not in ("source_keys", "vehicle_ids", "sample_fact", "week_values", "purchase_group_values")
        }

    def _strip_heavy_rows(result: Dict[str, Any]) -> Dict[str, Any]:
        """接口只返回摘要与问题清单，不向浏览器传输数万行原始结果。"""
        stats = dict(result.get("stats", {}))
        insights = state.get("last_insights") or {}
        summary = dict(insights.get("summary", {}))
        summary["analysis_elapsed_ms"] = state.get("last_elapsed_ms", 0)
        summary["data_scale"] = state.get("last_scale", "demo")
        return {
            "stats": stats,
            "source_filenames": result.get("source_filenames", {}),
            "summary": summary,
            "heatmap": insights.get("heatmap", {}),
            "pareto": insights.get("pareto", []),
            "top_issues": [_slim_issue(issue) for issue in insights.get("issues", [])[:12]],
            "generated_at": insights.get("generated_at", ""),
        }

    def _analyze_and_store(plan_source: Any, po_source: Any, shortage_source: Any, filenames: Dict[str, str], scale: str) -> Dict[str, Any]:
        started = time.perf_counter()
        result = analyze_three_tables(plan_source, po_source, shortage_source)
        result["source_filenames"] = filenames
        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
        insights = build_issue_insights(result)
        state["last_result"] = result
        state["last_insights"] = insights
        state["last_scale"] = scale
        state["last_elapsed_ms"] = elapsed_ms
        return {"ok": True, "data": _strip_heavy_rows(result)}

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/config", methods=["GET", "POST"])
    def handle_config():
        if request.method == "GET":
            return jsonify({"ok": True, "config": load_config()})
        data = request.get_json(silent=True) or {}
        updated = save_config(data)
        return jsonify({"ok": True, "config": updated, "message": "规则配置已保存并生效"})

    @app.route("/api/analyze", methods=["POST"])
    def api_analyze():
        try:
            use_mock = request.form.get("use_mock", "false").lower() == "true"
            scale = request.form.get("scale", "demo").strip().lower() or "demo"
            if use_mock:
                if scale == "enterprise":
                    mock_info = _ensure_enterprise_mock_files()
                    filenames = {
                        "plan": "1_生产作业计划表_企业级压力测试.xlsx",
                        "po": "2_采购明细表_企业级压力测试.xlsx",
                        "shortage": "3_缺件明细表_企业级压力测试.xlsx",
                    }
                else:
                    mock_info = _ensure_mock_files()
                    filenames = {
                        "plan": "1_生产作业计划表_模拟测试数据.xlsx",
                        "po": "2_采购明细表_模拟测试数据.xlsx",
                        "shortage": "3_缺件明细表_模拟测试数据.xlsx",
                    }
                return jsonify(
                    _analyze_and_store(
                        mock_info["plan_path"],
                        mock_info["po_path"],
                        mock_info["shortage_path"],
                        filenames,
                        scale,
                    )
                )
            else:
                plan_file = request.files.get("plan_file")
                po_file = request.files.get("po_file")
                shortage_file = request.files.get("shortage_file")

                missing_files = []
                if not plan_file or not plan_file.filename:
                    missing_files.append("① 生产作业计划表")
                if not po_file or not po_file.filename:
                    missing_files.append("② 采购明细表")
                if not shortage_file or not shortage_file.filename:
                    missing_files.append("③ 缺件明细表")

                if missing_files:
                    return (
                        jsonify(
                            {
                                "ok": False,
                                "error": f"请先上传完整的三张 Excel 表格（当前未选择：{'、'.join(missing_files)}），或点击【一键加载模拟数据演示】。",
                            }
                        ),
                        400,
                    )

                return jsonify(_analyze_and_store(
                    io.BytesIO(plan_file.read()),
                    io.BytesIO(po_file.read()),
                    io.BytesIO(shortage_file.read()),
                    {
                    "plan": plan_file.filename,
                    "po": po_file.filename,
                    "shortage": shortage_file.filename,
                    },
                    "upload",
                ))
        except Exception as exc:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": f"解析或分析 Excel 文件时发生错误：{str(exc)}。请确认上传的是有效的 .xlsx 文件。",
                    }
                ),
                500,
            )

    @app.route("/api/clear", methods=["POST"])
    def api_clear():
        state["last_result"] = None
        state["last_insights"] = None
        return jsonify({"ok": True, "message": "数据已清空"})

    @app.route("/api/overview", methods=["GET"])
    def api_overview():
        result = state.get("last_result")
        if not result:
            return jsonify({"ok": False, "error": "尚未执行分析"})
        return jsonify({"ok": True, "data": _strip_heavy_rows(result)})

    @app.route("/api/issues", methods=["GET"])
    def api_issues():
        insights = state.get("last_insights")
        if not insights:
            return jsonify({"ok": False, "error": "尚未执行分析", "rows": [], "total": 0})
        try:
            page = max(1, int(request.args.get("page", "1") or 1))
            page_size = max(1, min(200, int(request.args.get("page_size", "50") or 50)))
            if int(request.args.get("page", "1") or 1) < 1 or int(request.args.get("page_size", "50") or 50) < 1:
                raise ValueError
        except ValueError:
            return jsonify({"ok": False, "error": "分页参数必须是正整数", "rows": [], "total": 0}), 400
        payload = query_issue_list(
            insights,
            owner=request.args.get("owner", "全部"),
            risk_level=request.args.get("risk_level", "ALL"),
            issue_type=request.args.get("issue_type", "ALL"),
            search=request.args.get("search", ""),
            week=request.args.get("week", "ALL"),
            purchase_group=request.args.get("purchase_group", "ALL"),
            page=page,
            page_size=page_size,
            sort_by=request.args.get("sort_by", "risk"),
        )
        payload["rows"] = [_slim_issue(issue) for issue in payload.get("rows", [])]
        return jsonify(payload)

    @app.route("/api/issue-detail", methods=["GET"])
    def api_issue_detail():
        result = state.get("last_result")
        insights = state.get("last_insights")
        if not result or not insights:
            return jsonify({"ok": False, "error": "尚未执行分析", "rows": [], "total": 0})
        try:
            page = max(1, int(request.args.get("page", "1") or 1))
            page_size = max(1, min(200, int(request.args.get("page_size", "20") or 20)))
            if int(request.args.get("page", "1") or 1) < 1 or int(request.args.get("page_size", "20") or 20) < 1:
                raise ValueError
        except ValueError:
            return jsonify({"ok": False, "error": "分页参数必须是正整数", "rows": [], "total": 0}), 400
        payload = get_issue_detail(
            insights,
            result,
            request.args.get("issue_key", ""),
            page=page,
            page_size=page_size,
        )
        payload["issue"] = _slim_issue(payload.get("issue", {}))
        return jsonify(payload)

    @app.route("/api/export-issues", methods=["GET"])
    def api_export_issues():
        insights = state.get("last_insights")
        result = state.get("last_result")
        if not insights or not result:
            return jsonify({"ok": False, "error": "尚未执行分析"}), 400
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook(write_only=True)
        ws = wb.create_sheet("优先处理问题清单")
        headers = [
            "排名", "问题编号", "风险等级", "风险分", "问题类型", "责任队列", "销售订单号", "物料编码", "物料描述",
            "影响台车数", "异常记录数", "最早交期", "计划周度", "采购组", "处置动作",
        ]
        detail_headers = [
            "问题编号", "问题类型", "风险等级", "风险分", "销售订单号", "物料编码", "物料描述",
            "计划交期", "计划周度", "采购组", "缺件数量", "有效采购总数量", "有效收货总数量",
            "异常类型", "已确认数据事实", "人工核查建议", "缺件表原行号",
        ]

        def text_cell(sheet, value):
            cell = WriteOnlyCell(sheet, value=str(value) if value is not None else "")
            cell.number_format = "@"
            return cell

        def append_header(sheet, column_names, widths):
            cells: List[Any] = []
            for header in column_names:
                cell = WriteOnlyCell(sheet, value=header)
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1E3A8A")
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cells.append(cell)
            sheet.append(cells)
            sheet.freeze_panes = "A2"
            for index, width in enumerate(widths, start=1):
                sheet.column_dimensions[get_column_letter(index)].width = width

        append_header(ws, headers, [8, 14, 12, 10, 22, 12, 32, 16, 42, 14, 14, 14, 18, 20, 38])
        issue_row_count = 1
        issues = insights.get("issues", [])
        for issue in issues:
            sales_orders = [str(item) for item in issue.get("vehicle_ids", []) if str(item)]
            sales_order_text = "、".join(sales_orders)
            if len(sales_orders) > 20:
                sales_order_text = "、".join(sales_orders[:20]) + f"（共 {len(sales_orders)} 个，详见问题订单明细）"
            ws.append([
                issue["rank"], issue["issue_key"], issue["risk_level"], issue["risk_score"],
                issue["type_title"], issue["owner"], text_cell(ws, sales_order_text),
                text_cell(ws, issue["material_code"]), issue["material_desc"],
                issue["vehicle_count"], issue["record_count"], issue["earliest_due"], issue["plan_week"],
                issue["purchase_group"], issue["action"],
            ])
            issue_row_count += 1
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{issue_row_count}"

        detail_ws = wb.create_sheet("问题订单明细")
        append_header(detail_ws, detail_headers, [14, 22, 12, 10, 24, 16, 42, 14, 18, 24, 12, 16, 16, 32, 42, 48, 14])
        fact_index: Dict[Any, List[Any]] = {}
        fact_rows = result.get("material_summary_rows", [])
        for row in fact_rows:
            key = (
                str(row.get("销售订单号") or ""),
                str(row.get("物料编码") or ""),
                str(row.get("缺件表原行号") or ""),
            )
            fact_index.setdefault(key, []).append(row)

        detail_row_count = 1
        for issue in issues:
            source_keys = sorted({
                (
                    str(item.get("sales_order") or ""),
                    str(item.get("material_code") or ""),
                    str(item.get("shortage_row") or ""),
                )
                for item in issue.get("source_keys", [])
            })
            for source_key in source_keys:
                for row in fact_index.get(source_key, []):
                    detail_ws.append([
                        issue["issue_key"], issue["type_title"], issue["risk_level"], issue["risk_score"],
                        text_cell(detail_ws, row.get("销售订单号") or ""),
                        text_cell(detail_ws, row.get("物料编码") or ""),
                        str(row.get("物料描述") or ""), str(row.get("计划交期") or ""),
                        str(row.get("计划周度") or ""), str(row.get("采购组描述") or ""),
                        row.get("缺件数量", ""), row.get("有效采购总数量", ""), row.get("有效收货总数量", ""),
                        " | ".join(row.get("异常类型列表", []) or []), str(row.get("已确认数据事实") or ""),
                        str(row.get("建议排查方向") or ""), str(row.get("缺件表原行号") or ""),
                    ])
                    detail_row_count += 1
        detail_ws.auto_filter.ref = f"A1:{get_column_letter(len(detail_headers))}{max(1, detail_row_count)}"

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(
            buf,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=f"生产物料优先处理问题清单_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
        )

    @app.route("/api/download-mock", methods=["GET"])
    def api_download_mock():
        table_type = request.args.get("table", "all")
        mock_info = _ensure_mock_files()

        if table_type == "1":
            return send_file(
                mock_info["plan_path"],
                as_attachment=True,
                download_name="1_生产作业计划表_模拟测试数据.xlsx",
            )
        if table_type == "2":
            return send_file(
                mock_info["po_path"],
                as_attachment=True,
                download_name="2_采购明细表_模拟测试数据.xlsx",
            )
        if table_type == "3":
            return send_file(
                mock_info["shortage_path"],
                as_attachment=True,
                download_name="3_缺件明细表_模拟测试数据.xlsx",
            )

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(mock_info["plan_path"], arcname="1_生产作业计划表_模拟测试数据.xlsx")
            zf.write(mock_info["po_path"], arcname="2_采购明细表_模拟测试数据.xlsx")
            zf.write(mock_info["shortage_path"], arcname="3_缺件明细表_模拟测试数据.xlsx")
        zip_buf.seek(0)
        return send_file(
            zip_buf,
            mimetype="application/zip",
            as_attachment=True,
            download_name="生产物料异常排查_三张模拟Excel测试数据.zip",
        )

    @app.route("/api/export", methods=["GET", "POST"])
    def api_export():
        res = state.get("last_result")
        if not res:
            return jsonify({"ok": False, "error": "尚未执行分析或数据已清空，请先点击【立即分析】"}), 400

        # 支持按当前筛选条件过滤明细表
        so_filter = (request.args.get("sales_order", "") or "").strip().lower()
        mat_filter = (request.args.get("material_code", "") or "").strip().lower()
        exc_filter = (request.args.get("exception_type", "") or "").strip()
        kw_filter = (request.args.get("keyword", "") or "").strip().lower()
        only_exc = (request.args.get("only_exceptions", "false") or "").lower() == "true"

        detail_rows: List[Dict[str, Any]] = res.get("detail_rows", [])
        filtered: List[Dict[str, Any]] = []
        for row in detail_rows:
            if only_exc and not row.get("是否疑似异常", False):
                continue
            if so_filter and so_filter not in str(row.get("销售订单号", "")).lower():
                continue
            if mat_filter and mat_filter not in str(row.get("物料编码", "")).lower():
                continue
            if exc_filter and exc_filter != "ALL":
                tags = row.get("异常类型列表", [])
                if exc_filter not in tags and exc_filter not in str(row.get("异常类型", "")):
                    continue
            if kw_filter:
                haystack = (
                    f"{row.get('物料描述', '')} {row.get('采购订单号', '')} "
                    f"{row.get('采购订单备注', '')} {row.get('采购申请文本', '')} "
                    f"{row.get('合同详情', '')}"
                ).lower()
                if kw_filter not in haystack:
                    continue
            filtered.append(row)

        excel_bytes = export_analysis_to_excel_bytes(res, filtered_detail_rows=filtered)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"生产物料异常排查清单_{timestamp}.xlsx"

        # 同时在本地 output 目录留存一份最新导出文件，方便用户直接查看
        try:
            out_dir = os.path.join(get_writable_dir(), "output")
            os.makedirs(out_dir, exist_ok=True)
            latest_path = os.path.join(out_dir, "生产物料异常排查清单_最新导出.xlsx")
            with open(latest_path, "wb") as f:
                f.write(excel_bytes)
        except Exception:
            pass

        return send_file(
            io.BytesIO(excel_bytes),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=filename,
        )

    return app


def find_free_port(start_port: int = 5000, max_tries: int = 50) -> int:
    """查找本地可用端口，避免端口冲突导致启动失败"""
    for port in range(start_port, start_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start_port


def main():
    parser = argparse.ArgumentParser(description="生产物料异常智能排查系统")
    parser.add_argument("--port", type=int, default=0, help="指定服务端口")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    args = parser.parse_args()

    port = args.port if args.port > 0 else find_free_port(5050)
    url = f"http://127.0.0.1:{port}"

    app = create_app()

    print("=" * 68)
    print("  《生产物料异常智能排查系统》已启动（本地离线安全模式）")
    print(f"  请在浏览器访问：{url}")
    print("  提示：使用过程中请勿关闭此窗口；关闭此窗口即停止服务。")
    print("=" * 68)

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
