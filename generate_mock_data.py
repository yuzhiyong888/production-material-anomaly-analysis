import os
import random
from typing import Any, Dict, List, Tuple
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


# 典型起重机三大部套物料库（均带前导零物料编码，用于验证前导零保留与同料多车场景）
CRANE_MATERIALS = {
    "大车": [
        ("00101001", "【测试数据】大车锻造车轮组 Φ600"),
        ("00101002", "【测试数据】大车三合一减速机 QY-450"),
        ("00101003", "【测试数据】大车液压推杆制动器 YWZ9-300"),
        ("00101004", "【测试数据】大车聚氨酯缓冲器 JH-200"),
        ("00101005", "【测试数据】大车行走变频电机 YZP-22kW"),
        ("00101006", "【测试数据】大车联轴器及传动轴总成"),
        ("00101007", "【测试数据】大车扫轨板及端梁连接螺栓组"),
    ],
    "小车": [
        ("00202001", "【测试数据】小车起升主卷筒组 Φ800"),
        ("00202002", "【测试数据】小车硬齿面起升减速机 QJS-600"),
        ("00202003", "【测试数据】小车锻造吊钩组 50t-M级"),
        ("00202004", "【测试数据】小车高强度防旋转钢丝绳 6×36WS"),
        ("00202005", "【测试数据】小车运行减速电机三合一"),
        ("00202006", "【测试数据】小车定滑轮组及轴承座"),
        ("00202007", "【测试数据】小车起升高度限位器 DXZ-4"),
    ],
    "电气": [
        ("00303001", "【测试数据】电气主起升变频器 75kW"),
        ("00303002", "【测试数据】电气PLC主控柜（含西门子模块）"),
        ("00303003", "【测试数据】电气安全滑触线集电器总成"),
        ("00303004", "【测试数据】电气工业无线遥控器发射及接收器"),
        ("00303005", "【测试数据】电气超载限制器综合保护仪"),
        ("00303006", "【测试数据】电气扁平随行耐折电缆 YFFB"),
        ("00303007", "【测试数据】电气司机室联动控制台"),
    ],
}

CRANE_MODELS = [
    "QD型50/10t-28.5m通用桥式起重机",
    "MG型32t-35m双主梁门式起重机",
    "YZ型75/20t-22.5m冶金铸造起重机",
    "LH型20t-19.5m电动葫芦桥式起重机",
    "ME型40t-40m双小车门式起重机",
    "QE型16+16t-31.5m电磁挂梁桥机",
]

PURCHASE_GROUPS = [
    "采购一组(传动与减速机)",
    "采购二组(结构与锻件)",
    "采购三组(电气与自动化)",
    "采购四组(外协配套件)",
]


