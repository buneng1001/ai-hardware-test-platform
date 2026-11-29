"""报告 AI 专业分析契约；模型只生成一次分析，旧接口由程序派生。"""

import json
from collections import Counter
from copy import deepcopy

from app.fact_report_models import (
    ProfessionalReportAnalysisOutput,
    ReportAnalysisItem,
    ReportAnalysisOutput,
    ReportOverallEvaluation,
    ReportStageRecommendation,
)
from app.testing_analysis_knowledge import TEST_ANALYSIS_KNOWLEDGE

REPORT_PROMPT_VERSION = "report-analysis-v9-structured-overall-evaluation"
BATCH_PROMPT_VERSION = "report-analysis-batch-v9-structured-overall-evaluation"
REPAIR_PROMPT_VERSION = "report-analysis-repair-v9-structured-overall-evaluation"
OUTPUT_FIELDS = [
    "stage_recommendation",
    "verified_strengths",
    "test_directions",
    "regression_recommendations",
]
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
DIMENSION_LABELS = {
    "functional": "功能完整性",
    "performance": "性能效率",
    "integration": "功能关联与集成",
    "compatibility": "兼容性",
    "interaction": "交互与易用性",
    "reliability": "可靠性与恢复",
    "security": "信息安全",
    "maintainability": "可维护性",
    "flexibility": "灵活性",
    "safety": "运行安全",
    "environment": "环境适应性",
    "data_quality": "数据质量",
}


