"""Render fact reports as readable, test-engineering reports."""

import re
from html import escape

from app.fact_report_models import FactReport
from app.fact_report_structure import build_report_sections

STATUS_LABELS = {
    "passed": "通过",
    "failed": "不通过",
    "blocked": "阻塞",
    "not_executed": "未执行",
}
PRIORITY_LABELS = {"high": "高", "medium": "中", "low": "低"}
CN_NUMERALS = "一二三四五六七八九十"


def _escape(value: object) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def _status(value: object) -> str:
    key = str(value or "")
    return STATUS_LABELS.get(key, key or "未记录")


def _format_datetime(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text[:16].replace("T", " ")


def _rate_text(block: object) -> str:
    if not isinstance(block, dict) or not block:
        return "无数据"
    rate = block.get("rate")
    rate_text = f"{rate}%" if rate is not None else "无可统计结果"
    return (
        f"{rate_text}（通过 {block.get('passed', 0)} / 已测 {block.get('tested', 0)}，"
        f"未执行 {block.get('not_executed', 0)}）"
    )


def _profile_lines(profile: object) -> list[str]:
    if not isinstance(profile, dict):
        return []
    platform = {
        "web": "网页 / 后台",
        "app": "手机 App",
        "hardware_software": "硬件 + 软件",
    }.get(str(profile.get("platform")), "纯硬件")
    lines = [f"测试平台：{platform}"]
    if platform in {"纯硬件", "硬件 + 软件"}:
        parts = [
            f"实体按键 {profile.get('physical_keys', 0)} 个",
            f"指示灯 {profile.get('indicator_lights', 0)} 个",
            f"摄像头 {profile.get('cameras', 0)} 个",
            f"麦克风{'有' if profile.get('microphone') else '无'}",
            f"提示音{'有' if profile.get('buzzer') else '无'}",
        ]
        lines.append(f"硬件组成：{' · '.join(parts)}")
        if profile.get("interfaces"):
            lines.append(f"通信接口：{profile['interfaces']}")
    detail = profile.get("web_url") or profile.get("app_package") or ""
    if detail:
        lines.append(f"软件标识：{detail}")
    if profile.get("test_environment"):
        lines.append(f"测试环境：{profile['test_environment']}")
    return lines


def _test_item_name(record: dict[str, object]) -> str:
    item = str(record.get("test_item") or "").strip()
    module = str(record.get("module") or "").strip()
    return item if item and item != module else ""


def _group_records(records: list[dict[str, object]]) -> list[tuple[str, list[dict[str, object]]]]:
    groups: dict[str, list[dict[str, object]]] = {}
    for record in records:
        name = _test_item_name(record) or "测试项目"
        groups.setdefault(name, []).append(record)
    return list(groups.items())


def _condition_lines(record: dict[str, object]) -> list[tuple[str, str]]:
    fields = (
        ("前置条件", "preconditions"),
        ("输入数据", "input"),
        ("测试步骤", "steps"),
        ("预期结果", "expected_result"),
    )
    return [(label, str(record.get(key) or "").strip()) for label, key in fields if str(record.get(key) or "").strip()]


def _record_notes(record: dict[str, object]) -> str:
    notes = [str(record.get("notes") or "").strip(), str(record.get("result_consistency") or "").strip()]
    return "；".join(item for item in notes if item)


def _record_actual(record: dict[str, object]) -> str:
    message = str(record.get("message") or "").strip()
    if str(record.get("status")) == "not_executed" and message in {"", "未填写补充说明"}:
        return "本次未执行"
    return message or "未记录实际结果"


def _all_module_records(data: dict[str, object]) -> list[tuple[str, dict[str, object]]]:
    return [
        (str(module.get("name") or "未分类"), record)
        for module in data.get("modules", [])
        for record in module.get("records", [])
    ]


def _records_with_status(data: dict[str, object], statuses: set[str]) -> list[tuple[str, dict[str, object]]]:
    return [
        (module_name, record)
        for module_name, record in _all_module_records(data)
        if str(record.get("status") or "") in statuses
    ]


def _execution_method_summary(data: dict[str, object]) -> list[dict[str, object]]:
    records = _all_module_records(data)
    result = []
    for label, predicate in (
        ("自动化执行", lambda source: "自动化" in source),
        ("人工测试", lambda source: "人工" in source),
    ):
        selected = [record for _, record in records if predicate(str(record.get("source") or ""))]
        counts = {status: sum(1 for item in selected if item.get("status") == status) for status in STATUS_LABELS}
        tested = counts["passed"] + counts["failed"] + counts["blocked"]
        rate = f"{counts['passed'] / tested * 100:.1f}%" if tested else "—"
        result.append({"label": label, "counts": counts, "tested": tested, "rate": rate})
    return result


def _status_html(status: object) -> str:
    value = str(status or "")
    tone = "passed" if value in {"passed", "通过"} else "failed" if value in {"failed", "不通过"} else "pending"
    return f"<span class='status status-{tone}'>{_escape(_status(status))}</span>"


def _report_sections(data: dict[str, object]) -> list[dict[str, object]]:
    sections = data.get("report_sections")
    if isinstance(sections, list):
        return sections
    return build_report_sections(data)


def _item_conclusion(item: dict[str, object]) -> str:
    return str(item.get("conclusion") or "未形成结论")


def _record_condition_text(record: dict[str, object]) -> str:
    parts = [str(record.get("title") or "未命名测试项目").strip()]
    case_number = str(record.get("case_number") or "").strip()
    if case_number:
        parts.append(f"用例编号：{case_number}")
    parts.extend(f"{label}：{value}" for label, value in _condition_lines(record))
    return "\n".join(parts) if len(parts) > 1 else parts[0]


def _record_result_text(record: dict[str, object]) -> str:
    return f"执行状态：{_status(record.get('status'))}\n{_record_actual(record)}"


def _item_summary_rows(data: dict[str, object]) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    for domain in _report_sections(data):
        for module in domain.get("modules", []):
            for item in module.get("items", []):
                rows.append(
                    (
                        str(domain.get("numeral") or ""),
                        str(item.get("number") or ""),
                        str(item.get("name") or "未命名测试项目"),
                        _item_conclusion(item),
                    )
                )
    return rows


def _direction_module_indexes(item: object) -> set[int]:
    if isinstance(item, dict):
        evidence_refs = item.get("evidence_refs", [])
    else:
        evidence_refs = getattr(item, "evidence_refs", [])
    indexes: set[int] = set()
    for reference in evidence_refs:
        value = str(reference or "")
        match = re.fullmatch(r"module:(\d+)", value)
        if match:
            indexes.add(int(match.group(1)))
            continue
        match = re.fullmatch(r"record:(\d+):\d+", value)
        if match:
            indexes.add(int(match.group(1)))
    return indexes


def _cross_module_directions(items: list[object]) -> list[object]:
    return [item for item in items if len(_direction_module_indexes(item)) >= 2]


def _module_names_for_direction(item: object, snapshot: dict[str, object]) -> list[str]:
    names: list[str] = []
    modules = snapshot.get("modules", [])
    for index in sorted(_direction_module_indexes(item)):
        if 0 <= index < len(modules):
            name = str(modules[index].get("name") or "").strip()
            if name and name not in names:
                names.append(name)
    return names


def _analysis_text_sections(report: FactReport) -> list[tuple[str, list[str]]]:
    output = report.analysis.output
    if output is None:
        return []
    snapshot = report.snapshot
    directions = list(output.test_directions or [])
    directions.sort(key=lambda item: {"high": 0, "medium": 1, "low": 2}.get(item.priority, 9))
    overall = output.overall_evaluation

    def texts(items: list[object]) -> list[str]:
        return [
            _humanize_analysis_text(str(getattr(item, "content", "") or ""), snapshot)
            for item in items
            if str(getattr(item, "content", "") or "").strip()
        ]

    def limited(values: list[str], total: int, label: str) -> list[str]:
        result = values[:5]
        if total > len(result):
            result.append(f"其余 {total - len(result)} 项{label}已收录在下方完整分析明细中。")
        return result

    if overall is not None:
        key_values = texts(overall.main_issues)
        risk_values = texts(overall.quality_risks)
        improvement_values = texts(overall.next_steps)
    else:
        direction_findings = [
            f"{_humanize_analysis_text(item.title, snapshot)}（{PRIORITY_LABELS.get(item.priority, '未标注')}优先级）"
            for item in directions
        ]
        key_values = direction_findings or texts(output.risks)
        risk_values = texts(output.risks) or [
            f"{_humanize_analysis_text(item.title, snapshot)}：{_humanize_analysis_text(item.risk, snapshot)}"
            for item in directions
        ]
        if output.test_directions is not None:
            improvement_values = [
                f"{_humanize_analysis_text(item.title, snapshot)}：{_humanize_analysis_text(item.direction, snapshot)}"
                for item in directions
            ]
        else:
            improvement_values = texts(output.additional_verifications)

    cross_module_values: list[str] = []
    coverage_gap_values: list[str] = []
    for item in directions:
        title = _humanize_analysis_text(item.title, snapshot)
        modules = _module_names_for_direction(item, snapshot)
        if len(modules) >= 2:
            cross_module_values.append(
                f"{title}：涉及模块 {'、'.join(modules)}；"
                f"潜在影响：{_humanize_analysis_text(item.risk, snapshot)}；"
                f"建议验证：{_humanize_analysis_text(item.direction, snapshot)}"
            )
        gap = str(item.coverage_gap or "").strip()
        if gap:
            coverage_gap_values.append(f"{title}：{_humanize_analysis_text(gap, snapshot)}")

    key_findings = limited(key_values, len(key_values), "关键问题")
    risks = limited(risk_values, len(risk_values), "风险")
    improvements = limited(improvement_values, len(improvement_values), "后续验证重点")
    cross_module = limited(cross_module_values, len(cross_module_values), "跨模块关联")
    coverage_gaps = limited(coverage_gap_values, len(coverage_gap_values), "覆盖缺口")
    strengths = texts(output.verified_strengths)

    return [
        ("已验证成果", strengths or ["本轮选定记录中没有可单独确认的有效通过成果。"]),
        ("主要问题", key_findings or ["本轮选定记录中未发现需要单独列出的不通过、阻塞或覆盖缺口。"]),
        ("质量风险", risks or ["本轮分析未识别出有事实依据、需要单独列出的质量风险。"]),
        ("后续验证重点", improvements or ["当前选定范围内暂无额外的后续验证建议。"]),
        ("跨模块关联分析", cross_module or ["本轮未形成具备多模块证据支撑的明确关联结论。"]),
        ("测试覆盖缺口", coverage_gaps or ["本轮结构化分析未识别出需要单独列出的测试覆盖缺口。"]),
    ]


def _quality_status(report: FactReport) -> tuple[str, str]:
    labels = {
        "met": "本轮范围达标",
        "conditional": "有条件达标",
        "not_met": "测试要求未达标",
        "undetermined": "本轮验证未达标",
    }
    output = report.analysis.output
    if output is not None and output.quality_status:
        status = output.quality_status
        return status, labels.get(status, labels["undetermined"])

    records = [
        record
        for module in report.snapshot.get("modules", [])
        if isinstance(module, dict)
        for record in module.get("records", [])
        if isinstance(record, dict)
    ]
    basic = report.snapshot.get("basic_information")
    basic = basic if isinstance(basic, dict) else {}
    automation = basic.get("automation_execution")
    simulation_mode = isinstance(automation, dict) and automation.get("execution_mode") == "data_driven_simulation"

    def item_key(record: dict[str, object]) -> tuple[str, str, str]:
        return (
            str(record.get("module") or ""),
            str(record.get("case_number") or record.get("title") or ""),
            str(record.get("test_item") or ""),
        )

    real_failures = [
        record
        for record in records
        if record.get("status") == "failed" and not (simulation_mode and record.get("source") == "自动化")
    ]
    inconsistent_keys = {item_key(record) for record in records if str(record.get("result_consistency") or "").strip()}
    confirmed_failures = [record for record in real_failures if item_key(record) not in inconsistent_keys]
    simulated_records = [record for record in records if simulation_mode and record.get("source") == "自动化"]
    manual_cases = {str(record.get("case_number") or "") for record in records if record.get("source") == "人工"}
    unresolved_simulation = any(
        record.get("status") == "failed"
        or not str(record.get("case_number") or "")
        or str(record.get("case_number") or "") not in manual_cases
        for record in simulated_records
    )
    unresolved = (
        not records
        or real_failures
        or unresolved_simulation
        or any(record.get("status") in {"blocked", "not_executed"} for record in records)
        or inconsistent_keys
    )
    if confirmed_failures:
        status = "not_met"
    elif unresolved:
        status = "undetermined"
    elif records and all(record.get("status") == "passed" for record in records):
        status = "met"
    else:
        status = "undetermined"
    return status, labels[status]


def _analysis_full_details(report: FactReport) -> dict[str, list[dict[str, object]] | list[str]]:
    output = report.analysis.output
    if output is None:
        return {"directions": [], "additional": [], "regression": []}
    snapshot = report.snapshot
    directions = list(output.test_directions or [])
    directions.sort(key=lambda item: {"high": 0, "medium": 1, "low": 2}.get(item.priority, 9))
    return {
        "directions": [
            {
                "title": _humanize_analysis_text(item.title, snapshot),
                "priority": PRIORITY_LABELS.get(item.priority, "未标注"),
                "coverage_gap": _humanize_analysis_text(item.coverage_gap, snapshot),
                "risk": _humanize_analysis_text(item.risk, snapshot),
                "direction": _humanize_analysis_text(item.direction, snapshot),
                "modules": _module_names_for_direction(item, snapshot),
            }
            for item in directions
        ],
        "additional": [_humanize_analysis_text(item.content, snapshot) for item in output.additional_verifications],
        "regression": [_humanize_analysis_text(item.content, snapshot) for item in output.regression_recommendations],
    }


def render_text(report: FactReport) -> str:
    data = report.snapshot
    basic = data["basic_information"]
    sections = _report_sections(data)
    overview = _item_summary_rows(data)
    source_files = list(
        dict.fromkeys(
            str(record.get("source_filename") or "").strip()
            for module in data.get("modules", [])
            for record in module.get("records", [])
            if str(record.get("source_filename") or "").strip()
        )
    )
    project_context_lines = []
    for label, key in (
        ("项目说明", "project_description"),
        ("版本名称", "product_version_name"),
        ("版本说明 / 本阶段计划", "product_version_description"),
        ("版本补充说明", "version_ai_context"),
    ):
        value = str(basic.get(key) or "").strip()
        if value:
            project_context_lines.append(f"{label}：{value}")
    project_context_lines.extend(_profile_lines(basic.get("product_profile")))
    if source_files:
        project_context_lines.append(
            "测试用例来源文件："
            + "、".join(source_files[:10])
            + (f"等 {len(source_files)} 个文件" if len(source_files) > 10 else "")
        )
    attachments = list(
        dict.fromkeys(
            str(item.filename or "").strip()
            for item in report.attachment_summary.attachments
            if str(item.filename or "").strip()
        )
    )
    lines = [
        f"{basic.get('project_name', '')} · {basic.get('product_name', '')} 最终测试报告",
        f"产品版本：{basic.get('product_version', '')}    测试组：{basic.get('test_group', '')}",
        f"报告生成时间：{_format_datetime(basic.get('generated_at')) or '未记录'}",
    ]
    if project_context_lines:
        lines.extend(["", "项目与版本背景", *project_context_lines])
    if attachments:
        lines.extend(["", "报告附件", *[f"- {filename}" for filename in attachments]])
    lines.extend(
        [
            "",
            "测试项目总览",
            "编号 | 项目名称 | 是否通过",
        ]
    )
    for domain in sections:
        lines.append(f"[{domain.get('numeral', '')}、{domain.get('name', '')}]")
        if not domain.get("modules"):
            lines.append("  当前来源中没有归入该领域的测试项目。")
        for module in domain.get("modules", []):
            lines.append(f"  {module.get('number', '')} {module.get('name', '')}")
            for item in module.get("items", []):
                lines.append(f"{item.get('number', '')} | {item.get('name', '')} | {_item_conclusion(item)}")
    if not overview:
        lines.append("当前没有可展示的测试项目。")

    for domain in sections:
        lines.extend(["", f"{domain.get('numeral', '')}、{domain.get('name', '')}"])
        if not domain.get("modules"):
            lines.append("当前来源中没有归入该领域的测试项目。")
        for module in domain.get("modules", []):
            lines.extend(["", f"{module.get('number', '')} {module.get('name', '')}"])
            for item in module.get("items", []):
                records = item.get("records", [])
                lines.extend(
                    [
                        "",
                        f"{item.get('number', '')} {item.get('name', '')}",
                        f"a) 实际测试环境：{item.get('environment') or '未记录'}",
                        f"b) 技术条件及要求：{item.get('technical_requirements') or '未记录'}",
                        f"c) 试验起止时间：{item.get('trial_period') or '未记录'}",
                        f"d) 试验准备：{item.get('preparation') or '未记录'}",
                        "e) 测试结果：",
                        "试验条件 | 试验结果 | 备注",
                    ]
                )
                for record in records:
                    condition = _record_condition_text(record).replace("\n", "；")
                    result = _record_result_text(record).replace("\n", "；")
                    notes = _record_notes(record) or "—"
                    lines.append(f"{condition} | {result} | {notes}")
                if not records:
                    lines.append("未记录 | 未记录 | —")
                lines.append(f"f) 测试结论：{_item_conclusion(item)}")
                if item.get("consistency_note"):
                    lines.append(f"结果一致性说明：{item['consistency_note']}")

    historical_reports = data.get("historical_reports", [])
    if historical_reports:
        lines.extend(["", "历史报告对照（独立统计，不计入当前版本）"])
        for source in historical_reports:
            statistics = source.get("statistics_snapshot")
            statistics = statistics if isinstance(statistics, dict) else {}
            pass_rate = statistics.get("pass_rate")
            pass_rate = pass_rate if isinstance(pass_rate, dict) else {}
            overall = pass_rate.get("overall")
            lines.append(
                f"- 报告 #{source.get('report_id', '未记录')}｜版本 {source.get('product_version') or '未记录'}｜"
                f"测试组 {source.get('test_group') or '未记录'}｜"
                f"生成时间 {_format_datetime(source.get('generated_at')) or '未记录'}｜"
                f"独立通过率 {_rate_text(overall)}"
            )

    lines.extend(["", "AI 测试分析", _analysis_status_message(report)])
    if report.analysis.output:
        output = report.analysis.output
        _, quality_label = _quality_status(report)
        lines.extend(
            [
                "",
                "整体测试评价",
                f"本轮测试结论：{quality_label}",
                _humanize_analysis_text(output.stage_recommendation.suggestion, data),
                "本轮范围与执行情况：" + _humanize_analysis_text(output.stage_recommendation.content, data),
            ]
        )
        for title, entries in _analysis_text_sections(report):
            lines.extend(["", title])
            lines.extend(f"- {entry}" for entry in entries)
        details = _analysis_full_details(report)
        directions = details["directions"]
        additional = details["additional"]
        regression = details["regression"]
        if directions or additional or regression:
            lines.extend(["", "完整分析明细"])
            if directions:
                lines.append(f"完整测试方向清单（{len(directions)} 项）")
                for index, item in enumerate(directions, start=1):
                    lines.append(f"{index}. {item['title']}（{item['priority']}优先级）")
                    if item["modules"]:
                        lines.append("   关联模块：" + "、".join(item["modules"]))
                    lines.append("   覆盖缺口：" + str(item["coverage_gap"]))
                    lines.append("   风险：" + str(item["risk"]))
                    lines.append("   建议：" + str(item["direction"]))
            if additional:
                lines.extend(["", "补充验证建议"])
                lines.extend(f"- {item}" for item in additional)
            if regression:
                lines.extend(["", "回归建议"])
                lines.extend(f"- {item}" for item in regression)
    else:
        lines.append("AI 分析未提供结果；以上事实报告仍可独立使用。")

    return "\n".join(lines)


def _condition_html(record: dict[str, object]) -> str:
    lines = _condition_lines(record)
    case_number = str(record.get("case_number") or "").strip()
    title = _escape(record.get("title") or "未命名测试项目")
    parts = [f"<strong>{title}</strong>"]
    if case_number:
        parts.append(f"<small>用例编号：{_escape(case_number)}</small>")
    if lines:
        parts.append(
            "<dl class='report-condition-list'>"
            + "".join(f"<div><dt>{_escape(label)}</dt><dd>{_escape(value)}</dd></div>" for label, value in lines)
            + "</dl>"
        )
    elif not case_number:
        parts.append("<p class='empty'>未提供详细试验条件。</p>")
    return "".join(parts)


def _result_html(record: dict[str, object]) -> str:
    return (
        f"<div class='report-result-status'>{_status_html(record.get('status'))}</div>"
        f"<p>{_escape(_record_actual(record))}</p>"
    )


def _render_item_table(item: dict[str, object]) -> str:
    records = item.get("records", [])
    rows = "".join(
        "<tr>"
        f"<td>{_condition_html(record)}</td>"
        f"<td>{_result_html(record)}</td>"
        f"<td>{_escape(_record_notes(record) or '—')}</td>"
        "</tr>"
        for record in records
    )
    if not rows:
        rows = "<tr><td>未记录</td><td>未记录实际结果</td><td>—</td></tr>"
    return (
        "<div class='report-table-wrap'>"
        "<table class='report-detail-table'>"
        "<thead><tr><th>试验条件</th><th>试验结果</th><th>备注</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def _render_report_overview(sections: list[dict[str, object]]) -> str:
    rows: list[str] = []
    for domain in sections:
        rows.append(
            f"<tr class='report-summary-domain'><th colspan='3'>"
            f"{_escape(domain.get('numeral', ''))}、{_escape(domain.get('name', ''))}</th></tr>"
        )
        if not domain.get("modules"):
            rows.append(
                "<tr class='report-summary-empty'><td colspan='3'>当前来源中没有归入该领域的测试项目。</td></tr>"
            )
        for module in domain.get("modules", []):
            rows.append(
                f"<tr class='report-summary-module'><th colspan='3'>"
                f"{_escape(module.get('number', ''))} {_escape(module.get('name', ''))}</th></tr>"
            )
            for item in module.get("items", []):
                rows.append(
                    "<tr>"
                    f"<td class='report-summary-number'>{_escape(item.get('number', ''))}</td>"
                    f"<td>{_escape(item.get('name', ''))}</td>"
                    f"<td>{_status_html(_item_conclusion(item))}</td>"
                    "</tr>"
                )
    if not rows:
        rows.append("<tr><td colspan='3'>当前没有可展示的测试项目。</td></tr>")
    return (
        "<div class='report-table-wrap'><table class='report-overview-table'>"
        "<thead><tr><th>编号</th><th>项目名称</th><th>是否通过</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _render_test_item(item: dict[str, object]) -> str:
    environment = str(item.get("environment") or "未记录")
    requirements = str(item.get("technical_requirements") or "未记录")
    period = str(item.get("trial_period") or "未记录")
    preparation = str(item.get("preparation") or "未记录")
    consistency = (
        f"<p class='report-consistency-note'>{_escape(item['consistency_note'])}</p>"
        if item.get("consistency_note")
        else ""
    )
    return f"""
<section class='report-test-item' id='item-{_escape(item.get("number", ""))}'>
  <h4>{_escape(item.get("number", ""))} {_escape(item.get("name", ""))}</h4>
  <dl class='report-item-meta'>
    <div><dt>a) 实际测试环境</dt><dd>{_escape(environment)}</dd></div>
    <div><dt>b) 技术条件及要求</dt><dd>{_escape(requirements)}</dd></div>
    <div><dt>c) 试验起止时间</dt><dd>{_escape(period)}</dd></div>
    <div><dt>d) 试验准备</dt><dd>{_escape(preparation)}</dd></div>
  </dl>
  <h5>e) 测试结果</h5>
  {_render_item_table(item)}
  <p class='report-item-conclusion'>f) 测试结论：{_status_html(_item_conclusion(item))}</p>
  {consistency}
</section>
"""


def _render_report_domains(sections: list[dict[str, object]]) -> str:
    rendered: list[str] = []
    for domain in sections:
        modules: list[str] = []
        for module in domain.get("modules", []):
            items = "".join(_render_test_item(item) for item in module.get("items", []))
            modules.append(
                f"<section class='report-module'><h3>{_escape(module.get('number', ''))} "
                f"{_escape(module.get('name', '未分类'))}</h3>{items}</section>"
            )
        if not modules:
            modules.append("<p class='empty'>当前来源中没有归入该领域的测试项目。</p>")
        rendered.append(
            f"<section class='report-domain' id='domain-{_escape(domain.get('key', 'unknown'))}'>"
            f"<h2>{_escape(domain.get('numeral', ''))}、{_escape(domain.get('name', ''))}</h2>"
            f"{''.join(modules)}</section>"
        )
    return "".join(rendered) or "<p class='empty'>当前没有可展示的测试项目。</p>"


def _render_ai(report: FactReport) -> str:
    status_message = _analysis_status_message(report)
    if report.analysis.output is None:
        return (
            f"<p class='ai-status'>{_escape(status_message)}</p>"
            "<p class='empty'>AI 分析未提供结果；事实报告已独立生成，不影响测试事实和测试结论。</p>"
        )
    output = report.analysis.output
    quality_status, quality_label = _quality_status(report)
    quality_class = {
        "met": "quality-met",
        "conditional": "quality-conditional",
        "not_met": "quality-not-met",
        "undetermined": "quality-undetermined",
    }.get(quality_status, "quality-undetermined")
    quality_explanation = {
        "met": "本轮纳入报告的执行记录均通过；该结论仅适用于本报告选定范围。",
        "conditional": "本轮结果满足部分条件，但仍存在需要按条件跟进的事项。",
        "not_met": "本轮存在可信的非模拟执行失败记录，相关测试要求尚未达成。",
        "undetermined": (
            "这里的“未达标”指本轮验证证据或覆盖尚未闭环，不代表已经确认产品质量不合格；"
            "模拟失败、未执行和结果不一致均需进一步核实。"
        ),
    }.get(quality_status, "当前证据不足以确定本轮质量状态。")
    pass_rate = report.snapshot.get("pass_rate")
    pass_rate = pass_rate if isinstance(pass_rate, dict) else {}

    def execution_metrics(key: str) -> dict[str, int]:
        value = pass_rate.get(key)
        value = value if isinstance(value, dict) else {}
        return {
            metric: int(value.get(metric) or 0) for metric in ("total", "passed", "failed", "blocked", "not_executed")
        }

    execution_rows = [
        ("自动化", execution_metrics("automation")),
        ("人工", execution_metrics("manual")),
        ("合计", execution_metrics("overall")),
    ]
    execution_rows = [row for row in execution_rows if row[0] == "合计" or row[1]["total"] > 0]
    execution_table_rows = "".join(
        "<tr" + (" class='ai-execution-total'" if label == "合计" else "") + ">"
        f"<th scope='row'>{label}</th>"
        + "".join(f"<td>{metrics[key]}</td>" for key in ("total", "passed", "failed", "blocked", "not_executed"))
        + "</tr>"
        for label, metrics in execution_rows
    )
    execution_table = (
        "<div class='ai-execution-table-wrap'><table class='ai-execution-summary-table'>"
        "<thead><tr><th>记录来源</th><th>记录总数</th><th>通过</th><th>失败</th><th>阻塞</th><th>未执行</th></tr></thead>"
        f"<tbody>{execution_table_rows}</tbody></table></div>"
    )
    scope_content = _humanize_analysis_text(output.stage_recommendation.content, report.snapshot)
    scope_content = re.sub(
        r"本轮纳入报告的执行记录共\s*\d+\s*项[：:][^。！？]*[。！？]?",
        "",
        scope_content,
    ).strip()
    parts = [
        f"<p class='ai-status'>{_escape(status_message)}</p>",
        "<section class='ai-block ai-overall'><h3>整体测试评价</h3>",
        "<div class='ai-quality-row'><strong>本轮测试结论</strong>"
        f"<span class='quality-badge {quality_class}'>{_escape(quality_label)}</span></div>",
        f"<p class='ai-overall-summary'>"
        f"{_escape(_humanize_analysis_text(output.stage_recommendation.suggestion, report.snapshot))}</p>",
        f"<p class='ai-verdict-note'>{_escape(quality_explanation)}</p>",
        "<div class='ai-overall-scope'><strong>本轮范围与执行情况</strong>",
        execution_table,
        f"<p class='ai-overall-scope-note'>{_escape(scope_content)}</p>",
        "</div>",
        "</section>",
    ]
    for title, entries in _analysis_text_sections(report):
        rendered = "".join(f"<li>{_escape(entry)}</li>" for entry in entries)
        parts.append(f"<section class='ai-block'><h3>{_escape(title)}</h3><ul>{rendered}</ul></section>")

    details = _analysis_full_details(report)
    directions = details["directions"]
    additional = details["additional"]
    regression = details["regression"]
    if directions:
        priority_groups = (
            ("高优先级", [item for item in directions if item["priority"] == "高"], True),
            ("中优先级", [item for item in directions if item["priority"] == "中"], False),
            ("低优先级", [item for item in directions if item["priority"] == "低"], False),
        )
        direction_parts = []
        for label, group_items, expanded in priority_groups:
            if not group_items:
                continue
            rendered_directions = []
            for item in group_items:
                modules = (
                    "<p class='ai-evidence'>关联模块：" + _escape("、".join(item["modules"])) + "</p>"
                    if item["modules"]
                    else ""
                )
                rendered_directions.append(
                    "<li class='ai-direction'>"
                    f"<h4>{_escape(item['title'])}<span>{_escape(item['priority'])}优先级</span></h4>"
                    f"<p><strong>覆盖缺口：</strong>{_escape(item['coverage_gap'])}</p>"
                    f"<p><strong>风险：</strong>{_escape(item['risk'])}</p>"
                    f"<p><strong>建议：</strong>{_escape(item['direction'])}</p>"
                    f"{modules}</li>"
                )
            open_attribute = " open" if expanded else ""
            direction_parts.append(
                f"<details class='ai-priority-details'{open_attribute}>"
                f"<summary>{_escape(label)}（{len(group_items)} 项）</summary>"
                + "<ol class='ai-direction-list'>"
                + "".join(rendered_directions)
                + "</ol></details>"
            )
        parts.append(
            f"<section class='ai-full-directions'><h4>重点测试方向（{len(directions)} 项）</h4>"
            + "".join(direction_parts)
            + "</section>"
        )

    if additional or regression:
        detail_parts = []
        if additional:
            detail_parts.append(
                "<h4>补充验证建议</h4><ul>" + "".join(f"<li>{_escape(item)}</li>" for item in additional) + "</ul>"
            )
        if regression:
            detail_parts.append(
                "<h4>回归建议</h4><ul>" + "".join(f"<li>{_escape(item)}</li>" for item in regression) + "</ul>"
            )
        summary = f"展开补充验证与回归建议（{len(additional)} 项补充验证、{len(regression)} 项回归建议）"
        parts.append(
            "<details class='ai-full-details'><summary>"
            + _escape(summary)
            + "</summary>"
            + "".join(detail_parts)
            + "</details>"
        )
    return "".join(parts)


def _humanize_analysis_text(value: str, snapshot: dict[str, object]) -> str:
    labels = {
        "stage_progress": "总体测试结论",
        "scope_overview": "测试范围",
        "execution_context": "测试环境与执行信息",
        "source_catalog": "当前版本用例定义",
        "product_profile": "产品画像",
    }
    for module_index, module in enumerate(snapshot.get("modules", [])):
        labels[f"module:{module_index}"] = str(module.get("name") or "相关测试模块")
        for record_index, record in enumerate(module.get("records", [])):
            record_label = str(record.get("title") or "相关测试项目")
            labels[f"record:{module_index}:{record_index}"] = record_label
    for index, issue in enumerate(snapshot.get("cross_module_issues", [])):
        labels[f"cross_issue:{index}"] = str(issue.get("message") or "跨模块问题")
    for item in snapshot.get("historical_reports", []):
        labels[f"history_report:{item.get('report_id')}"] = f"{item.get('product_version') or ''} 历史测试报告"
    result = value
    for reference, label in sorted(labels.items(), key=lambda pair: len(pair[0]), reverse=True):
        result = result.replace(reference, label)
    for _, record in _all_module_records(snapshot):
        case_number = str(record.get("case_number") or "")
        if case_number:
            result = result.replace(case_number, "")
    return re.sub(r"[（(]\s*[）)]", "", result)


def _analysis_status_message(report: FactReport) -> str:
    error = report.analysis.error or {}
    if report.analysis.status == "failed" and error.get("kind") == "output_truncated":
        return "AI 分析未完成：模型返回内容不完整。"
    if report.analysis.status == "failed" and error.get("kind") == "timeout":
        return "AI 分析未完成：模型请求超时。"
    return report.analysis.message


STYLE = """
:root{color-scheme:light;--ink:#243746;--muted:#5d7180;--line:#cbd6de;--head:#eaf0f4;--soft:#f6f8fa;--blue:#1e6f9f;--green:#18794e;--red:#b42332;--amber:#946200}
*{box-sizing:border-box}
body{margin:0;padding:28px 18px 64px;background:#eef2f5;color:var(--ink);
font:14px/1.7 "Microsoft YaHei","PingFang SC",system-ui,sans-serif}
.report-document{max-width:1240px;margin:0 auto;padding:clamp(24px,4vw,58px);
background:#fff;border:1px solid #d5dee5;box-shadow:0 10px 35px rgba(24,44,60,.08)}
.report-header{padding-bottom:24px;border-bottom:2px solid #31546b}
.report-header h1{margin:0 0 8px;font-size:30px;line-height:1.3;color:#18364a}
.report-subtitle{margin:0;color:var(--muted)}
.report-meta{display:flex;flex-wrap:wrap;gap:8px 22px;margin-top:14px;color:var(--muted);font-size:13px}
.report-section{margin-top:30px}
.report-section>h2{margin:0 0 14px;padding-bottom:8px;border-bottom:1px solid var(--line);font-size:21px;color:#1c3c52}
.report-section>h3{margin:24px 0 10px;font-size:17px;color:#254b63}
.report-summary{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin-top:20px}
.method-summary-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
#failed .issue-list,#blocked .issue-list{padding-left:0;list-style:none}
#failed .issue-list li,#blocked .issue-list li{margin:8px 0;padding:10px 12px;
border-left:3px solid #b86c58;background:#fafbfc}
#failed .issue-list small,#blocked .issue-list small{display:block;margin-top:3px;color:#6b7d88;font-size:11px}
#failed .issue-list p,#blocked .issue-list p{margin:5px 0 0}
.summary-stat{padding:12px 14px;border:1px solid var(--line);background:var(--soft)}
.summary-stat span{display:block;color:var(--muted);font-size:12px}
.summary-stat strong{display:block;margin-top:3px;font-size:21px;font-variant-numeric:tabular-nums}
.conclusion{margin-top:14px;padding:13px 16px;border-left:4px solid #39799b;background:#f0f6f9}
.conclusion strong{display:block;margin-bottom:3px;color:#1c4f6d}
.report-table-wrap,.detail-table-wrap{width:100%;overflow-x:auto}
table{width:100%;border-collapse:collapse;margin:10px 0 18px}
th,td{padding:10px 12px;border:1px solid #cbd6de;text-align:left;vertical-align:top}
thead th{background:#e6edf2;color:#314b5d;font-weight:700}
.summary-table{table-layout:auto}
.summary-table .summary-module th{background:#e9f0f4;color:#28495f;font-size:14px}
.summary-number{width:150px;color:#526b7a;font-variant-numeric:tabular-nums}
.summary-table td:nth-child(2){width:70%}
.summary-table td:nth-child(2) small{display:block;color:var(--muted);font-size:11px}
.summary-table td:nth-child(2) strong{font-weight:650}
.status{display:inline-block;padding:2px 9px;border:1px solid #c5d1d9;border-radius:4px;
background:#f1f4f6;color:#455b69;font-size:12px;white-space:nowrap}.status-passed{border-color:#a8d7bd;background:#edf8f1;color:var(--green)}
.status-failed{border-color:#e5b7bd;background:#fff1f2;color:var(--red)}
.status-pending{border-color:#e4d1a2;background:#fff8e8;color:var(--amber)}
.module-section{margin-top:30px;break-inside:avoid}
.module-section>h3{margin:0 0 6px;padding-bottom:8px;border-bottom:1px solid var(--line);font-size:19px;color:#1e435a}
.module-conclusion{margin:4px 0 16px;color:var(--muted);font-size:13px}
.test-item-group{margin-top:20px}
.test-item-group>h4{margin:0 0 10px;font-size:16px;color:#315c75}
.test-record{margin:0 0 20px;padding:16px;border:1px solid #d2dce3;background:#fff;break-inside:avoid}
.test-record-head{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;margin-bottom:10px}
.test-record-head h5{margin:0;font-size:15px;color:#203e53}
.record-meta{margin:4px 0 0;color:var(--muted);font-size:12px}
.detail-table{table-layout:fixed;font-size:13px}
.detail-table th:nth-child(1),.detail-table td:nth-child(1){width:40%}
.detail-table th:nth-child(2),.detail-table td:nth-child(2){width:40%}
.detail-table th:nth-child(3),.detail-table td:nth-child(3){width:20%}
.detail-table td{overflow-wrap:anywhere;white-space:pre-wrap}
.detail-table p{margin:0 0 7px}
.detail-table p:last-child{margin-bottom:0}
.record-conclusion{margin:8px 0 0;font-size:12px;color:var(--muted)}
.record-conclusion .status{margin-left:5px}
.ai-block{margin:18px 0;padding:16px;border:1px solid #d4dfe6;background:#f8fafb}
.ai-block h3{margin:0 0 10px;color:#244c64}
.ai-full-details{margin:16px 0;border:1px solid #d4dfe6;background:#fff}
.ai-full-details>summary{padding:11px 14px;color:#315b74;font-weight:700;cursor:pointer}
.ai-full-details[open]>summary{border-bottom:1px solid #d4dfe6;background:#f8fafb}
.ai-full-details>h4{margin:16px 14px 8px;color:#315b74}
.ai-full-details .ai-direction{margin:10px 14px;padding:12px;border:1px solid #d6e0e7;background:#fff}
.ai-full-details .ai-direction h4{margin:0 0 8px}
.ai-full-details .ai-direction p{margin:6px 0}
.ai-full-details .ai-direction-list{padding:0 14px 0 36px}

.ai-direction{margin:10px 0;padding:12px;border:1px solid #d6e0e7;background:#fff}
.ai-full-directions{margin:18px 0}
.ai-full-directions>h4{margin:0 0 10px;color:#315b74}
.ai-priority-details{margin:10px 0;border:1px solid #d6e0e7;border-radius:6px;background:#fff}
.ai-priority-details>summary{padding:10px 13px;color:#315b74;font-weight:750;cursor:pointer}
.ai-priority-details[open]>summary{border-bottom:1px solid #d6e0e7;background:#f8fafb}
.ai-priority-details .ai-direction-list{padding:10px 14px 10px 36px}
.ai-direction h4{display:flex;align-items:center;gap:10px;margin:0 0 8px}
.ai-direction h4 span{font-size:11px;color:var(--muted);font-weight:500}
.ai-direction p{margin:5px 0}
.ai-status{color:#315a70;font-weight:650}
.ai-evidence,.muted,.empty{color:var(--muted)}
ul{padding-left:22px}
li{margin:5px 0}
.attachment-list{display:flex;flex-wrap:wrap;gap:8px;list-style:none;padding:0}
.attachment-list li{padding:5px 10px;border:1px solid var(--line);background:var(--soft)}
.toc{position:fixed;top:16px;right:16px;z-index:10;font-size:13px}
.toc summary{padding:8px 13px;border:1px solid #b8c7d1;border-radius:7px;
background:#fff;box-shadow:0 4px 14px rgba(20,34,50,.1);cursor:pointer}
.toc ol{margin:0;padding:10px 16px 10px 30px;max-height:60vh;overflow:auto;
border:1px solid #cbd5e1;background:#fff;box-shadow:0 8px 20px rgba(20,34,50,.12)}
.toc a{color:var(--blue);text-decoration:none}
.toc a:hover{text-decoration:underline}
@media(max-width:760px){
.method-summary-grid{grid-template-columns:minmax(0,1fr)}
body{padding:0}
.report-document{padding:22px 16px;border:0}
.report-summary{grid-template-columns:repeat(2,minmax(0,1fr))}
.test-record-head{display:grid}
.detail-table,.detail-table tbody,.detail-table tr,.detail-table td{display:block;width:100%}
.detail-table thead{display:none}
.detail-table td{border-bottom:0}
.detail-table td:last-child{border-bottom:1px solid var(--line)}
.toc{position:sticky;top:0;float:right;margin:8px 8px 0 0}
}@media print{
body{padding:0;background:#fff}
.report-document{max-width:none;border:0;box-shadow:none;padding:0}
.toc{display:none}
.report-section,.module-section,.test-record{break-inside:avoid}
}"""


STYLE += """
/* Final report: reproduce the source Word report's hierarchy and per-item a-f sequence. */
.report-document{max-width:1440px;padding:clamp(22px,3.4vw,52px)}
.report-kicker{margin:0 0 8px;color:#52758b;font-size:11px;font-weight:750;letter-spacing:.14em}
.report-header h1{font-size:clamp(24px,2.4vw,34px);overflow-wrap:anywhere}
.report-meta{gap:8px 22px}
.report-section{margin-top:34px}
.report-section>h2{font-size:clamp(20px,1.8vw,24px)}
.report-summary-table{table-layout:fixed}
.report-summary-table th:nth-child(1),.report-summary-table td:nth-child(1){width:17%;font-variant-numeric:tabular-nums}
.report-summary-table th:nth-child(2),.report-summary-table td:nth-child(2){width:63%}
.report-summary-table th:nth-child(3),.report-summary-table td:nth-child(3){width:20%}
.historical-report-table{min-width:820px;table-layout:fixed;font-size:12px}
.historical-report-table th:nth-child(1),.historical-report-table td:nth-child(1){
width:8%;font-variant-numeric:tabular-nums}
.historical-report-table th:nth-child(2),.historical-report-table td:nth-child(2){width:14%}
.historical-report-table th:nth-child(3),.historical-report-table td:nth-child(3){width:22%}
.historical-report-table th:nth-child(4),.historical-report-table td:nth-child(4){width:22%}
.historical-report-table th:nth-child(5),.historical-report-table td:nth-child(5){width:34%}
.report-summary-domain th{background:#e8eef2;color:#1f4962;font-size:14px}
.report-summary-module th{background:#f3f6f8;color:#35576d;font-size:13px}
.report-summary-number{font-variant-numeric:tabular-nums;color:#536c7b}
.report-domain{margin-top:38px;scroll-margin-top:20px}
.report-domain>h2{margin:0 0 22px;padding:0 0 10px;border-bottom:2px solid #31546b;
color:#1d435b;font-size:clamp(21px,2vw,26px)}.report-module{margin:24px 0 0;scroll-margin-top:20px}
.report-module>h3{margin:0 0 16px;padding:0 0 8px;border-bottom:1px solid #cbd6de;color:#315b74;font-size:18px}
.report-test-item{margin:0 0 30px;padding:0 0 24px;border-bottom:1px solid #e0e6ea;
scroll-margin-top:20px;break-inside:auto}.report-test-item>h4{margin:0 0 14px;color:#203e53;font-size:17px}
.report-item-meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 22px;
margin:0 0 18px;padding:13px 16px;border:1px solid #d5dee5;background:#f8fafb}.report-item-meta>div{min-width:0}
.report-item-meta dt{margin:0 0 2px;color:#526f82;font-size:12px;font-weight:750}
.report-item-meta dd{margin:0;color:#344e60;white-space:pre-wrap;overflow-wrap:anywhere}
.report-test-item>h5{margin:18px 0 8px;color:#315b74;font-size:14px}
.report-detail-table{min-width:760px;table-layout:fixed;font-size:13px}
.report-detail-table th:nth-child(1),.report-detail-table td:nth-child(1){width:43%}
.report-detail-table th:nth-child(2),.report-detail-table td:nth-child(2){width:37%}
.report-detail-table th:nth-child(3),.report-detail-table td:nth-child(3){width:20%}
.report-detail-table td{white-space:pre-wrap;overflow-wrap:anywhere}
.report-detail-table td p{margin:6px 0 0}
.report-detail-table td small{display:block;margin-top:3px;color:#667b89;font-size:11px}
.report-condition-list{margin:10px 0 0}
.report-condition-list>div{margin:0 0 8px}
.report-condition-list>div:last-child{margin-bottom:0}
.report-condition-list dt{color:#315b74;font-size:11px;font-weight:750}
.report-condition-list dd{margin:2px 0 0;white-space:pre-wrap}
.report-result-status{margin:0 0 4px}
.report-item-conclusion{margin:10px 0 0;color:#526b7a;font-size:13px;font-weight:700}
.report-consistency-note{margin:7px 0 0;padding:8px 10px;border-left:3px solid #b68a42;
background:#fff9ed;color:#72541d;font-size:12px}.report-ai-section{padding-top:10px;border-top:2px solid #31546b}
.report-ai-disclaimer{color:#5d7180;font-size:12px}
.report-context{margin:18px 0 26px;padding:14px 18px;border:1px solid #d8e1e8;border-radius:10px;background:#f8fafc}
.report-context>h2{margin:0 0 8px;font-size:18px}
.report-context details>summary{color:#315b74;font-weight:700;cursor:pointer}
.report-context dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 24px;margin:14px 0 0}
.report-context dl>div{min-width:0}
.report-context dt{margin:0 0 3px;color:#627889;font-size:12px;font-weight:750}
.report-context dd{margin:0;color:#344e60;line-height:1.65;white-space:pre-wrap;overflow-wrap:anywhere}
.ai-quality-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:10px 0 14px}
.ai-quality-row>strong{color:#526b7a;font-size:13px}
.quality-badge{display:inline-flex;align-items:center;padding:5px 11px;border-radius:999px;
font-size:13px;font-weight:800}.quality-met{background:#e8f5ed;color:#246b42}
.quality-conditional{background:#fff3dc;color:#8a5b12}
.quality-not-met{background:#fdebea;color:#a4312c}
.quality-undetermined{background:#fff3dc;color:#805b1c}
.ai-overall-summary{margin:0 0 10px;color:#203e53;font-size:16px;font-weight:750;line-height:1.7}
.ai-overall-content{margin:0;color:#405a6c;line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere}
.ai-verdict-note{margin:8px 0 14px;padding:9px 12px;border-left:3px solid #b68a42;
background:#fff9ed;color:#72541d;font-size:13px;line-height:1.7}
.ai-overall-scope{margin-top:12px;padding:12px 14px;border:1px solid #d8e1e8;border-radius:7px;background:#f8fafc}
.ai-overall-scope>strong{display:block;margin-bottom:4px;color:#526b7a;font-size:12px}
.ai-overall-scope>p{margin:0;color:#405a6c;font-size:13px;line-height:1.7}
.ai-execution-table-wrap{width:100%;min-width:0;overflow-x:auto;border:1px solid #d8e1e8;
border-radius:6px;background:#fff}
.ai-execution-summary-table{width:100%;min-width:720px;border-collapse:collapse;table-layout:fixed;font-size:12px}
.ai-execution-summary-table th,.ai-execution-summary-table td{padding:9px 11px;
border:1px solid #d8e1e8;color:#405a6c;text-align:center;overflow-wrap:anywhere}
.ai-execution-summary-table thead th{background:#eaf0f4;color:#29485d;font-weight:750}
.ai-execution-summary-table tbody th{text-align:left;background:#f8fafb}
.ai-execution-summary-table .ai-execution-total th,.ai-execution-summary-table .ai-execution-total td{
background:#edf3f6;font-weight:750}
@media(max-width:700px){.report-context dl{grid-template-columns:minmax(0,1fr)}}
.report-appendix-block{margin:18px 0}
.report-appendix-block h3{color:#315b74}
.report-condition-list dd,.report-item-meta dd{line-height:1.65}
@media(max-width:900px){
  body{padding:14px 10px 36px}
  .report-document{padding:24px 20px}
  .report-item-meta{grid-template-columns:minmax(0,1fr)}
  .report-summary-table th:nth-child(1),.report-summary-table td:nth-child(1){width:22%}
  .report-summary-table th:nth-child(2),.report-summary-table td:nth-child(2){width:54%}
  .report-summary-table th:nth-child(3),.report-summary-table td:nth-child(3){width:24%}
}
@media(max-width:600px){
  body{padding:0}
  .report-document{padding:22px 14px;border:0}
  .report-meta{display:grid;grid-template-columns:minmax(0,1fr)}
  .report-summary-table th,.report-summary-table td{padding:8px 7px;font-size:12px}
  .report-detail-table{min-width:680px}
  .toc{position:sticky;top:0;float:right;margin:8px 8px 0 0}
}
@media print{
  body{padding:0;background:#fff}
  .report-document{max-width:none;padding:0;border:0;box-shadow:none}
  .toc{display:none}
  .report-domain,.report-module,.report-test-item{break-inside:auto}
  .report-item-meta,.report-detail-table,.report-summary-table{break-inside:avoid}
}
"""


def render_html(report: FactReport) -> str:
    data = report.snapshot
    basic = data["basic_information"]
    sections = _report_sections(data)
    profile_lines = _profile_lines(basic.get("product_profile"))
    source_files = list(
        dict.fromkeys(
            str(record.get("source_filename") or "").strip()
            for module in data.get("modules", [])
            for record in module.get("records", [])
            if str(record.get("source_filename") or "").strip()
        )
    )
    project_context_rows = []
    for label, key in (
        ("项目说明", "project_description"),
        ("版本名称", "product_version_name"),
        ("版本说明 / 本阶段计划", "product_version_description"),
        ("版本补充说明", "version_ai_context"),
    ):
        value = str(basic.get(key) or "").strip()
        if value:
            project_context_rows.append(f"<div><dt>{_escape(label)}</dt><dd>{_escape(value)}</dd></div>")
    project_context_rows.extend(f"<div><dt>产品画像</dt><dd>{_escape(line)}</dd></div>" for line in profile_lines)
    if source_files:
        files_text = "、".join(source_files[:10])
        if len(source_files) > 10:
            files_text += f"等 {len(source_files)} 个文件"
        project_context_rows.append(f"<div><dt>测试用例来源文件</dt><dd>{_escape(files_text)}</dd></div>")
    attachments = list(
        dict.fromkeys(
            str(item.filename or "").strip()
            for item in report.attachment_summary.attachments
            if str(item.filename or "").strip()
        )
    )
    if attachments:
        attachment_items = "、".join(attachments)
        project_context_rows.append(f"<div><dt>报告附件</dt><dd>{_escape(attachment_items)}</dd></div>")
    project_context_html = (
        "<section class='report-section report-context' id='project-context'>"
        "<h2>项目与版本背景</h2><details><summary>查看项目说明、版本信息及来源资料</summary>"
        "<dl>" + "".join(project_context_rows) + "</dl></details></section>"
        if project_context_rows
        else ""
    )
    historical_reports = data.get("historical_reports", [])
    historical_rows = []
    for source in historical_reports:
        statistics = source.get("statistics_snapshot")
        statistics = statistics if isinstance(statistics, dict) else {}
        pass_rate = statistics.get("pass_rate")
        pass_rate = pass_rate if isinstance(pass_rate, dict) else {}
        overall = pass_rate.get("overall")
        historical_rows.append(
            "<tr>"
            f"<td>#{_escape(source.get('report_id'))}</td>"
            f"<td>{_escape(source.get('product_version') or '未记录')}</td>"
            f"<td>{_escape(source.get('test_group') or '未记录')}</td>"
            f"<td>{_escape(_format_datetime(source.get('generated_at')) or '未记录')}</td>"
            f"<td>{_escape(_rate_text(overall))}</td>"
            "</tr>"
        )
    historical_report_html = (
        "<section class='report-section' id='historical-reports'>"
        "<h2>历史报告对照</h2>"
        "<p class='muted'>历史报告数据按各自冻结快照独立展示，不计入当前版本的测试总数、通过率及结论。</p>"
        "<div class='report-table-wrap'><table class='historical-report-table'>"
        "<thead><tr><th>报告</th><th>版本</th><th>测试组</th><th>生成时间</th><th>独立通过率</th></tr></thead>"
        "<tbody>" + "".join(historical_rows) + "</tbody></table></div></section>"
        if historical_rows
        else ""
    )
    toc_domains = "".join(
        f"<li><a href='#domain-{_escape(domain.get('key', 'unknown'))}'>"
        f"{_escape(domain.get('numeral', ''))}、{_escape(domain.get('name', ''))}</a></li>"
        for domain in sections
    )
    toc_context = "<li><a href='#project-context'>项目与版本背景</a></li>" if project_context_html else ""
    toc_historical = "<li><a href='#historical-reports'>历史报告对照</a></li>" if historical_report_html else ""
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_escape(basic.get("project_name", ""))} · {_escape(basic.get("product_name", ""))} 最终测试报告</title>
<style>{STYLE}</style></head>
<body>
<details class="toc"><summary>报告目录</summary><ol>
<li><a href="#overview">测试项目总览</a></li>{toc_context}{toc_domains}{toc_historical}
<li><a href="#ai">AI 测试分析</a></li>
</ol></details>
<main class="report-document">
<header class="report-header">
<p class="report-kicker">ORIGIN FOUNDRY · TEST REPORT</p>
<h1>{_escape(basic.get("project_name", ""))} · {_escape(basic.get("product_name", ""))} 最终测试报告</h1>
<div class="report-meta">
<span>产品版本：{_escape(basic.get("product_version", "未记录"))}</span>
<span>测试平台：{_escape(profile_lines[0].replace("测试平台：", "") if profile_lines else "未记录")}</span>
<span>测试组：{_escape(basic.get("test_group", "未记录"))}</span>
<span>数据来源：{_escape(basic.get("contains", "未记录"))}</span>
<span>报告生成时间：{_escape(_format_datetime(basic.get("generated_at")) or "未记录")}</span>
</div>
</header>
{project_context_html}
<section class="report-section" id="overview">
<h2>测试项目总览</h2>
<div class="report-table-wrap"><table class="report-summary-table">
<thead><tr><th>编号</th><th>项目名称</th><th>是否通过</th></tr></thead>
<tbody>{_render_report_overview(sections)}</tbody>
</table></div>
</section>
{_render_report_domains(sections)}
{historical_report_html}
<section class="report-section report-ai-section" id="ai">
<h2>AI 测试分析</h2>
<p class="report-ai-disclaimer">本节为独立分析内容；测试事实、执行状态及测试结论以本报告记录为准。</p>
{_render_ai(report)}
</section>

</main></body></html>"""
