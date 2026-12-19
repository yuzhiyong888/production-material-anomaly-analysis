import json
import os
import sys
from copy import deepcopy
from typing import Any, Dict

DEFAULT_CONFIG: Dict[str, Any] = {
    "system_name": "生产物料异常智能排查系统",
    "version": "1.0.0",
    "order_combination": {
        "separator": "-",
        "template": "{sales_order}{sep}{sales_item}",
        "preserve_leading_zeros": True,
        "strip_whitespace": True,
        "allow_item_leading_zero_fallback": True,
        "valid_order_regex": r"^[A-Za-z0-9]+-[A-Za-z0-9]+$",
    },
    "duplicate_shortage_policy": {
        "deduplicate_exact_export_rows": True,
        "merge_same_vehicle_material_shortages": False,
    },
    "status_keywords": {
        "deleted": ["删除", "已删除", "取消", "已取消", "作废", "已作废", "冻结", "退回"],
        "completed_or_received": [
            "已完工",
            "已收货",
            "全部收货",
            "交货完成",
            "入库完成",
            "已完成",
            "收货完成",
        ],
        "partial_received": ["部分收货", "部分到货", "分批收货"],
        "normal_in_transit": [
            "正常",
            "已下达",
            "在途",
            "执行中",
            "采购中",
            "已审批",
            "待交货",
            "未收货",
        ],
    },
    "remark_keywords": {
        "design_change": [
            "设计变更",
            "图纸变更",
            "技术变更",
            "ECN",
            "技术通知",
            "改图",
            "设计修改",
            "图纸修改",
        ],
        "backlog_utilization": [
            "利用积压",
            "库存利用",
            "利库",
            "积压利用",
            "调拨库存",
            "盘活库存",
            "使用库存",
        ],
        "substitution": [
            "代用",
            "替代物料",
            "物料替换",
            "以大代小",
            "材质代用",
            "型号替换",
            "代料",
        ],
        "cancel_intent_in_remark": [
            "取消采购",
            "不需采购",
            "作废",
            "删单",
            "申请删除",
            "不再采购",
        ],
    },
}


def get_base_dir() -> str:
    """获取运行根目录（兼容 PyInstaller 打包环境与源码运行环境）"""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass and os.path.exists(os.path.join(meipass, "templates")):
            return meipass
        exe_dir = os.path.dirname(sys.executable)
        return exe_dir
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_writable_dir() -> str:
    """获取可写目录（用于保存配置、模拟数据及导出结果）"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config(config_path: str = None) -> Dict[str, Any]:
    """加载配置文件，若缺失则使用默认配置补齐"""
    config = deepcopy(DEFAULT_CONFIG)
    if config_path is None:
        writable_cfg = os.path.join(get_writable_dir(), "config.json")
        base_cfg = os.path.join(get_base_dir(), "config.json")
        config_path = writable_cfg if os.path.exists(writable_cfg) else base_cfg

    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            for key, value in user_cfg.items():
                if isinstance(value, dict) and isinstance(config.get(key), dict):
                    config[key].update(value)
                else:
                    config[key] = value
        except Exception:
            pass
    return config


def save_config(new_config: Dict[str, Any], config_path: str = None) -> Dict[str, Any]:
    """保存更新后的配置到 config.json"""
    current = load_config(config_path)
    for key, value in new_config.items():
        if isinstance(value, dict) and isinstance(current.get(key), dict):
            current[key].update(value)
        else:
            current[key] = value
    if config_path is None:
        config_path = os.path.join(get_writable_dir(), "config.json")
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    return current