def _write_styled_excel(
    filepath: str,
    sheet_title: str,
    headers: List[str],
    rows: List[List[Any]],
    text_col_indices: List[int],
) -> None:
    """写出带文本格式保护的模拟 Excel 文件"""
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet(title=sheet_title)

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=9, color="111827")
    thin_side = Side(border_style="thin", color="D1D5DB")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    from openpyxl.cell import WriteOnlyCell

    for c_idx in range(1, len(headers) + 1):
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = max(15, len(headers[c_idx - 1]) * 2 + 6)

    header_cells: List[Any] = []
    for header in headers:
        cell = WriteOnlyCell(ws, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
        header_cells.append(cell)
    ws.append(header_cells)

    text_col_set = set(text_col_indices)
    for row_data in rows:
        row_cells: List[Any] = []
        for c_idx, val in enumerate(row_data, start=1):
            cell = WriteOnlyCell(ws, value=("" if val is None else str(val)) if c_idx in text_col_set else val)
            if c_idx in text_col_set:
                cell.number_format = "@"
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(
                horizontal="center" if c_idx <= 3 else "left",
                vertical="center",
            )
            row_cells.append(cell)
        ws.append(row_cells)

    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    wb.save(filepath)
    wb.close()


def generate_enterprise_mock_files(
    output_dir: str = None,
    vehicle_count: int = 5000,
    shortages_per_vehicle: int = 10,
) -> Dict[str, Any]:
    """生成接近真实生产环境的企业级压力测试数据（默认 5000 台车 / 5 万缺件 / 约 7 万采购）。"""
    rng = random.Random(20261110)
    if output_dir is None:
        output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scale_data")
    os.makedirs(output_dir, exist_ok=True)

    all_materials = [
        material
        for part_materials in CRANE_MATERIALS.values()
        for material in part_materials
    ]
    materials_count = len(all_materials)
    vehicle_ids: List[Tuple[str, str, str]] = []
    for idx in range(1, vehicle_count + 1):
        so_main = f"{800000 + idx:07d}"
        so_item = f"{(idx % 4 + 1) * 10:02d}"
        vehicle_ids.append((so_main, so_item, f"{so_main}-{so_item}"))

    plan_rows: List[List[Any]] = []
    po_rows: List[List[Any]] = []
    shortage_rows: List[List[Any]] = []
    shortage_seq = 1
    po_seq = 9500000001
    scenario_cycle = 20

    for idx, (so_main, so_item, full_so) in enumerate(vehicle_ids, start=1):
        model_name = CRANE_MODELS[(idx - 1) % len(CRANE_MODELS)]
        month = 11 + (idx // 2500)
        day = (idx % 28) + 1
        plan_date = f"2026-{month:02d}-{day:02d}"
        plan_week = f"2026年第{44 + (idx // 620)}周"
        contract_detail = f"【企业级压力测试数据】客户{(idx % 300):03d}-{model_name}（非真实生产数据）"
        plan_rows.append([
            str(idx), contract_detail, full_so, plan_date, plan_week,
            "大车标准部套（含压力测试物料）",
            "小车标准部套（含压力测试物料）",
            "电气标准部套（含压力测试物料）",
        ])

        for part_idx in range(shortages_per_vehicle):
            mat_code, mat_desc = all_materials[(idx * 7 + part_idx * 3) % materials_count]
            short_qty = rng.choice([2, 4, 6, 8, 10])
            purchase_group = PURCHASE_GROUPS[(idx + part_idx) % len(PURCHASE_GROUPS)]
            scenario = (idx * 7 + part_idx * 3) % scenario_cycle
            shortage_rows.append([
                str(shortage_seq), full_so, mat_code,
                f"{mat_desc}（企业级压力测试-{idx % 50:02d}批）", short_qty,
            ])
            shortage_seq += 1
            created_date = f"2026-10-{(idx % 25) + 1:02d}"
            base_row = [so_main, so_item, created_date, str(po_seq), "10", purchase_group, mat_code, mat_desc]

            if scenario in (0, 1, 2, 3, 4):
                po_rows.append(base_row + [short_qty, 0, "在途", "【压力测试】正常按计划申购", "【压力测试】供应商正常排产"])
            elif scenario in (5, 6, 7, 8):
                po_rows.append(base_row + [short_qty, short_qty, "已收货", "【压力测试】车间配套申购", "【压力测试】已点收，疑似库位分配未消缺"])
            elif scenario in (9, 10):
                po_rows.append(base_row + [short_qty + 2, max(1, short_qty // 2), "部分收货", "【压力测试】分批交货", "【压力测试】首批到货，余量待催交"])
            elif scenario in (11, 12):
                po_rows.append(base_row + [short_qty, 0, "删除", "【压力测试】因设计变更取消", "【压力测试】图纸变更，原型号停用"])
            elif scenario == 13:
                po_rows.append(base_row + [short_qty, 0, "删除", "【压力测试】利用积压", "【压力测试】利库调拨替代采购"])
            elif scenario == 14:
                po_rows.append(base_row + [short_qty, 0, "删除", "【压力测试】代用", "【压力测试】物料替换，原订单删除"])
            elif scenario in (15, 16):
                po_rows.append(base_row + [short_qty, 0, "删除", "【压力测试】设计变更删除旧单", "【压力测试】旧单作废"])
                po_seq += 1
                po_rows.append([so_main, so_item, created_date, str(po_seq), "20", purchase_group, mat_code, mat_desc, max(1, short_qty // 2), max(1, short_qty // 2), "已收货", "【压力测试】二次补单首批", "【压力测试】首批入库"])
                po_seq += 1
                po_rows.append([so_main, so_item, created_date, str(po_seq), "30", purchase_group, mat_code, mat_desc, max(1, short_qty - short_qty // 2), 0, "在途", "【压力测试】二次补单第二批", "【压力测试】外协加工中"])
            elif scenario == 17:
                continue
            elif scenario == 18:
                po_rows.append(base_row + [short_qty, 0, "正常", "【压力测试】技术通知改图取消采购", "【压力测试】因设计变更取消采购但状态仍正常"])
            else:
                po_rows.append(base_row + [max(1, short_qty - 2), 0, "已下达", "【压力测试】原定额申购", "【压力测试】采购数量小于最新报缺"])
            po_seq += 1

    plan_headers = ["序号", "合同详情", "销售订单号", "计划交期", "计划周度", "大车配套件", "小车配套件", "电气配套件"]
    po_headers = ["销售订单", "销售订单行项目", "采购订单创建日期", "采购订单", "采购订单行项目", "采购组描述", "物料编码", "物料描述", "采购数量", "收货数量", "采购订单状态", "采购申请行项目文本", "采购订单备注"]
    shortage_headers = ["序号", "销售订单号", "物料编码", "物料描述", "缺件数量"]
    plan_path = os.path.join(output_dir, "1_生产作业计划表_企业级压力测试.xlsx")
    po_path = os.path.join(output_dir, "2_采购明细表_企业级压力测试.xlsx")
    shortage_path = os.path.join(output_dir, "3_缺件明细表_企业级压力测试.xlsx")

    _write_styled_excel(plan_path, "生产作业计划表", plan_headers, plan_rows, text_col_indices=[1, 3])
    _write_styled_excel(po_path, "采购明细表", po_headers, po_rows, text_col_indices=[1, 2, 4, 5, 7])
    _write_styled_excel(shortage_path, "缺件明细表", shortage_headers, shortage_rows, text_col_indices=[1, 2, 3])

    return {
        "plan_path": plan_path,
        "po_path": po_path,
        "shortage_path": shortage_path,
        "plan_count": len(plan_rows),
        "po_count": len(po_rows),
        "shortage_count": len(shortage_rows),
    }


def generate_all_mock_files(output_dir: str = None) -> Dict[str, Any]:
    """
    生成三张符合全部业务场景要求的模拟测试 Excel 文件：
    - 100 台车（生产作业计划表）
    - 约 420 条缺件记录（缺件明细表，处在 300~500 条区间）
    - 约 760 条采购记录（采购明细表，处在 500~1000 条区间）
    """
    rng = random.Random(20261110)
    if output_dir is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        output_dir = os.path.join(base_dir, "mock_data")
    os.makedirs(output_dir, exist_ok=True)

    plan_rows: List[List[Any]] = []
    po_rows: List[List[Any]] = []
    shortage_rows: List[List[Any]] = []

    po_seq = 4500010001
    shortage_seq = 1

    # 构建 100 台车（销售订单号）
    # 前 10 台包含前导零订单号（如 0100001-0010），验证前导零保留与行项目前导零容错
    vehicles: List[Tuple[str, str, str]] = []
    for i in range(1, 101):
        if i <= 10:
            so_main = f"0100{i:03d}"
            so_item = f"00{(i % 3 + 1) * 10}"
        else:
            so_main = f"100{i:03d}"
            so_item = f"{(i % 4 + 1) * 10}"
        full_so = f"{so_main}-{so_item}"
        vehicles.append((so_main, so_item, full_so))

    # 为每台车生成《生产作业计划表》及对应的缺件与采购场景
    for idx, (so_main, so_item, full_so) in enumerate(vehicles, start=1):
        model_name = CRANE_MODELS[(idx - 1) % len(CRANE_MODELS)]
        contract_detail = f"【模拟测试数据】测试客户{idx:03d}项目-{model_name}（非真实生产数据）"
        month = 11 if idx <= 60 else 12
        day = (idx % 28) + 1
        plan_date = f"2026-{month:02d}-{day:02d}"
        plan_week = f"2026年第{45 + (idx // 15)}周"

        # 为每台车挑选大车、小车、电气各 1~2 项缺件，使同一订单存在大车、小车、电气配套件不同缺件
        dache_picks = rng.sample(CRANE_MATERIALS["大车"], k=rng.choice([1, 2]))
        xiaoche_picks = rng.sample(CRANE_MATERIALS["小车"], k=rng.choice([1, 2]))
        dianqi_picks = rng.sample(CRANE_MATERIALS["电气"], k=rng.choice([1, 1, 2]))

        # 计划表中的配套件字段使用自然语言描述（不含完整物料编码，模拟不能仅靠物料名称匹配）
        dache_desc_plan = "【测试】缺" + "、".join(
            m[1].replace("【测试数据】大车", "").split(" ")[0] for m in dache_picks
        )
        xiaoche_desc_plan = "【测试】缺" + "、".join(
            m[1].replace("【测试数据】小车", "").split(" ")[0] for m in xiaoche_picks
        )
        dianqi_desc_plan = "【测试】缺" + "、".join(
            m[1].replace("【测试数据】电气", "").split(" ")[0] for m in dianqi_picks
        )

        plan_rows.append(
            [
                str(idx),
                contract_detail,
                full_so,
                plan_date,
                plan_week,
                dache_desc_plan,
                xiaoche_desc_plan,
                dianqi_desc_plan,
            ]
        )

        vehicle_materials = (
            [("大车", m) for m in dache_picks]
            + [("小车", m) for m in xiaoche_picks]
            + [("电气", m) for m in dianqi_picks]
        )

        for part_idx, (part_type, (mat_code, mat_desc)) in enumerate(vehicle_materials):
            short_qty = rng.choice([2, 4, 6, 8, 10])
            pgroup = (
                PURCHASE_GROUPS[0]
                if part_type == "大车"
                else (PURCHASE_GROUPS[1] if part_type == "小车" else PURCHASE_GROUPS[2])
            )
            create_date = f"2026-10-{(idx % 25) + 1:02d}"

            # 为部分记录故意在订单号或物料编码前后加入空格，测试自动去空格能力
            short_so_str = f" {full_so} " if (shortage_seq % 19 == 0) else full_so
            # 对前 3 台车中的第 1 个物料，模拟采购表行项目带前导零 0010 而缺件表写 10 的容错匹配
            if idx in (2, 3) and part_idx == 0 and so_item.startswith("00"):
                short_so_str = f"{so_main}-{so_item.lstrip('0')}"

            # 将缺件加入《缺件明细表》
            shortage_rows.append(
                [
                    str(shortage_seq),
                    short_so_str,
                    mat_code,
                    mat_desc,
                    short_qty,
                ]
            )

            # 专门构造 3 条“重复导出数据”（与上一条完全相同）和 2 条“同车同料不同数量真实重复报缺”
            if shortage_seq in (15, 45, 95):
                shortage_seq += 1
                shortage_rows.append(
                    [
                        str(shortage_seq),
                        short_so_str,
                        mat_code,
                        mat_desc,
                        short_qty,
                    ]
                )
            elif shortage_seq in (25, 65):
                shortage_seq += 1
                shortage_rows.append(
                    [
                        str(shortage_seq),
                        short_so_str,
                        mat_code,
                        f"{mat_desc}（副钩/备用部套追加）",
                        2,
                    ]
                )

            # 根据确定性桶分配 15 类场景，确保所有异常类型比例均衡、100% 覆盖
            scenario_bucket = (idx * 7 + part_idx * 3) % 20

            if scenario_bucket in (0, 1, 2, 3, 4):
                # 场景1：正常采购、正常缺件（在途未收货）
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        0,
                        "在途",
                        "【测试数据】正常按生产计划申购",
                        "【测试数据】供应商正常排产中，预计按期到货",
                    ]
                )
                po_seq += 1

            elif scenario_bucket in (5, 6):
                # 场景2：已完工但仍报缺（类型一）
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        short_qty,
                        "已完工",
                        "【测试数据】车间配套申购",
                        "【测试数据】采购订单已完工交货，待核查库位分配",
                    ]
                )
                po_seq += 1

            elif scenario_bucket in (7, 8):
                # 场景3：已收货但仍报缺（类型一）
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        short_qty,
                        "已收货",
                        "【测试数据】按台份成套采购",
                        "【测试数据】仓库已点收，疑似暂存待检区或被紧急项目借用",
                    ]
                )
                po_seq += 1

            elif scenario_bucket in (9, 10):
                # 场景4：部分收货（类型五，采购数量 > 收货数量 > 0）
                po_qty = short_qty + 2
                rec_qty = max(1, short_qty // 2)
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        po_qty,
                        rec_qty,
                        "部分收货",
                        "【测试数据】分批交货申请",
                        f"【测试数据】首批已到货{rec_qty}件，余量供应商下周补齐",
                    ]
                )
                po_seq += 1

            elif scenario_bucket in (11, 12):
                # 场景5：删除并备注设计变更（类型二）
                kw = rng.choice(["设计变更", "图纸变更", "技术变更ECN-2026"])
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        0,
                        "删除",
                        f"【测试数据】因{kw}申请取消原采购行",
                        f"【测试数据】{kw}，原型号停用，需按新图号重新提报采购",
                    ]
                )
                po_seq += 1

            elif scenario_bucket == 13:
                # 场景6：删除并备注利用积压（类型三）
                kw = rng.choice(["利用积压", "库存利用", "利库调拨"])
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        0,
                        "删除",
                        f"【测试数据】物控核查可执行{kw}",
                        f"【测试数据】删单原因：{kw}（使用三号库积压件改制）",
                    ]
                )
                po_seq += 1

            elif scenario_bucket == 14:
                # 场景7：删除并备注代用（类型四）
                kw = rng.choice(["代用", "替代物料", "物料替换"])
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        0,
                        "删除",
                        f"【测试数据】工艺审批同意{kw}",
                        f"【测试数据】采用高规格型号{kw}，原订单删除",
                    ]
                )
                po_seq += 1

            elif scenario_bucket in (15, 16):
                # 场景9：同一订单、同一物料存在多条采购记录（类型七，含已删除+有效已收货+有效未收货）
                # 第1条：已删除（设计变更或利库）
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        short_qty,
                        0,
                        "删除",
                        "【测试数据】第一次下单因图纸变更删除",
                        "【测试数据】设计变更删除旧单，数量不得计入有效采购",
                    ]
                )
                po_seq += 1
                # 第2条：有效采购且部分/全部收货
                half_qty = max(1, short_qty // 2)
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "20",
                        pgroup,
                        mat_code,
                        mat_desc,
                        half_qty,
                        half_qty,
                        "已收货",
                        "【测试数据】二次补单首批紧急交货",
                        "【测试数据】首批已收货入库",
                    ]
                )
                po_seq += 1
                # 第3条：有效采购未收货
                rem_qty = max(1, short_qty - half_qty)
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "30",
                        pgroup,
                        mat_code,
                        mat_desc,
                        rem_qty,
                        0,
                        "在途",
                        "【测试数据】二次补单第二批在途",
                        "【测试数据】剩余数量外协加工中",
                    ]
                )
                po_seq += 1

            elif scenario_bucket == 17:
                # 场景11：没有对应采购记录（类型六，不生成任何采购明细行）
                pass

            elif scenario_bucket == 18:
                # 场景12：采购状态与备注存在冲突（如状态为“正常”但备注写“设计变更取消采购”；或状态为“删除”但收货数量>0）
                if idx % 2 == 0:
                    po_rows.append(
                        [
                            so_main,
                            so_item,
                            create_date,
                            str(po_seq),
                            "10",
                            pgroup,
                            mat_code,
                            mat_desc,
                            short_qty,
                            0,
                            "正常",
                            "【测试数据】技术通知改图取消采购",
                            "【测试数据】因设计变更取消采购，申请删单但系统状态仍为正常",
                        ]
                    )
                else:
                    po_rows.append(
                        [
                            so_main,
                            so_item,
                            create_date,
                            str(po_seq),
                            "10",
                            pgroup,
                            mat_code,
                            mat_desc,
                            short_qty,
                            2,
                            "删除",
                            "【测试数据】订单已删除但存在收货数冲突测试",
                            "【测试数据】状态为删除但系统残留收货数量2件，状态与实绩冲突",
                        ]
                    )
                po_seq += 1

            elif scenario_bucket == 19:
                # 场景13：缺件数量大于采购数量（有效采购数量小于当前报缺数量）
                smaller_po_qty = max(1, short_qty - 2)
                po_rows.append(
                    [
                        so_main,
                        so_item,
                        create_date,
                        str(po_seq),
                        "10",
                        pgroup,
                        mat_code,
                        mat_desc,
                        smaller_po_qty,
                        0,
                        "已下达",
                        "【测试数据】原定额申购（少于车间最新报缺）",
                        f"【测试数据】仅下单{smaller_po_qty}件，小于车间报缺{short_qty}件",
                    ]
                )
                po_seq += 1

            shortage_seq += 1

    # 补充构造场景14（物料编码为空）和场景15（订单号格式错误）到《缺件明细表》和《采购明细表》
    # 场景14：缺件明细表存在“物料编码为空”的记录（不能仅靠物料名称匹配）
    for empty_i in range(1, 5):
        target_so = vehicles[empty_i * 10][2]
        shortage_rows.append(
            [
                str(shortage_seq),
                target_so,
                "",
                f"【测试数据】非标定制大车走台栏杆组件#{empty_i}（未录物料编码测试）",
                2,
            ]
        )
        shortage_seq += 1

    # 场景15：缺件明细表存在“订单号格式错误”的记录（如缺少横杠、缺少行项目、含非法字符）
    malformed_orders = [
        ("10005510", "00101001", "【测试数据】大车锻造车轮组 Φ600（订单号漏横杠测试）", 4),
        ("100066-", "00202002", "【测试数据】小车硬齿面起升减速机 QJS-600（订单号缺行项目测试）", 1),
        ("ERR_SO#99", "00303001", "【测试数据】电气主起升变频器 75kW（非法订单号格式测试）", 2),
    ]
    for bad_so, m_code, m_desc, q_val in malformed_orders:
        shortage_rows.append([str(shortage_seq), bad_so, m_code, m_desc, q_val])
        shortage_seq += 1

    # 同时也向《采购明细表》注入少量备用/无缺件的已齐套采购记录以及采购表自身格式异常记录，使采购表总行数达到约 750+ 条
    extra_Idx = 0
    while len(po_rows) < 755:
        v_so_main, v_so_item, _ = vehicles[extra_Idx % len(vehicles)]
        cat_key = ["大车", "小车", "电气"][extra_Idx % 3]
        m_code, m_desc = CRANE_MATERIALS[cat_key][(extra_Idx // 3) % len(CRANE_MATERIALS[cat_key])]
        # 使用一个带后缀的齐套标准件编码，代表该车其它已正常到货不缺件的采购记录（测试不会干扰缺件匹配）
        non_short_code = f"0099{extra_Idx % 50:04d}"
        po_rows.append(
            [
                v_so_main,
                v_so_item,
                "2026-10-08",
                str(po_seq),
                "10",
                PURCHASE_GROUPS[3],
                non_short_code,
                f"【测试数据】随车标准紧固件包-{non_short_code}（非报缺正常齐套物料）",
                10,
                10,
                "已收货",
                "【测试数据】标准件成套申购",
                "【测试数据】已齐套入库并领用（测试非报缺物料隔离）",
            ]
        )
        po_seq += 1
        extra_Idx += 1

    # 在采购明细表中加入 3 条数据质量异常行（物料编码为空、行项目为空）
    po_rows.append(
        [
            "100088",
            "",
            "2026-10-12",
            str(po_seq),
            "10",
            PURCHASE_GROUPS[0],
            "00101001",
            "【测试数据】大车锻造车轮组（采购表缺失销售订单行项目测试）",
            4,
            0,
            "在途",
            "【测试数据】行项目缺失测试",
            "【测试数据】用于验证采购表订单组合异常捕获",
        ]
    )
    po_seq += 1
    po_rows.append(
        [
            "100090",
            "10",
            "2026-10-12",
            str(po_seq),
            "10",
            PURCHASE_GROUPS[2],
            "",
            "【测试数据】临时辅料电缆（采购表物料编码为空测试）",
            5,
            0,
            "正常",
            "【测试数据】无物料编码采购单",
            "【测试数据】用于验证采购表空物料编码隔离",
        ]
    )

    plan_headers = [
        "序号",
        "合同详情",
        "销售订单号",
        "计划交期",
        "计划周度",
        "大车配套件",
        "小车配套件",
        "电气配套件",
    ]
    po_headers = [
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
    shortage_headers = [
        "序号",
        "销售订单号",
        "物料编码",
        "物料描述",
        "缺件数量",
    ]

    plan_path = os.path.join(output_dir, "1_生产作业计划表_模拟测试数据.xlsx")
    po_path = os.path.join(output_dir, "2_采购明细表_模拟测试数据.xlsx")
    shortage_path = os.path.join(output_dir, "3_缺件明细表_模拟测试数据.xlsx")

    _write_styled_excel(
        plan_path,
        "生产作业计划表",
        plan_headers,
        plan_rows,
        text_col_indices=[1, 3],
    )
    _write_styled_excel(
        po_path,
        "采购明细表",
        po_headers,
        po_rows,
        text_col_indices=[1, 2, 4, 5, 7],
    )
    _write_styled_excel(
        shortage_path,
        "缺件明细表",
        shortage_headers,
        shortage_rows,
        text_col_indices=[1, 2, 3],
    )

    return {
        "plan_path": plan_path,
        "po_path": po_path,
        "shortage_path": shortage_path,
        "plan_count": len(plan_rows),
        "po_count": len(po_rows),
        "shortage_count": len(shortage_rows),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="生成生产物料排查模拟数据")
    parser.add_argument("--enterprise", action="store_true", help="生成企业级压力测试数据")
    parser.add_argument("--vehicles", type=int, default=5000, help="企业级台车数量")
    parser.add_argument("--shortages-per-vehicle", type=int, default=10, help="每台车缺件行数")
    args = parser.parse_args()
    info = (
        generate_enterprise_mock_files(vehicle_count=args.vehicles, shortages_per_vehicle=args.shortages_per_vehicle)
        if args.enterprise
        else generate_all_mock_files()
    )
    print(
        f"模拟数据生成完成！\n"
        f"- 生产作业计划表：{info['plan_count']} 台车 -> {info['plan_path']}\n"
        f"- 采购明细表：{info['po_count']} 条记录 -> {info['po_path']}\n"
        f"- 缺件明细表：{info['shortage_count']} 条记录 -> {info['shortage_path']}"
    )
