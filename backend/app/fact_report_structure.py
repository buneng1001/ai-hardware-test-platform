"""Build the source-ordered, four-domain hierarchy used by final test reports."""

import re
from collections import OrderedDict
from datetime import datetime

DOMAIN_SPECS = (
    {"key": "software", "name": "软件功能测试", "numeral": "一", "number": "1"},
    {"key": "communication", "name": "通信与外设测试", "numeral": "二", "number": "2"},
    {"key": "stability", "name": "稳定性与异常场景测试", "numeral": "三", "number": "3"},
    {"key": "firmware", "name": "固件与系统专项", "numeral": "四", "number": "4"},
)
_DOMAIN_BY_LABEL = {item["name"]: item["key"] for item in DOMAIN_SPECS}


def _text(value: object) -> str:
    return str(value or "").strip()


def _normalized(value: object) -> str:
    return re.sub(r"[\s_\-]+", "", _text(value)).lower()


def _split_explicit_domain(module_name: str) -> tuple[str | None, str]:
    for label, key in _DOMAIN_BY_LABEL.items():
        if module_name == label:
            return key, "综合测试"
        for separator in ("/", ">", "｜", "|", "：", ":"):
            prefix = label + separator
            if module_name.startswith(prefix):
                return key, module_name[len(prefix) :].strip() or "综合测试"
    return None, module_name


def classify_report_domain(module_name: str, test_item_name: str = "") -> str:
    """Classify a module/test item using reference-report domain semantics."""
    explicit, _ = _split_explicit_domain(_text(module_name))
    if explicit:
        return explicit

    module = _normalized(module_name)
    item = _normalized(test_item_name)
    combined = module + item

    # ADB data export is a software function; ordinary ADB device operations
    # are grouped with communication and peripherals.
    if "adb数据导出" in combined:
        return "software"

    # Firmware/system tooling takes precedence over communication keywords
    # (for example, WiFi Manager and BT Manager command-line utilities).
    if any(
        token in combined
        for token in (
            "固件",
            "刷机",
            "升级",
            "烧录",
            "fastboot",
            "命令行",
            "headcamctl",
            "thermalctl",
            "ota",
            "wifi-manager",
            "bt-manager",
        )
    ):
        return "firmware"

    # WiFi/BT/USB/ADB stress, disconnect and reconnect cases remain in
    # 通信与外设, rather than being moved into stability by their test wording.
    if any(
        token in combined
        for token in (
            "adb",
            "wifi",
            "wi-fi",
            "wlan",
            "蓝牙",
            "bluetooth",
            "usb",
            "通信",
            "外设",
        )
    ):
        return "communication"

    stability_tokens = (
        "稳定性",
        "长时间",
        "异常",
        "断电",
        "断连",
        "低电量",
        "续航",
        "压力",
        "恢复",
        "重启",
        "崩溃",
        "故障",
        "过热",
        "温度管理",
        "电池",
        "充放电",
        "充电性能",
        "写满",
    )
    if any(token in item for token in stability_tokens):
        return "stability"
    if any(token in module for token in stability_tokens):
        return "stability"
    return "software"


def _item_name(record: dict[str, object], module_name: str) -> str:
    item = _text(record.get("test_item"))
    if item and item not in {"未分类", "测试项目"} and item != module_name:
        return item
    return _text(record.get("title")) or module_name or "未分类测试项目"