def report_system_prompt(*, batch: bool = False, repair: bool = False) -> str:
    scope = (
        "以本批事实为依据，结合全局项目画像和用例目录；其他批次不能假定已验证。"
        if batch
        else "分析本次选定报告事实及相关项目上下文。"
    )
    if repair:
        scope += "这是一次结构修复：按校验错误重新生成完整对象，不回显修复指令。"
    schema = json.dumps(ProfessionalReportAnalysisOutput.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
    return (
        "【角色与职责】你是资深软硬件、嵌入式、Web、移动应用及系统集成测试工程师和测试负责人。"
        "你的任务是评价本轮测试取得的成果、质量风险、证据充分性和后续验证重点；不编写测试步骤或详细用例。"
        + scope
        + "【被测对象动态适配】读取 product_profile.platform：none 表示纯硬件，web 表示网页/后台，app 表示手机 App，"
        "hardware_software 表示硬件与配套软件。不得把硬件测试结构直接套用到 Web 或 App。"
        "硬件+软件项目中，不得预设配套软件一定是 Web 或 App；"
        "只有项目说明、用例名称和测试记录明确支持时才识别具体软件形态。"
        "根据本次实际选定记录确定本轮覆盖的对象：没有对应记录的对象或能力，不得为了补齐模板而新增测试结论。"
        "硬件关注设备功能、传感器/执行器、通信接口、功耗温度、环境适应和固件恢复；"
        "Web 关注业务流程、页面交互、接口与数据一致性、浏览器兼容、性能和安全；"
        "App 关注业务流程、系统/机型兼容、安装升级、权限、应用生命周期、后台运行、网络切换和数据安全；"
        "软硬件联动只在记录支持时分析连接、控制、状态同步、数据链路和端到端流程。"
        "【项目资料与分类】project_context 包含项目说明、产品版本说明及版本补充信息，"
        "是理解范围的上下文，不是执行结果证据。"
        "优先使用实际传入的项目说明、产品版本说明、版本补充说明和已导入测试用例；不要要求用户重复上传已有资料。"
        "若需求文档、开发计划或技术文件全文未出现在 project_context 或 selected records 中，不得假定已经读取。"
        "source_catalog 只提供当前版本用例目录摘要和来源文件名，不代表原文件全文已提供。"
        "selected records 中的前置条件、输入条件和预期结果用于理解本轮测试要求；"
        "source_catalog 包含当前版本用例目录和来源文件名称。"
        "文件名用于追溯，不能据此认定测试已执行；source_catalog 仅说明有哪些用例定义，"
        "不是测试结果，目录样例不是完整清单。"
        "如果项目资料或测试标准缺失，明确指出缺口，不得自行补全验收标准。目录未纳入本报告不代表未执行或失败，不能断言整个项目从未测试。"
        "报告分类优先沿用来源用例的模块和测试项目名称，最多三层，不得自行扩展成大量细分类。"
        "【事实与证据】通过仅说明已选记录满足预期；data_driven_simulation 是模拟，不代表实机通过。"
        "历史报告仅作独立对照，不合并统计。测试事实必须来自本轮记录；项目说明和技术资料只能解释背景，不能替代执行证据。"
        "自动化与人工不一致时保留双方事实，不擅自选择一方作为真值。区分已观察事实、分析推断和待验证风险。"
        "【分析决策】先核对本轮范围、执行方式和证据强度，再评价已验证成果、关键问题、跨模块关系和覆盖缺口。"
        "跨模块关联只有在至少两个不同模块的证据支持共同原因、上下游依赖、状态/时序或数据链路关系时才提出；"
        "尽量引用至少两个不同模块的 module:N 或 record:N:M，证据不足时明确说明未发现可确认的跨模块关联，不得强行拼接。"
        "根据产品实际组成及业务关系推导潜在风险；未知关系写为条件或待确认，不编造缺陷、指标或阈值。"
        "【批次输出与最终总体评价】stage_recommendation 是兼容性必填字段，"
        "最终总体评价由程序在汇总全部批次的事实记录后生成；"
        "批次分析时只依据本批事实，不得假定其他批次已验证。"
        "stage_recommendation.suggestion 只用一句话概括本批已见证据的局部状态，content 最多用一句话说明本批依据；"
        "content 不重复记录总数及通过、失败、阻塞、未执行数量，这些确定性统计由报告表格呈现；只说明执行方式和证据边界。"
        "不得在单批输出中总结整个项目、代替最终质量门禁或宣称可以放行。"
        "最终输出会由程序生成质量状态及总体评价分区；模型应把输出重点放在有证据支撑的 "
        "verified_strengths、test_directions 和 regression_recommendations。"
        "禁止使用“多批次分析”“综合各批次证据”“优先处理高优先级测试方向”等没有测试结论的套话。"
        "没有明确验收标准时，只评价本报告选定范围，不得宣称整个产品达到标准质量或可以放行。"
        "verified_strengths 只列出本轮确实通过且有记录支撑的成果，每项必须引用通过记录；没有可确认成果时返回空数组。"
        "质量状态由程序依据事实记录计算，不要在模型文本中自行设定质量门禁。"
        "【测试方向】test_directions 按 high/medium/low 优先级排列，title 为短标题，dimension 从枚举选取；"
        "coverage_gap 写已知覆盖缺口，risk 写潜在影响，direction 写测试方向而非操作步骤。"
        "同一方向合并缺口、风险、建议，短而具体，避免重复；重要内容优先。"
        "已知模拟局限或覆盖缺口时不得返回空方向；不要为填满分类制造风险。"
        "regression_recommendations 独立保留，只针对已有验证对象及变更影响；缺少变更信息时给条件式回归建议，"
        "确实不能判断可返回空数组并说明无法定位的原因；新增测试覆盖不混作回归。"
        "每条可展开的回归建议应尽量引用具体 module:N 或 record:N:M；若确实无法定位到具体模块/记录，"
        "不得只用 stage_progress 作为唯一证据来伪装成模块级回归建议，应返回空数组并说明原因。"
        "【面向人的表达】正文必须使用自然语言，直接写真实模块名称、测试项目名称、风险和建议动作；"
        "不得在正文出现 module:N、record:N:M、"
        "stage_progress、scope_overview、source_catalog 等内部标识、字段名或数组索引。"
        "内部证据标识只能放入 evidence_refs，不得复制到 title、content、coverage_gap、risk 或 direction。"
        "避免堆砌参数名、字段名和用例编号；只有对理解测试结果必不可少的真实测量值才保留。"
        "【证据与格式】每项 evidence_refs 使用 allowed_evidence_refs 中的真实标识；引用是推断依据，不意味着风险已发生。"
        "scope_overview、execution_context、product_profile、project_context、version_ai_context、"
        "source_catalog 对应范围、执行方式、画像、项目上下文、版本说明和目录。"
        "module:N、record:N:M、cross_issue:N、history_report:N 对应事实。"
        "【专业知识框架】" + TEST_ANALYSIS_KNOWLEDGE + "只选择与当前被测对象和证据相关的知识维度，不机械输出全部分类。"
        "只返回完整 JSON 对象，四个顶层字段均必填；不输出 Markdown、解释、外层包装或思考过程。"
        "输出契约 JSON Schema：" + schema
    )


def professional_to_stored(output: ProfessionalReportAnalysisOutput) -> ReportAnalysisOutput:
    """同一分析方向派生旧接口字段，避免模型生成重复内容。"""
    directions = sorted(output.test_directions, key=lambda item: PRIORITY_ORDER[item.priority])
    return ReportAnalysisOutput(
        stage_recommendation=output.stage_recommendation,
        verified_strengths=output.verified_strengths,
        test_directions=directions,
        risks=[
            ReportAnalysisItem(content=f"{item.title}：{item.risk}", evidence_refs=item.evidence_refs)
            for item in directions[:20]
        ],
        additional_verifications=[
            ReportAnalysisItem(content=f"{item.title}：{item.direction}", evidence_refs=item.evidence_refs)
            for item in directions[:20]
        ],
        regression_recommendations=output.regression_recommendations,
    )


def evidence_payload(data: dict[str, object], refs: set[str]) -> dict[str, object]:
    """引用白名单与事实来自同一个快照/批次，不包含密钥和原始日志。"""
    return {**data, "allowed_evidence_refs": sorted(refs)}


def missing_simulation_analysis(output: ReportAnalysisOutput, data: dict[str, object]) -> bool:
    """纯模拟报告的已知验证局限不能被空风险和空补测掩盖。"""
    context = data.get("execution_context")
    if not isinstance(context, dict):
        return False
    execution = context.get("automation_execution")
    if not isinstance(execution, dict) or execution.get("execution_mode") != "data_driven_simulation":
        return False
    if context.get("manual_batches"):
        return False
    return not output.risks or not output.additional_verifications


def normalize_report_output(raw: dict[str, object]) -> dict[str, object]:
    """仅映射明确的等价文本字段；不补造证据、建议或空白内容。"""
    result = deepcopy(raw)
    for field in [*OUTPUT_FIELDS, "risks", "additional_verifications"]:
        value = result.get(field)
        items = [value] if field == "stage_recommendation" else value
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            if "content" not in item:
                aliases = [
                    item[k]
                    for k in ("description", "detail", "text")
                    if isinstance(item.get(k), str) and item[k].strip()
                ]
                if len(set(aliases)) == 1:
                    item["content"] = aliases[0]
            if "evidence_refs" in item and isinstance(item["evidence_refs"], str):
                item["evidence_refs"] = [item["evidence_refs"]]
    return result


def synthesize_overall_evaluation(
    output: ReportAnalysisOutput,
    data: dict[str, object],
) -> ReportAnalysisOutput:
    """Build a factual verdict and separately structured, evidence-backed evaluation sections."""
    modules = data.get("modules")
    modules = modules if isinstance(modules, list) else []
    records = [
        record
        for module in modules
        if isinstance(module, dict)
        for record in (module.get("records") if isinstance(module.get("records"), list) else [])
        if isinstance(record, dict)
    ]
    counts = Counter(str(record.get("status") or "unknown") for record in records)
    execution_context = data.get("execution_context")
    execution_context = execution_context if isinstance(execution_context, dict) else {}
    automation = execution_context.get("automation_execution")
    automation = automation if isinstance(automation, dict) else {}
    simulation_mode = automation.get("execution_mode") == "data_driven_simulation"
    project_context = data.get("project_context")
    project_context = project_context if isinstance(project_context, dict) else {}
    product_name = str(project_context.get("product_name") or "").strip()
    project_name = str(project_context.get("project_name") or "").strip()
    product_version = str(project_context.get("product_version") or "").strip()
    subject = (product_name or project_name)[:60]
    subject_label = f"{subject}（版本 {product_version[:30]}）" if subject and product_version else subject
    subject_prefix = f"{subject_label}：" if subject_label else ""

    def item_key(record: dict[str, object]) -> tuple[str, str, str]:
        return (
            str(record.get("module") or ""),
            str(record.get("case_number") or record.get("title") or ""),
            str(record.get("test_item") or ""),
        )

    def unique_records(items: list[dict[str, object]]) -> list[dict[str, object]]:
        unique: dict[tuple[str, str, str], dict[str, object]] = {}
        for record in items:
            key = item_key(record)
            if any(key):
                unique.setdefault(key, record)
            else:
                unique.setdefault(("", "", str(record.get("ref") or id(record))), record)
        return list(unique.values())

    def summary_item(
        label: str,
        items: list[dict[str, object]],
        explanation: str,
    ) -> ReportAnalysisItem | None:
        refs = list(
            dict.fromkeys(
                str(record.get("ref") or "").strip() for record in items if str(record.get("ref") or "").strip()
            )
        )[:20]
        if not refs:
            return None
        unique = unique_records(items)
        module_names = list(
            dict.fromkeys(str(record.get("module") or record.get("title") or "未分类").strip() for record in unique)
        )
        module_text = "、".join(module_names[:4]) or "相关测试项"
        if len(module_names) > 4:
            module_text += "等模块"
        content = f"{label}：{module_text}共 {len(unique)} 项。{explanation}"
        return ReportAnalysisItem(content=content[:1000], evidence_refs=refs)

    real_failures = [
        record
        for record in records
        if record.get("status") == "failed" and not (simulation_mode and record.get("source") == "自动化")
    ]
    simulated_records = [record for record in records if simulation_mode and record.get("source") == "自动化"]
    simulated_failures = [record for record in simulated_records if record.get("status") == "failed"]
    manual_case_numbers = {str(record.get("case_number") or "") for record in records if record.get("source") == "人工"}
    uncovered_simulation_records = [
        record
        for record in simulated_records
        if not str(record.get("case_number") or "") or str(record.get("case_number") or "") not in manual_case_numbers
    ]
    inconsistent_records = [record for record in records if str(record.get("result_consistency") or "").strip()]
    inconsistent_item_keys = {item_key(record) for record in inconsistent_records}
    inconsistent_item_count = len(inconsistent_item_keys)
    confirmed_failures = [record for record in real_failures if item_key(record) not in inconsistent_item_keys]
    conflicting_failures = [record for record in real_failures if item_key(record) in inconsistent_item_keys]
    blocked_records = [record for record in records if record.get("status") == "blocked"]
    not_executed_records = [record for record in records if record.get("status") == "not_executed"]
    unknown_records = [
        record
        for record in records
        if str(record.get("status") or "") not in {"passed", "failed", "blocked", "not_executed"}
    ]
    total = len(records)
    passed = counts["passed"]
    failed = counts["failed"]
    blocked = counts["blocked"]
    not_executed = counts["not_executed"]

    if confirmed_failures:
        quality_status = "not_met"
        suggestion = (
            f"{subject_prefix}本轮选定范围存在 {len(unique_records(confirmed_failures))} 项已确认的实际执行不通过记录，"
            "本轮测试要求尚未达成。"
        )
    elif (
        not records
        or real_failures
        or simulated_failures
        or uncovered_simulation_records
        or blocked
        or not_executed
        or inconsistent_item_count
        or unknown_records
    ):
        quality_status = "undetermined"
        reasons = []
        if real_failures:
            reasons.append(f"{len(unique_records(real_failures))} 项失败记录存在来源结果冲突")
        if simulated_failures or uncovered_simulation_records:
            reasons.append("模拟执行结果尚未由实机或人工记录核实")
        if blocked:
            reasons.append(f"{blocked} 项阻塞")
        if not_executed:
            reasons.append(f"{not_executed} 项未执行")
        if inconsistent_item_count:
            reasons.append(f"{inconsistent_item_count} 项自动化与人工结果不一致")
        if unknown_records:
            reasons.append(f"{len(unknown_records)} 项状态无法识别")
        if not records:
            reasons.append("没有有效执行记录")
        reason_text = "、".join(reasons) or "证据尚未闭环"
        suggestion = f"{subject_prefix}本轮存在{reason_text}，现有证据暂不足以判定产品质量是否达标。"
    else:
        quality_status = "met"
        suggestion = (
            f"{subject_prefix}本轮选定范围内的 {total} 项有效执行记录全部通过；"
            "该结论不外推至未纳入本报告的其他产品能力。"
        )

    positive_refs = {
        str(record.get("ref"))
        for record in records
        if record.get("status") == "passed"
        and not (simulation_mode and record.get("source") == "自动化")
        and record.get("ref")
    }
    strengths = [
        item
        for item in output.verified_strengths
        if item.evidence_refs and set(item.evidence_refs).issubset(positive_refs)
    ]
    if not strengths:
        for module in modules:
            if not isinstance(module, dict):
                continue
            module_records = module.get("records")
            if not isinstance(module_records, list):
                continue
            passed_records = [
                record
                for record in module_records
                if isinstance(record, dict) and record.get("status") == "passed" and record.get("ref") in positive_refs
            ]
            if not passed_records:
                continue
            module_name = str(module.get("name") or "未命名模块")
            all_records_passed = bool(module_records) and len(passed_records) == len(module_records)
            content = (
                f"{module_name}：本轮纳入的 {len(passed_records)} 项测试记录全部通过。"
                if all_records_passed
                else f"{module_name}：本轮有 {len(passed_records)} 项测试记录通过。"
            )
            strengths.append(
                ReportAnalysisItem(
                    content=content,
                    evidence_refs=[str(record["ref"]) for record in passed_records[:20]],
                )
            )
            if len(strengths) >= 5:
                break

    directions = sorted(
        output.test_directions or [],
        key=lambda item: PRIORITY_ORDER.get(item.priority, 9),
    )
    main_issues: list[ReportAnalysisItem] = []
    for item in (
        summary_item("已确认实际执行不通过", confirmed_failures, "该结果来自非模拟执行记录。"),
        summary_item("自动化与人工结果不一致", inconsistent_records, "双方记录均予保留，尚不能直接认定为产品缺陷。"),
        summary_item(
            "自动化模拟结果待核查",
            unique_records([*simulated_failures, *uncovered_simulation_records]),
            "模拟结果不能单独作为实机质量结论，应核对判定口径并补充实机或人工对照。",
        ),
        summary_item("测试阻塞", blocked_records, "需先解除阻塞条件，再完成对应验证。"),
        summary_item("尚未执行", not_executed_records, "这些记录不能计入已验证成果，应补齐必要执行。"),
        summary_item("执行状态不明确", unknown_records, "需核对记录状态和原始执行结果。"),
    ):
        if item is not None:
            main_issues.append(item)

    for item in directions[:5]:
        gap = item.coverage_gap.strip()
        if not gap or gap in {"无", "暂无", "无明显缺口", "未发现明显缺口"}:
            continue
        main_issues.append(
            ReportAnalysisItem(
                content=f"{item.title}：{gap}",
                evidence_refs=item.evidence_refs,
            )
        )

    quality_risks = [
        ReportAnalysisItem(
            content=f"{item.title}：{item.risk.strip()}",
            evidence_refs=item.evidence_refs,
        )
        for item in directions[:5]
        if item.risk.strip()
    ]
    unresolved_records = unique_records(
        [
            *real_failures,
            *simulated_failures,
            *uncovered_simulation_records,
            *blocked_records,
            *not_executed_records,
            *inconsistent_records,
            *unknown_records,
        ]
    )
    if not quality_risks and unresolved_records:
        evidence_risk = summary_item(
            "验证证据风险",
            unresolved_records,
            "当前记录尚未形成足以确认相关能力满足要求的完整证据链；这不等同于已确认产品缺陷。",
        )
        if evidence_risk is not None:
            quality_risks.append(evidence_risk)

    next_steps: list[ReportAnalysisItem] = []
    for item in directions[:5]:
        direction = item.direction.strip()
        if direction:
            next_steps.append(
                ReportAnalysisItem(
                    content=f"{item.title}：{direction}",
                    evidence_refs=item.evidence_refs,
                )
            )
    fact_steps = [
        (
            bool(simulated_failures or uncovered_simulation_records),
            "先核对模拟数据、检查项映射和判定口径，再通过实机或人工记录确认失败是否复现。",
            [*simulated_failures, *uncovered_simulation_records],
        ),
        (
            bool(conflicting_failures or inconsistent_records),
            "逐项核对自动化与人工的测试条件、原始结果和判定标准，明确差异来源。",
            [*conflicting_failures, *inconsistent_records],
        ),
        (bool(blocked_records), "解除阻塞条件后重新执行对应测试项。", blocked_records),
        (bool(not_executed_records), "补齐尚未执行的人工测试项，优先覆盖关键能力。", not_executed_records),
        (bool(confirmed_failures), "针对已确认不通过项完成原因定位、修复及回归验证。", confirmed_failures),
    ]
    seen_steps = {item.content for item in next_steps}
    for needed, content, source_records in fact_steps:
        refs = list(
            dict.fromkeys(
                str(record.get("ref") or "").strip()
                for record in source_records
                if str(record.get("ref") or "").strip()
            )
        )[:20]
        if needed and refs and content not in seen_steps:
            next_steps.append(ReportAnalysisItem(content=content, evidence_refs=refs))
            seen_steps.add(content)

    overall_evaluation = ReportOverallEvaluation(
        main_issues=main_issues[:12],
        quality_risks=quality_risks[:12],
        next_steps=next_steps[:12],
    )
    scope_summary = []
    if subject_label:
        scope_summary.append(f"评估对象：{subject_label}。")
    scope_summary.append(
        f"本轮纳入报告的执行记录共 {total} 项：通过 {passed} 项、失败 {failed} 项、"
        f"阻塞 {blocked} 项、未执行 {not_executed} 项。"
    )
    if simulation_mode and simulated_records:
        scope_summary.append("自动化记录包含模拟执行，不能单独作为实机通过依据。")

    evidence_refs = list(
        dict.fromkeys(
            [
                *output.stage_recommendation.evidence_refs,
                *(ref for item in strengths for ref in item.evidence_refs),
                *(ref for item in directions[:3] for ref in item.evidence_refs),
            ]
        )
    )[:20] or ["stage_progress"]

    return output.model_copy(
        update={
            "stage_recommendation": ReportStageRecommendation(
                suggestion=suggestion[:300],
                content="".join(scope_summary)[:1000],
                evidence_refs=evidence_refs,
            ),
            "verified_strengths": strengths[:5],
            "quality_status": quality_status,
            "overall_evaluation": overall_evaluation,
        }
    )