def _unique(values: list[object]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _text(value)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _compact(values: list[str], limit: int = 6) -> str:
    return "、".join(values) if len(values) <= limit else "、".join(values[:limit]) + f"等共 {len(values)} 项"


def _parse_time(value: object) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Preserve the source wall-clock time; report timestamps are displayed as recorded.
    return parsed.replace(tzinfo=None)


def _format_time(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else "未记录"


def _technical_requirements(records: list[dict[str, object]]) -> str:
    references: OrderedDict[str, list[str]] = OrderedDict()
    ungrouped_numbers: list[str] = []
    for record in records:
        filename = _text(record.get("source_filename"))
        case_number = _text(record.get("case_number"))
        if filename:
            references.setdefault(filename, [])
            if case_number:
                references[filename].append(case_number)
        elif case_number:
            ungrouped_numbers.append(case_number)

    parts = []
    for filename, case_numbers in references.items():
        source_title = re.sub(r"\.(xlsx|xls|csv|json|docx|pdf)$", "", filename, flags=re.IGNORECASE)
        numbers = _compact(_unique(case_numbers), 10)
        parts.append(f"《{source_title}》-{numbers}" if numbers else f"来源文件：《{source_title}》")
    if ungrouped_numbers:
        parts.append("关联用例编号：" + _compact(_unique(ungrouped_numbers), 10))
    return "；".join(parts) if parts else "未记录"


def _trial_period(records: list[dict[str, object]]) -> str:
    starts = [dt for record in records if (dt := _parse_time(record.get("execution_started_at")))]
    ends = [dt for record in records if (dt := _parse_time(record.get("execution_completed_at")))]
    manual_times = [dt for record in records if (dt := _parse_time(record.get("executed_at")))]
    parts = []
    if starts or ends:
        parts.append(
            "自动化执行批次："
            + _format_time(min(starts) if starts else None)
            + " ~ "
            + _format_time(max(ends) if ends else None)
        )
    if manual_times:
        if len(manual_times) == 1:
            parts.append("未记录正式起止时间；人工执行记录时间：" + _format_time(manual_times[0]))
        else:
            parts.append(
                "未记录正式起止时间；人工执行记录时间范围："
                + _format_time(min(manual_times))
                + " ~ "
                + _format_time(max(manual_times))
            )
    return "；".join(parts) if parts else "未记录"


def _preparation(records: list[dict[str, object]]) -> str:
    notes = _unique([record.get("pre_test_notes") for record in records])
    package_names: list[str] = []
    for record in records:
        packages = record.get("data_packages")
        if isinstance(packages, list):
            for package in packages:
                package_names.append(
                    _text(package.get("name") or package.get("filename"))
                    if isinstance(package, dict)
                    else _text(package)
                )
    packages = _unique(package_names)
    parts = []
    if notes:
        parts.append("试前备注：" + "；".join(notes))
    if packages:
        parts.append("测试数据包：" + _compact(packages, 5))
    return "；".join(parts) if parts else "未记录"


def _conclusion(records: list[dict[str, object]]) -> str:
    statuses = {_text(record.get("status")) for record in records}
    statuses.discard("")
    if "failed" in statuses:
        return "不通过"
    if "blocked" in statuses:
        return "阻塞"
    if statuses == {"passed"}:
        return "通过"
    if statuses == {"not_executed"}:
        return "未执行"
    if "passed" in statuses and "not_executed" in statuses:
        return "部分未执行"
    return "未形成结论"


def _source_module_sections(
    snapshot: dict[str, object],
    profile_environment: str,
) -> list[dict[str, object]]:
    """For software and mixed products, preserve the project's source taxonomy."""
    numbered_modules = []
    for module_index, source_module in enumerate(snapshot.get("modules", []), start=1):
        if not isinstance(source_module, dict):
            continue
        module_name = _text(source_module.get("name")) or "未分类"
        grouped_items: OrderedDict[str, list[dict[str, object]]] = OrderedDict()
        records = [record for record in source_module.get("records", []) if isinstance(record, dict)]
        for record in records:
            grouped_items.setdefault(_item_name(record, module_name), []).append(record)

        module_number = f"1.{module_index}"
        numbered_items = []
        for item_index, (item_name, item_records) in enumerate(grouped_items.items(), start=1):
            inconsistent = any(_text(record.get("result_consistency")) for record in item_records)
            record_environments = _unique([record.get("test_environment") for record in item_records])
            environment = _compact(record_environments, 3) if record_environments else profile_environment
            numbered_items.append(
                {
                    "number": f"{module_number}.{item_index}",
                    "name": item_name,
                    "conclusion": _conclusion(item_records),
                    "consistency_note": ("自动化与人工结果存在不一致，双方事实记录均已保留。" if inconsistent else ""),
                    "environment": environment,
                    "technical_requirements": _technical_requirements(item_records),
                    "trial_period": _trial_period(item_records),
                    "preparation": _preparation(item_records),
                    "records": item_records,
                }
            )
        numbered_modules.append(
            {
                "number": module_number,
                "name": module_name,
                "items": numbered_items,
            }
        )

    return [
        {
            "key": "source_modules",
            "number": "1",
            "numeral": "一",
            "name": "测试项目",
            "modules": numbered_modules,
        }
    ]


def build_report_sections(snapshot: dict[str, object]) -> list[dict[str, object]]:
    """Use hardware reference domains only for pure-hardware projects.

    Web, mobile-app and hardware-plus-software projects retain the source
    module -> test item -> result hierarchy, avoiding hardware-only categories.
    """
    basic = snapshot.get("basic_information")
    profile = basic.get("product_profile") if isinstance(basic, dict) else None
    profile_environment = _text(profile.get("test_environment")) if isinstance(profile, dict) else ""
    profile_environment = profile_environment or "未记录"
    platform = str(profile.get("platform") or "none") if isinstance(profile, dict) else "none"

    if platform in {"web", "app", "hardware_software"}:
        return _source_module_sections(snapshot, profile_environment)

    domain_modules: dict[str, OrderedDict[str, OrderedDict[str, list[dict[str, object]]]]] = {
        spec["key"]: OrderedDict() for spec in DOMAIN_SPECS
    }

    for source_module in snapshot.get("modules", []):
        if not isinstance(source_module, dict):
            continue
        raw_name = _text(source_module.get("name")) or "未分类"
        explicit_domain, module_name = _split_explicit_domain(raw_name)
        module_name = module_name or "综合测试"
        records = [record for record in source_module.get("records", []) if isinstance(record, dict)]
        for record in records:
            item_name = _item_name(record, module_name)
            domain_key = explicit_domain or classify_report_domain(raw_name, item_name)
            grouped_items = domain_modules[domain_key].setdefault(module_name, OrderedDict())
            grouped_items.setdefault(item_name, []).append(record)

    result: list[dict[str, object]] = []
    for spec in DOMAIN_SPECS:
        modules = domain_modules[spec["key"]]
        numbered_modules = []
        for module_index, (module_name, grouped_items) in enumerate(modules.items(), start=1):
            module_number = f"{spec['number']}.{module_index}"
            numbered_items = []
            for item_index, (item_name, records) in enumerate(grouped_items.items(), start=1):
                inconsistent = any(_text(record.get("result_consistency")) for record in records)
                record_environments = _unique([record.get("test_environment") for record in records])
                environment = _compact(record_environments, 3) if record_environments else profile_environment
                numbered_items.append(
                    {
                        "number": f"{module_number}.{item_index}",
                        "name": item_name,
                        "conclusion": _conclusion(records),
                        "consistency_note": (
                            "自动化与人工结果存在不一致，双方事实记录均已保留。" if inconsistent else ""
                        ),
                        "environment": environment,
                        "technical_requirements": _technical_requirements(records),
                        "trial_period": _trial_period(records),
                        "preparation": _preparation(records),
                        "records": records,
                    }
                )
            numbered_modules.append(
                {
                    "number": module_number,
                    "name": module_name,
                    "items": numbered_items,
                }
            )
        result.append(
            {
                "key": spec["key"],
                "number": spec["number"],
                "numeral": spec["numeral"],
                "name": spec["name"],
                "modules": numbered_modules,
            }
        )
    return result
