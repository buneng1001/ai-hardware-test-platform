"""T15: inherit report-level regression recommendations and verify only relevant evidence."""

import hashlib
import json
import re
import sqlite3
import time
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from app.ai_batching import batch_config, preflight_budget
from app.ai_checkpoint_resume import completed_units, resume_source, save_plan, save_unit
from app.ai_config import get_selected_snapshot, save_request_logs
from app.ai_invocation import (
    AiInvocationCancelled,
    begin_invocation,
    finish_invocation_in_transaction,
    get_active_invocation,
    request_invocation_cancel,
)
from app.automation_case_history import record_automation_case_history
from app.automation_case_validation import validation_message
from app.automation_test_case_models import AutomationTestCase
from app.database import open_database
from app.fact_report_models import RegressionAuxiliarySelection
from app.fact_reports import _historical_candidates, _valid_report_snapshot
from app.regression_test_group import group_failure_payload, write_application_failure
from app.report_analysis import latest_analysis
from app.report_analysis_inputs import analysis_input
from app.settings import configured_api_key, current_settings, get_provider_adapter
from app.siliconflow import ModelErrorKind, SiliconFlowError

router = APIRouter(tags=["intelligent regression"])
REPORT_ROUTE = "/api/fact-reports/{report_id}/intelligent-regression"
PROMPT_VERSION = "intelligent-regression-v13-failure-diagnosis"
RECOMMENDATION_REVIEW_VERSION = "intelligent-regression-recommendation-review-v2-failure-diagnosis"
DETAIL_PROMPT_VERSION = "intelligent-regression-detail-v4-human-readable"
DETAIL_BATCH_LAYOUT_VERSION = "detail-64-targets-output-40k-v1"
DETAIL_TARGETS_PER_BATCH = 64
DETAIL_FALLBACK_TARGETS_PER_BATCH = 32
DETAIL_OUTPUT_RESERVE_TOKENS = 40960
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
DetailShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
DetailText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
DetailSteps = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1600)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EvidenceRef(StrictModel):
    report_id: int = Field(gt=0)
    evidence_ref: ShortText


class Explanation(StrictModel):
    content: Text
    evidence_refs: list[EvidenceRef] = Field(min_length=1, max_length=30)


class Candidate(StrictModel):
    title: ShortText
    case_type: Literal["manual", "automation"]
    test_type: Literal["回归测试"] = "回归测试"
    module: ShortText
    priority: Literal["high", "medium", "low"]
    test_item: ShortText
    reason: ShortText
    preconditions: Text
    input: Text
    steps: Text
    expected_result: Text
    sources: list[EvidenceRef] = Field(min_length=1, max_length=20)
    completion_status: Literal["ready", "needs_details"] = "ready"


class RegressionExistingCaseDraft(StrictModel):
    module: ShortText
    case_number: ShortText
    record_ref: ShortText | None = None
    priority: Literal["high", "medium", "low"]
    reason: ShortText
    evidence_refs: list[EvidenceRef] = Field(min_length=1, max_length=30)
    source_recommendation_ids: list[ShortText] = Field(default_factory=list, max_length=20)


class RegressionNewCaseTarget(StrictModel):
    module: ShortText
    title: ShortText
    test_item: ShortText
    priority: Literal["high", "medium", "low"]
    reason: ShortText
    coverage_gap: ShortText
    evidence_refs: list[EvidenceRef] = Field(min_length=1, max_length=20)


class RegressionRecommendationReviewOutput(StrictModel):
    assessment: Literal["aligned", "adjusted", "insufficient_evidence"]
    assessment_note: ShortText
    existing_case_recommendations: list[RegressionExistingCaseDraft] = Field(max_length=100)
    new_case_targets: list[RegressionNewCaseTarget] = Field(max_length=30)
    review_notes: list[Explanation] = Field(max_length=20)


class RegressionAnalysisSections(StrictModel):
    regression_necessity: Explanation
    impact_analysis: Explanation
    execution_strategy: Explanation
    execution_readiness: Explanation


class RegressionDetailCandidate(Candidate):
    target_id: DetailShortText
    title: DetailShortText
    module: DetailShortText
    test_item: DetailShortText
    reason: DetailText
    preconditions: DetailText
    input: DetailText
    steps: DetailSteps
    expected_result: DetailText
    sources: list[EvidenceRef] = Field(min_length=1, max_length=20)


class RegressionDeferredTarget(StrictModel):
    target_id: DetailShortText
    reason: DetailText
    evidence_refs: list[EvidenceRef] = Field(min_length=1, max_length=20)


class RegressionDetailOutput(StrictModel):
    candidates: list[RegressionDetailCandidate] = Field(max_length=100)
    deferred_targets: list[RegressionDeferredTarget] = Field(max_length=100)


class SourceFinding(EvidenceRef):
    product_version: str
    finding: str


class RegressionApplicationSummary(BaseModel):
    target_product_version_id: int
    target_product_version: str
    source_test_case_id: int
    case_number: str
    applied_at: str
    automation_test_case_id: int | None = None
    automation_case_number: str | None = None
    validation_status: Literal["unvalidated", "passed", "failed"] | None = None
    validation_message: str = ""
    manual_review_status: Literal["pending", "confirmed"] | None = None
    manual_reviewed_at: str | None = None
    manual_review_source: str = ""
    target_test_group_id: int | None = None
    test_group_status: Literal["added", "pending_validation", "failed"] | None = None


class RegressionApplicationFailure(BaseModel):
    kind: Literal["existing", "new"]
    id: int
    target_product_version_id: int
    target_product_version: str
    failure_stage: str
    message: str
    source_record_created: bool
    next_step: str
    automation_record_created: bool | None = None
    failed_at: str
    target_test_group_id: int | None = None
    source_test_case_id: int | None = None
    automation_test_case_id: int | None = None


class RegressionManualApplyItem(StrictModel):
    kind: Literal["existing", "new"]
    id: int = Field(gt=0)


class RegressionManualApplyCommand(StrictModel):
    target_product_version_id: int = Field(gt=0)
    software_version: str | None = Field(default=None, max_length=120)
    items: list[RegressionManualApplyItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_items(self):
        keys = [(item.kind, item.id) for item in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("同一条回归建议不能在一次请求中重复提交")
        return self


class RegressionAutomationApplyCommand(StrictModel):
    target_product_version_id: int = Field(gt=0)
    software_version: str | None = Field(default=None, max_length=120)
    items: list[RegressionManualApplyItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_items(self):
        keys = [(item.kind, item.id) for item in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("同一条回归建议不能在一次请求中重复提交")
        return self


class RegressionTestGroupApplyCommand(StrictModel):
    test_group_id: int = Field(gt=0)
    software_version: str | None = Field(default=None, max_length=120)
    manual_items: list[RegressionManualApplyItem] = Field(default_factory=list, max_length=100)
    automation_items: list[RegressionManualApplyItem] = Field(default_factory=list, max_length=100)
    automation_action: Literal["add", "defer"] = "defer"

    @model_validator(mode="after")
    def validate_selection(self):
        if not self.manual_items and not self.automation_items:
            raise ValueError("至少选择一条人工或自动化回归建议")
        keys = [(item.kind, item.id) for item in [*self.manual_items, *self.automation_items]]
        if len(keys) != len(set(keys)):
            raise ValueError("同一条回归建议不能在一次请求中重复提交")
        if self.automation_action == "add" and not self.automation_items:
            raise ValueError("没有选择自动化建议，无需授权加入")
        return self


class RegressionCandidate(Candidate):
    id: int
    risk_level: Literal["high", "medium", "low"] | None = None
    source_findings: list[SourceFinding]
    application: RegressionApplicationSummary | None = None
    application_failure: RegressionApplicationFailure | None = None


class RegressionExistingCase(BaseModel):
    id: int
    case_number: str
    record_ref: str | None = None
    title: str
    module: str
    source: str
    status: str
    priority: Literal["high", "medium", "low"]
    case_type: Literal["manual", "automation"] | None = None
    test_type: str = ""
    test_item: str = ""
    preconditions: str = ""
    input: str = ""
    steps: str = ""
    expected_result: str = ""
    risk_level: Literal["high", "medium", "low"] | None = None
    reason: str
    sources: list[EvidenceRef]
    source_findings: list[SourceFinding]
    source_recommendation_ids: list[str] = Field(default_factory=list)
    application: RegressionApplicationSummary | None = None
    application_failure: RegressionApplicationFailure | None = None


class RegressionInheritedRecommendation(BaseModel):
    source_id: str
    content: str
    status: Literal["inherited", "condition_pending", "adjusted", "review_required"]
    assessment_note: str
    evidence_refs: list[str]
    related_case_numbers: list[str] = Field(default_factory=list)
    source_findings: list[SourceFinding] = Field(default_factory=list)


class RegressionReviewNote(BaseModel):
    content: str
    source_findings: list[SourceFinding]


class RegressionDeferredTargetResult(BaseModel):
    module: str
    title: str
    reason: str
    source_findings: list[SourceFinding]


class RegressionResult(BaseModel):
    schema_version: int = 3
    generation_status: Literal["complete_ai", "legacy_incomplete"] = "complete_ai"
    project_id: int
    main_report_id: int
    main_product_version_id: int
    auxiliary_report_ids: list[int]
    input_fingerprint: str
    ai_context_fingerprint: str
    report_fingerprints: dict[int, str]
    invocation_id: str
    config_fingerprint: str
    is_mock: bool
    analysis_mode: Literal["inheritance_only", "incremental_ai", "mock"] = "inheritance_only"
    ai_call_count: int = Field(default=0, ge=0)
    generated_at: str
    prompt_version: str
    invocation_status: Literal["completed"] = "completed"
    analysis_sections: RegressionAnalysisSections | None = None
    key_changes: Explanation | None = None
    inherited_recommendations: list[RegressionInheritedRecommendation] = Field(default_factory=list)
    review_notes: list[RegressionReviewNote] = Field(default_factory=list)
    deferred_targets: list[RegressionDeferredTargetResult] = Field(default_factory=list)
    summary: str
    modules: list[str]
    existing_case_recommendations: list[RegressionExistingCase] = Field(default_factory=list)
    candidate_count: int
    application_failures: list[RegressionApplicationFailure] = Field(default_factory=list)

    candidates: list[RegressionCandidate]
    # Hidden compatibility fields: old persisted payloads are read, but never
    # serialized as a successful local/optional-AI result in the new contract.
    overall_risk: Explanation | None = Field(default=None, exclude=True)
    regression_focus: Explanation | None = Field(default=None, exclude=True)
    generation_mode: Literal["local", "ai_enhanced"] | None = Field(default=None, exclude=True)
    ai_enhancement_status: Literal["not_requested", "completed", "failed", "cancelled"] | None = Field(
        default=None, exclude=True
    )
    ai_enhancement_message: str | None = Field(default=None, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def mark_legacy_payload(cls, value):
        if not isinstance(value, dict):
            return value
        data = dict(value)
        sections = data.get("analysis_sections")
        valid_sections = isinstance(sections, dict) and all(
            key in sections
            for key in (
                "regression_necessity",
                "impact_analysis",
                "execution_strategy",
                "execution_readiness",
            )
        )
        if data.get("schema_version") not in (2, 3) or not valid_sections:
            data["schema_version"] = 1
            data["generation_status"] = "legacy_incomplete"
        else:
            if data.get("schema_version") == 2:
                data.setdefault("analysis_mode", "incremental_ai")
                data.setdefault("ai_call_count", 0)
            data["generation_status"] = "complete_ai"
        return data


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _fact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _module_source_catalog(source_catalog: dict, module_name: str) -> dict:
    """Keep only the frozen directory summary for the requested module."""
    groups = source_catalog.get("groups", []) if isinstance(source_catalog, dict) else []
    matching = [item for item in groups if item.get("module") == module_name]
    return {
        "defined_count": sum(item.get("defined_count", 0) for item in matching),
        "matching_report_number_count": sum(item.get("matching_report_number_count", 0) for item in matching),
        "groups": matching,
    }


def _report_context(report: dict) -> dict:
    facts = report["facts"]
    return {
        "report_id": report["report_id"],
        "product_version": report["product_version"],
        "generated_at": report.get("generated_at"),
        "test_group": report.get("test_group"),
        "stage_progress": facts.get("stage_progress"),
        "scope_overview": facts.get("scope_overview"),
        "pass_rate": facts.get("pass_rate"),
        "modules": [
            {"name": item["name"], "conclusion": item["conclusion"], "counts": item["counts"]}
            for item in facts.get("modules", [])
        ],
    }


def _load_report(connection, row, *, main: bool) -> tuple[dict, dict[str, str]]:
    report_id = row["id"]
    analysis = latest_analysis(connection, report_id)
    analysis_input_snapshot: dict = {}
    try:
        snapshot = json.loads(row["snapshot"])
        if not _valid_report_snapshot(snapshot):
            raise ValueError("invalid snapshot")
        facts, _ = analysis_input(snapshot)
        # Preserve each report's own statistics and context; never query live execution/case data.
        for field in ("pass_rate", "module_summary", "warnings"):
            facts[field] = snapshot.get(field, [] if field == "warnings" else None)

        if analysis.status == "completed" and analysis.run_id is not None:
            analysis_row = connection.execute(
                """SELECT input_snapshot FROM report_analysis_runs
                   WHERE id = ? AND report_id = ? AND status = 'completed'""",
                (analysis.run_id, report_id),
            ).fetchone()
            if analysis_row and analysis_row["input_snapshot"]:
                analysis_input_snapshot = json.loads(analysis_row["input_snapshot"])
            if main and not analysis_input_snapshot:
                raise HTTPException(409, "主报告 AI 总体分析缺少原始输入快照，请重新分析报告")
        elif main and analysis.status == "completed":
            # In-process/mock analyses used by deterministic tests have no durable run id.
            analysis_input_snapshot = {
                "product_profile": json.loads(row["product_profile"]) if row["product_profile"] else None,
                "version_ai_context": row["ai_context"] or "",
                "source_catalog": {},
            }

        if main and (analysis.status != "completed" or analysis.output is None):
            raise HTTPException(409, "主报告 AI 总体分析尚未成功完成")

        # The frozen analysis input must describe the same immutable report facts.
        for field in (
            "stage_progress",
            "scope_overview",
            "execution_context",
            "modules",
            "cross_module_issues",
            "historical_reports",
        ):
            if field in analysis_input_snapshot and analysis_input_snapshot[field] != facts.get(field):
                raise HTTPException(409, "报告 AI 总体分析输入与当前报告事实不一致，请重新分析报告")

        catalog = {
            "stage_progress": _fact(facts["stage_progress"]),
            "scope_overview": _fact(facts["scope_overview"]),
            "pass_rate": _fact(facts["pass_rate"]),
        }
        if facts["execution_context"]:
            catalog["execution_context"] = _fact(facts["execution_context"])
        # These references belong to the frozen AI analysis context, not the live project state.
        for reference in ("product_profile", "source_catalog", "version_ai_context"):
            if reference in analysis_input_snapshot:
                catalog[reference] = _fact(analysis_input_snapshot[reference])
        for module in facts["modules"]:
            catalog[module["ref"]] = _fact(
                {"name": module["name"], "conclusion": module["conclusion"], "counts": module["counts"]}
            )
            for record in module["records"]:
                catalog[record["ref"]] = (
                    f"{record['case_number']} · {record['title']} · {record['source']} · "
                    f"{record['status']}：{record['message']}"
                )
        for issue in facts["cross_module_issues"]:
            catalog[issue["ref"]] = _fact(issue)
        for historical in facts["historical_reports"]:
            catalog[historical["ref"]] = _fact(historical)
        # Keep the original test-case definition inside the immutable report facts
        # for deterministic local regression drafts. It is deliberately excluded
        # from the AI analysis input and from the optional model payload.
        for module_facts, module_snapshot in zip(facts["modules"], snapshot["modules"]):
            for record_facts, record_snapshot in zip(module_facts["records"], module_snapshot["records"]):
                record_facts["case_details"] = {
                    field: str(record_snapshot.get(field, "") or "")
                    for field in (
                        "priority",
                        "preconditions",
                        "input",
                        "steps",
                        "expected_result",
                        "test_type",
                        "test_item",
                        "case_type",
                    )
                }
        version = snapshot["basic_information"]["product_version"]
        if not isinstance(version, str) or not version.strip():
            raise ValueError("invalid version")
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise HTTPException(422, f"报告 #{report_id} 缺少完整有效事实快照") from exc
    return {
        "report_id": report_id,
        "product_version": version,
        "generated_at": snapshot["basic_information"].get("generated_at"),
        "test_group": snapshot["basic_information"].get("test_group"),
        "fact_fingerprint": _digest(snapshot),
        "facts": facts,
        "overall_analysis": analysis.output.model_dump()
        if analysis.status == "completed" and analysis.output
        else None,
        "analysis_input_snapshot": analysis_input_snapshot,
    }, catalog


def load_inputs(connection, report_id: int, report_ids: list[int]) -> tuple[dict, dict]:
    row = connection.execute(
        """SELECT r.*, v.project_id, v.ai_context, p.product_profile
           FROM online_reports r JOIN product_versions v ON r.product_version_id = v.id
           JOIN projects p ON v.project_id = p.id WHERE r.id = ?""",
        (report_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "主报告不存在")
    main, catalog = _load_report(connection, row, main=True)
    main_analysis_context = main.pop("analysis_input_snapshot", {})
    catalogs = {report_id: catalog}
    excluded = {report_id, *(item["report_id"] for item in main["facts"]["historical_reports"])}
    if len(report_ids) != len(set(report_ids)) or any(i <= 0 or i in excluded for i in report_ids):
        raise HTTPException(422, "辅助报告编号无效、重复或已纳入主报告")
    options = {item["id"]: item for item in _historical_candidates(connection, row["test_group_id"])}
    auxiliary = []
    for item in report_ids:
        source = options.get(item)
        if source is None or source["product_version"] == main["product_version"]:
            raise HTTPException(422, f"辅助报告 #{item} 不存在、跨项目或与主报告同版本")
        data, refs = _load_report(connection, source, main=False)
        auxiliary_analysis_context = data.pop("analysis_input_snapshot", {})
        data["analysis_context"] = {
            "product_profile": auxiliary_analysis_context.get("product_profile"),
            "version_ai_context": auxiliary_analysis_context.get("version_ai_context") or "",
            "source_catalog": auxiliary_analysis_context.get("source_catalog") or {},
        }
        auxiliary.append(data)
        catalogs[item] = refs
    return {
        "project_id": row["project_id"],
        "main_product_version_id": row["product_version_id"],
        "main": main,
        "auxiliary": auxiliary,
        # Current project/version context is frozen at regression invocation start.
        "product_profile": json.loads(row["product_profile"]) if row["product_profile"] else None,
        "version_ai_context": row["ai_context"] or "",
        "report_analysis_context": {
            "product_profile": main_analysis_context.get("product_profile"),
            "version_ai_context": main_analysis_context.get("version_ai_context") or "",
            "source_catalog": main_analysis_context.get("source_catalog") or {},
        },
    }, catalogs


def _regression_batch_config():
    base = batch_config()
    return batch_config(
        overrides={
            "modules_per_batch": min(base.modules_per_batch, 2),
            "records_per_batch": min(base.records_per_batch, 20),
            "cases_per_batch": min(base.cases_per_batch, 20),
            "output_reserve_tokens": base.output_reserve_tokens,
            "call_limit": base.call_limit,
            "context_token_limit": base.context_token_limit,
        }
    )


def _regression_detail_batch_config(provider: str, model: str, config):
    if provider != "siliconflow" or model != "deepseek-ai/DeepSeek-V4.1-Flash":
        return config
    return batch_config(
        overrides={
            "modules_per_batch": config.modules_per_batch,
            "records_per_batch": config.records_per_batch,
            "cases_per_batch": config.cases_per_batch,
            "output_reserve_tokens": DETAIL_OUTPUT_RESERVE_TOKENS,
            "call_limit": config.call_limit,
            "context_token_limit": config.context_token_limit,
        }
    )


def _regression_detail_batch_size(provider: str, model: str) -> int:
    if provider == "siliconflow" and model == "deepseek-ai/DeepSeek-V4.1-Flash":
        return DETAIL_TARGETS_PER_BATCH
    return 8


def _regression_request_options(provider: str, model: str, config, *, stage: str | None = None) -> dict[str, object]:
    # Stream G05 JSON responses and bound DeepSeek V4.1 Flash reasoning for the
    # detail stage: it transforms already-reviewed targets into executable cases.
    options: dict[str, object] = {"stream": True, "max_output_tokens": config.output_reserve_tokens}
    if (
        provider == "siliconflow"
        and model == "deepseek-ai/DeepSeek-V4.1-Flash"
        and stage == "intelligent_regression_detail"
    ):
        options["thinking_budget"] = 2048
    return options


def _regression_plan_metadata(units: list[dict], inputs: dict) -> dict:
    batch_keys = [unit["key"] for unit in units]
    module_names = list(dict.fromkeys(name for unit in units for name in unit["module_names"]))
    return {
        "regression_batch_keys": batch_keys,
        "regression_plan_fingerprint": _digest(
            {"batch_keys": batch_keys, "prompt_version": PROMPT_VERSION, "publication_policy": "preserve-current-v1"}
        ),
        "regression_module_names": module_names,
        "regression_batch_count": len(batch_keys),
        "total_modules": len(module_names),
        "phase": "preparing",
    }


def _resume_plan_expectation(plan: dict) -> dict:
    # Dynamic detail units are known only after scoped recommendation review; the stable
    # recommendation-plan fingerprint authorizes reuse of completed recommendation/detail units.
    return {"regression_plan_fingerprint": plan["regression_plan_fingerprint"]}


class RegressionCheckpoints:
    """Immutable recommendation/detail checkpoints with explicit human resume."""

    def __init__(self, lease, resumed_from: str | None):
        self.lease = lease
        self.previous = completed_units(resumed_from)
        self.current: dict[str, dict] = {}

    def get(self, key: str) -> dict | None:
        return self.current.get(key) or self.previous.get(key)

    def save(self, key: str, index: int, output: dict) -> None:
        with open_database() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.lease.assert_can_commit(connection)
            save_unit(connection, self.lease.invocation_id, key, index, output)
            connection.commit()
        self.current[key] = output


def _update_regression_plan(invocation_id: str, updates: dict) -> None:
    with open_database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT plan_json FROM ai_batch_runs WHERE invocation_id = ? AND status = 'running'",
            (invocation_id,),
        ).fetchone()
        if row is None:
            raise AiInvocationCancelled("智能回归任务已结束，不能更新检查点状态")
        plan = json.loads(row["plan_json"] or "{}")
        plan.update(updates)
        connection.execute(
            "UPDATE ai_batch_runs SET plan_json = ? WHERE invocation_id = ?",
            (json.dumps(plan, ensure_ascii=False), invocation_id),
        )
        connection.commit()


def _ai_record_payload(record: dict) -> dict:
    """Send the immutable case definition with its result; never query mutable live cases."""
    return {
        "ref": record["ref"],
        "case_number": record["case_number"],
        "title": record["title"],
        "test_item": record.get("test_item") or "",
        "source": record["source"],
        "status": record["status"],
        "message": record.get("message") or "",
        "executed_at": record.get("executed_at"),
        "result_consistency": record.get("result_consistency"),
        "case_details": record.get("case_details") or {},
    }


def _regression_detail_prompt() -> str:
    return (
        "你是资深智能硬件测试用例设计专家。根据输入中的模块回归策略、具体诊断目标、原用例定义和证据，"
        "把每个 target_id 转换为一条真正可执行、可判定的新增回归测试用例。"
        "每个 target_id 最多生成一条候选用例；若证据不足，则只生成一条 deferred_target，二者只能选择其一。"
        "若一个覆盖缺口实际包含多个彼此独立的场景，应在全局阶段拆成多个 target_id，本阶段不得扩写成多条用例。"
        "不得复测原用例后又把同一场景复制成新用例；不得编造产品能力、接口、数值阈值或未提供的测试数据。"
        "输出必须供测试工程师直接阅读和执行：使用自然、专业的中文，先说明要验证的故障路径，再写具体操作与可观察结果。"
        "标题、测试项和回归原因不得出现 module:1、record:1:0、evidence_ref、target_id 等内部编号或字段名；"
        "不得直接输出 video_frame_rate、video_frame_drop 等程序变量名，"
        "应使用“视频帧率”“丢帧情况”等测试人员能理解的名称。"
        "对未知根因只能表述为待验证假设，不得写成已确认故障；每条用例必须说明它要排查/区分什么可能原因。"
        "步骤必须可操作，预期结果必须可观察、可判定；步骤通常控制在 3～8 步。"
        "每条用例必须包含标题、人工/自动化执行方式（case_type）、模块、测试类型（系统固定为回归测试）、"
        "测试项、优先级、回归原因、前置条件、输入、步骤、可观察的预期结果和来源证据。"
        "test_type 不得改成执行方式。"
        "自动化仅在输入、步骤和结果都可稳定机器执行/断言时选择 automation；"
        "涉及人工观察、插拔设备、物理状态确认或主观判断时选择 manual。"
        "若现有证据和产品上下文不足以形成可判定用例，不要用“待补充”伪造完整用例；"
        "将该 target_id 放入 deferred_targets，说明缺少的信息及原因。"
        "每个 target_id 必须至少被一条候选或一条 deferred_target 处理，不能静默遗漏。"
        "候选 sources 必须包含该 target 的至少一条原始 evidence_ref；"
        "所有引用必须来自本次输入中实际出现的 evidence_ref。"
        "只返回符合以下 JSON Schema 的 JSON 对象："
        + json.dumps(RegressionDetailOutput.model_json_schema(), ensure_ascii=False)
    )


def _validate_refs(
    refs: list[EvidenceRef], catalogs: dict[int, dict[str, str]], *, require_main: bool, main_id: int
) -> None:
    seen = set()
    has_main = False
    for ref in refs:
        key = (ref.report_id, ref.evidence_ref)
        if key in seen:
            raise ValueError("同一条分析或建议重复引用相同证据")
        seen.add(key)
        if ref.evidence_ref not in catalogs.get(ref.report_id, {}):
            raise ValueError(f"证据引用不存在或不在本次输入范围：报告 #{ref.report_id} / {ref.evidence_ref}")
        has_main = has_main or ref.report_id == main_id
    if require_main and not has_main:
        raise ValueError("本次回归分析必须至少引用一条主报告证据")


def _validate_existing_drafts(items: list[RegressionExistingCaseDraft], inputs: dict, catalogs: dict) -> list[dict]:
    main = inputs["main"]
    main_id = main["report_id"]
    records_by_case: dict[tuple[str, str], list[dict]] = {}
    records_by_ref: dict[str, tuple[str, dict]] = {}
    for module in main["facts"].get("modules", []):
        for record in module.get("records", []):
            records_by_case.setdefault((module["name"], record["case_number"]), []).append(record)
            records_by_ref[record["ref"]] = (module["name"], record)

    merged: dict[tuple[str, str], dict] = {}
    for item in items:
        _validate_refs(item.evidence_refs, catalogs, require_main=True, main_id=main_id)
        cited_record_refs = {
            ref.evidence_ref
            for ref in item.evidence_refs
            if ref.report_id == main_id and ref.evidence_ref in records_by_ref
        }
        if item.record_ref:
            if item.record_ref not in cited_record_refs:
                raise ValueError(f"既有用例 {item.case_number} 的 record_ref 必须包含在自身证据引用中")
            candidates = [records_by_ref[item.record_ref]]
        else:
            candidates = [
                (item.module, record)
                for record in records_by_case.get((item.module, item.case_number), [])
                if record["ref"] in cited_record_refs
            ]
        if len(candidates) != 1:
            if not candidates:
                raise ValueError(f"复测建议引用了主报告不存在的用例记录：{item.module} / {item.case_number}")
            raise ValueError(f"用例 {item.case_number} 存在多条报告记录，必须通过 record_ref 明确指定")
        module_name, record = candidates[0]
        if module_name != item.module or record["case_number"] != item.case_number:
            raise ValueError(f"复测建议的模块/用例编号与 record_ref 不一致：{item.module} / {item.case_number}")
        data = item.model_dump()
        data["record_ref"] = record["ref"]
        key = (item.module, record["ref"])
        current = merged.get(key)
        if current is None:
            merged[key] = data
            continue
        current["reason"] = "；".join(dict.fromkeys([current["reason"], item.reason]))[:4000]
        current["evidence_refs"] = list(
            {
                (ref["report_id"], ref["evidence_ref"]): ref
                for ref in [*current["evidence_refs"], *data["evidence_refs"]]
            }.values()
        )
        current["source_recommendation_ids"] = list(
            dict.fromkeys([*current.get("source_recommendation_ids", []), *data.get("source_recommendation_ids", [])])
        )
        if item.priority == "high":
            current["priority"] = "high"
        elif item.priority == "medium" and current["priority"] == "low":
            current["priority"] = "medium"
    return list(merged.values())


def _build_regression_detail_units(
    global_output: dict,
    inputs: dict,
    catalogs: dict,
    config,
    *,
    max_targets_per_batch: int = DETAIL_TARGETS_PER_BATCH,
    target_batches: list[list[str]] | None = None,
) -> list[dict]:
    targets = global_output["new_case_targets"]
    if not targets:
        return []
    main_modules = {item["name"]: item for item in inputs["main"]["facts"].get("modules", [])}
    targets_with_ids = [{**target, "target_id": _digest(target)[:24]} for target in targets]

    def make_payload(group: list[dict]) -> dict:
        targets_by_module: dict[str, set[str]] = {}
        for target in group:
            cited = {
                ref["evidence_ref"]
                for ref in target["evidence_refs"]
                if ref["report_id"] == inputs["main"]["report_id"]
            }
            if target["module"] == "跨模块":
                names = [
                    name
                    for name, module in main_modules.items()
                    if module["ref"] in cited or any(record["ref"] in cited for record in module["records"])
                ]
            else:
                names = [target["module"]]
            for name in names:
                targets_by_module.setdefault(name, set()).update(cited)

        report_modules = []
        for name, cited in targets_by_module.items():
            module = main_modules[name]
            records_by_ref = {record["ref"]: record for record in module["records"]}
            records_by_number = {record["case_number"]: record for record in module["records"]}
            selected_existing_cases = []
            for item in global_output["existing_case_recommendations"]:
                if item["module"] != name:
                    continue
                record = records_by_ref.get(item.get("record_ref")) or records_by_number.get(item["case_number"])
                selected_existing_cases.append(
                    {
                        "case_number": item["case_number"],
                        "title": record["title"] if record else "",
                        "test_item": (record.get("test_item") or "") if record else "",
                        "priority": item["priority"],
                        "reason": item["reason"][:300],
                    }
                )
            # Full immutable definitions are needed only for records directly cited
            # by this target. Selected existing cases stay as a compact duplicate-check index.
            related_records = [record for record in module["records"] if record["ref"] in cited]
            report_modules.append(
                {
                    "name": name,
                    "ref": module["ref"],
                    "conclusion": module["conclusion"],
                    "counts": module["counts"],
                    "related_records": [_ai_record_payload(record) for record in related_records],
                    "already_selected_existing_cases": selected_existing_cases,
                }
            )

        supporting = {}
        for target in group:
            for ref in target["evidence_refs"]:
                key = (ref["report_id"], ref["evidence_ref"])
                supporting[key] = {
                    "report_id": ref["report_id"],
                    "evidence_ref": ref["evidence_ref"],
                    "finding": catalogs[ref["report_id"]][ref["evidence_ref"]],
                }
        return {
            "main_report": _report_context(inputs["main"]),
            "product_profile": inputs.get("product_profile"),
            "version_ai_context": inputs.get("version_ai_context") or "",
            "analysis_sections": global_output["analysis_sections"],
            "targets": group,
            "modules": report_modules,
            "supporting_evidence": list(supporting.values()),
        }

    if max_targets_per_batch < 1:
        raise ValueError("每个详细生成批次至少需要一个回归目标")
    default_pending = [
        targets_with_ids[index : index + max_targets_per_batch]
        for index in range(0, len(targets_with_ids), max_targets_per_batch)
    ]
    target_by_id = {target["target_id"]: target for target in targets_with_ids}
    saved_ids = (
        [target_id for group in target_batches if isinstance(group, list) for target_id in group]
        if isinstance(target_batches, list)
        else []
    )
    saved_batches_valid = (
        isinstance(target_batches, list)
        and bool(target_batches)
        and all(isinstance(group, list) and 0 < len(group) <= max_targets_per_batch for group in target_batches)
        and len(saved_ids) == len(set(saved_ids))
        and set(saved_ids) == set(target_by_id)
    )
    pending = (
        [[target_by_id[target_id] for target_id in group] for group in target_batches]
        if saved_batches_valid
        else default_pending
    )
    units = []
    while pending:
        group = pending.pop(0)
        payload = make_payload(group)
        prompt = _regression_detail_prompt()
        try:
            preflight_budget(
                prompt + json.dumps(payload, ensure_ascii=False),
                config,
                stage="intelligent_regression_detail",
            )
        except SiliconFlowError as error:
            if error.kind != ModelErrorKind.INVALID_REQUEST:
                raise
            if len(group) <= 1:
                raise
            midpoint = len(group) // 2
            pending = [group[:midpoint], group[midpoint:], *pending]
            continue
        module_names = list(dict.fromkeys(item["module"] for item in group))
        units.append(
            {
                "key": _digest({"phase": "detail", "payload": payload, "prompt": DETAIL_PROMPT_VERSION})[:24],
                "target_ids": [item["target_id"] for item in group],
                "module_names": module_names,
                "payload": payload,
            }
        )
    return units


def _split_regression_detail_unit(unit: dict, global_output: dict, inputs: dict, catalogs: dict, config) -> list[dict]:
    """Allow one controlled fallback split; never recursively fan out into one request per target."""
    targets = unit["payload"]["targets"]
    if len(targets) <= DETAIL_FALLBACK_TARGETS_PER_BATCH:
        return []
    raw_targets = [{key: value for key, value in target.items() if key != "target_id"} for target in targets]
    midpoint = len(raw_targets) // 2
    split_units = []
    for group in (raw_targets[:midpoint], raw_targets[midpoint:]):
        scoped_global_output = {**global_output, "new_case_targets": group}
        split_units.extend(
            _build_regression_detail_units(
                scoped_global_output,
                inputs,
                catalogs,
                config,
                max_targets_per_batch=len(group),
            )
        )
    return split_units


def _validate_detail_output(raw: dict, unit: dict, inputs: dict, catalogs: dict) -> dict:
    output = RegressionDetailOutput.model_validate(raw)
    targets = {item["target_id"]: item for item in unit["payload"]["targets"]}
    target_ids = set(targets)
    candidate_targets: set[str] = set()
    deferred_targets: set[str] = set()
    main_id = inputs["main"]["report_id"]
    candidates = []
    for candidate in output.candidates:
        target = targets.get(candidate.target_id)
        if target is None:
            raise ValueError("新增用例引用了本批不存在的回归目标")
        if candidate.module != target["module"]:
            raise ValueError("新增用例模块与其回归目标不一致")
        if candidate.completion_status != "ready":
            raise ValueError("不完整的新用例必须进入待确认事项，不能作为可执行候选发布")
        _validate_refs(candidate.sources, catalogs, require_main=True, main_id=main_id)
        allowed = {(item["report_id"], item["evidence_ref"]) for item in target["evidence_refs"]}
        if not any((ref.report_id, ref.evidence_ref) in allowed for ref in candidate.sources):
            raise ValueError("新增用例必须引用其目标缺口的原始证据")
        if candidate.target_id in candidate_targets:
            raise ValueError("每个回归目标最多生成一条新增用例")
        candidate_targets.add(candidate.target_id)
        candidates.append(candidate.model_dump())

    deferred = []
    for item in output.deferred_targets:
        if item.target_id not in targets:
            raise ValueError("待确认事项引用了本批不存在的回归目标")
        if item.target_id in deferred_targets:
            raise ValueError("同一回归目标重复列入待确认事项")
        _validate_refs(item.evidence_refs, catalogs, require_main=True, main_id=main_id)
        allowed = {(ref["report_id"], ref["evidence_ref"]) for ref in targets[item.target_id]["evidence_refs"]}
        if not any((ref.report_id, ref.evidence_ref) in allowed for ref in item.evidence_refs):
            raise ValueError("待确认事项必须引用其回归目标的原始证据")
        deferred_targets.add(item.target_id)
        deferred.append(item.model_dump())

    if candidate_targets & deferred_targets:
        raise ValueError("同一回归目标不能同时作为可执行用例和待确认事项发布")
    if candidate_targets | deferred_targets != target_ids:
        missing = sorted(target_ids - candidate_targets - deferred_targets)
        raise ValueError(f"模型未处理全部回归目标：{', '.join(missing[:5])}")
    return {"candidates": candidates, "deferred_targets": deferred}


def _mock_detail_output(unit: dict) -> dict:
    return {
        "candidates": [],
        "deferred_targets": [
            {
                "target_id": target["target_id"],
                "reason": "Mock 模式不生成未经真实模型分析的正式用例；请在真实 AI 配置下生成完整步骤和预期结果。",
                "evidence_refs": target["evidence_refs"],
            }
            for target in unit["payload"]["targets"]
        ],
    }


def _source_findings(sources: list[dict], versions: dict[int, str], catalogs: dict) -> list[SourceFinding]:
    return [
        SourceFinding(
            **source,
            product_version=versions[source["report_id"]],
            finding=catalogs[source["report_id"]][source["evidence_ref"]],
        )
        for source in sources
    ]


def _risk_level_for_sources(sources: list[dict], reports: list[dict]) -> str | None:
    """Map report test-direction priority through the exact evidence references."""
    source_keys = set()
    for source in sources:
        value = source.model_dump() if isinstance(source, BaseModel) else source
        source_keys.add((value["report_id"], value["evidence_ref"]))

    priority_rank = {"low": 0, "medium": 1, "high": 2}
    matched_levels = []
    for report in reports:
        report_id = report["report_id"]
        analysis = report.get("overall_analysis") or {}
        for direction in analysis.get("test_directions") or []:
            level = direction.get("priority")
            if level not in priority_rank:
                continue
            refs = direction.get("evidence_refs") or []
            if any((report_id, ref) in source_keys for ref in refs):
                matched_levels.append(level)
    return max(matched_levels, key=priority_rank.get) if matched_levels else None


def _case_type_from_record(record: dict) -> str:
    """Use frozen case metadata/source; default to manual when automation is not evidenced."""
    details = record.get("case_details") or {}
    explicit = details.get("case_type")
    if explicit in {"manual", "automation"}:
        return explicit

    source = str(record.get("source") or "").strip().casefold()
    is_automation = any(token in source for token in ("自动化", "automation", "automated"))
    is_manual = any(token in source for token in ("人工", "手工", "manual"))
    if is_automation != is_manual:
        return "automation" if is_automation else "manual"

    # Automation is an execution commitment: without an explicit source/type,
    # conservatively route the existing case to manual review rather than leave it unusable.
    return "manual"


def _humanize_regression_text(value: str, module: str = "") -> str:
    text = " ".join(str(value or "").split())
    if module:
        text = re.sub(r"\bmodule:\d+\b", module, text, flags=re.IGNORECASE)
    text = re.sub(r"\brecord:\d+:\d+\b", "关联用例", text, flags=re.IGNORECASE)
    replacements = {
        "video_frame_rate": "视频帧率",
        "video_frame_drop": "视频丢帧情况",
        "data_driven_simulation": "自动化模拟检查",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return text


def _existing_case_display_reason(status: str, source_findings: list[SourceFinding]) -> str:
    messages = []
    for source in source_findings:
        finding = str(source.finding or "")
        _, separator, message = finding.partition("：")
        candidate = message.strip() if separator else finding.strip()
        if candidate and candidate not in messages:
            messages.append(candidate)

    detail = "；".join(messages)
    normalized_status = str(status or "").lower()
    if normalized_status == "failed":
        prefix = "本轮执行未通过"
        action = "建议先按原用例步骤复测，确认异常是否稳定复现。"
    elif normalized_status == "blocked":
        prefix = "本轮执行受阻"
        action = "建议先排除阻塞条件，再执行原用例确认实际结果。"
    elif normalized_status in {"not_executed", "not_run", "skipped"}:
        return "该用例本轮未完成执行，需要补齐实际结果后再判断是否需要修复回归。"
    else:
        return "该用例与本轮报告建议相关，建议在问题修复后复测，确认关联功能没有退化。"

    evidence = f"：{detail}" if detail else ""
    return f"{prefix}{evidence}。{action}"


def _build_user_facing_summary(main_report: dict) -> str:
    """Summarize verified report scope, evidence gaps, and supported cross-module patterns."""
    analysis = main_report.get("overall_analysis")
    if not isinstance(analysis, dict):
        return (
            "主报告没有可复用的整体 AI 评价，暂时无法可靠归纳已验证成果、未闭环验证和跨模块共性。"
            "请先完成主报告的 AI 总体分析；本摘要不会用用例清单或模块优先级代替报告结论。"
        )

    facts = main_report.get("facts") or {}
    facts = facts if isinstance(facts, dict) else {}
    evaluation = analysis.get("overall_evaluation") or {}
    evaluation = evaluation if isinstance(evaluation, dict) else {}
    stage = analysis.get("stage_recommendation") or {}
    stage = stage if isinstance(stage, dict) else {}

    def clean_text(value: object, limit: int = 360) -> str:
        if not isinstance(value, str):
            return ""
        text = _humanize_regression_text(value)
        text = re.sub(r"\bmodule:\d+\b", "相关模块", text, flags=re.IGNORECASE)
        text = re.sub(r"\b(?:evidence_ref|target_id)\b", "", text, flags=re.IGNORECASE)
        return text.strip("；; ")[:limit]

    def item_contents(items: object, limit: int) -> list[str]:
        if not isinstance(items, list):
            return []
        contents = []
        for item in items:
            raw = item.get("content") if isinstance(item, dict) else item
            content = clean_text(raw)
            if content and content not in contents:
                contents.append(content)
            if len(contents) >= limit:
                break
        return contents

    module_names_by_ref: dict[str, str] = {}
    modules = facts.get("modules", [])
    if isinstance(modules, list):
        for module in modules:
            if not isinstance(module, dict):
                continue
            name = str(module.get("name") or "").strip()
            if not name:
                continue
            module_ref = str(module.get("ref") or "").strip()
            if module_ref:
                module_names_by_ref[module_ref] = name
            records = module.get("records", [])
            if isinstance(records, list):
                for record in records:
                    if isinstance(record, dict):
                        record_ref = str(record.get("ref") or "").strip()
                        if record_ref:
                            module_names_by_ref[record_ref] = name

    def modules_for_refs(refs: object) -> list[str]:
        if not isinstance(refs, list):
            return []
        referenced_modules = {
            module_names_by_ref[str(ref).strip()] for ref in refs if str(ref).strip() in module_names_by_ref
        }
        if not isinstance(modules, list):
            return []
        return list(
            dict.fromkeys(
                str(module.get("name") or "").strip()
                for module in modules
                if isinstance(module, dict) and str(module.get("name") or "").strip() in referenced_modules
            )
        )

    cross_module_directions: list[dict] = []
    single_module_directions: list[dict] = []
    directions = analysis.get("test_directions") or []
    if isinstance(directions, list):
        for direction in directions:
            if not isinstance(direction, dict):
                continue
            item = {
                "title": clean_text(direction.get("title"), 120),
                "coverage_gap": clean_text(direction.get("coverage_gap")),
                "risk": clean_text(direction.get("risk")),
                "direction": clean_text(direction.get("direction")),
                "modules": modules_for_refs(direction.get("evidence_refs")),
            }
            if len(item["modules"]) >= 2:
                cross_module_directions.append(item)
            elif item["title"] or item["coverage_gap"] or item["risk"] or item["direction"]:
                single_module_directions.append(item)
    lines = []
    suggestion = clean_text(stage.get("suggestion"))
    scope_content = clean_text(stage.get("content"))
    if suggestion:
        lines.append(f"总体判断：{suggestion}")
    if scope_content:
        lines.append(scope_content)

    strengths = item_contents(analysis.get("verified_strengths"), 4)
    lines.append("本轮已验证：")
    if strengths:
        lines.extend(f"- {item}" for item in strengths)
    else:
        lines.append("- 当前整体评价没有提取到可独立确认的通过成果；不能据此推断没有通过记录，具体结果仍以事实表为准。")

    direction_titles = [
        item["title"] for item in [*cross_module_directions, *single_module_directions] if item["title"]
    ]
    issue_items = evaluation.get("main_issues") or analysis.get("risks") or analysis.get("additional_verifications")
    cross_module_keywords = (
        "多模块",
        "多个模块",
        "跨模块",
        "共性",
        "同一根因",
        "共同原因",
        "重复计数",
        "统一落在",
        "共享链路",
        "公共链路",
    )
    confirmed_issues = []
    unresolved = []

    def add_cross_module_issue(raw_item: object) -> bool:
        if not isinstance(raw_item, dict):
            return False
        content = clean_text(raw_item.get("content"))
        referenced_modules = modules_for_refs(raw_item.get("evidence_refs"))
        if len(referenced_modules) < 2 or not any(key in content for key in cross_module_keywords):
            return False
        title = clean_text(raw_item.get("title"), 120) or "报告识别的跨模块共性"
        if not any(item["coverage_gap"] == content or item["title"] == title for item in cross_module_directions):
            cross_module_directions.append(
                {
                    "title": title,
                    "coverage_gap": content,
                    "risk": "",
                    "direction": "",
                    "modules": referenced_modules,
                }
            )
        return True

    raw_issues = issue_items if isinstance(issue_items, list) else []
    for raw_item in raw_issues:
        if add_cross_module_issue(raw_item):
            continue
        content = clean_text(raw_item.get("content") if isinstance(raw_item, dict) else raw_item)
        if not content or any(title in content for title in direction_titles):
            continue
        if content.startswith("已确认实际执行不通过"):
            confirmed_issues.append(content)
        elif content not in unresolved:
            unresolved.append(content)

    raw_quality_risks = evaluation.get("quality_risks") or []
    if isinstance(raw_quality_risks, list):
        for raw_item in raw_quality_risks:
            if add_cross_module_issue(raw_item):
                continue
            content = clean_text(raw_item.get("content") if isinstance(raw_item, dict) else raw_item)
            if (
                content
                and content not in unresolved
                and not any(title and title in content for title in direction_titles)
            ):
                unresolved.append(content)
            if len(unresolved) >= 6:
                break
    if confirmed_issues:
        lines.append("已确认的异常：")
        lines.extend(f"- {item}" for item in confirmed_issues[:3])

    lines.append("尚未验证或仍需核实：")
    if unresolved:
        lines.extend(f"- {item}" for item in unresolved[:6])
    else:
        lines.append("- 当前整体评价未列出明确的未闭环事项；仍应以本轮事实记录和覆盖范围为准。")

    lines.append("跨模块共性：")
    if cross_module_directions:
        for item in cross_module_directions[:3]:
            details = []
            if item["coverage_gap"]:
                details.append(item["coverage_gap"])
            if item["modules"]:
                details.append(f"涉及模块：{'、'.join(item['modules'])}")
            if item["risk"]:
                details.append(f"风险：{item['risk']}")
            if item["direction"]:
                details.append(f"验证重点：{item['direction']}")
            title = item["title"] or "跨模块关联"
            lines.append(f"- {title}：{'；'.join(details)}")
    else:
        lines.append("- 当前报告没有足够的跨模块证据确认共同原因；不能仅凭相似失败现象就把多个模块合并为同一根因。")

    if single_module_directions:
        lines.append("其他待补充验证方向：")
        for item in single_module_directions[:3]:
            title = item["title"] or "待补充验证"
            details = [part for part in (item["coverage_gap"], item["risk"], item["direction"]) if part]
            if item["modules"]:
                details.insert(0, f"模块：{'、'.join(item['modules'])}")
            lines.append(f"- {title}：{'；'.join(details)}")

    next_steps = item_contents(evaluation.get("next_steps"), 4)
    if not next_steps:
        next_steps = item_contents(analysis.get("additional_verifications"), 4)
    if next_steps:
        lines.append("下一步验证重点：")
        lines.extend(f"- {item}" for item in next_steps)

    lines.append("具体复测与新增用例请在下方统一回归用例清单中筛选和勾选。")
    return "\n\n".join(lines)


def _build_result(
    result: dict,
    inputs: dict,
    catalogs: dict,
    lease,
    *,
    is_mock: bool,
) -> RegressionResult:
    main = inputs["main"]
    reports = [main, *inputs["auxiliary"]]
    versions = {report["report_id"]: report["product_version"] for report in reports}
    candidates = []
    for index, raw_candidate in enumerate(result["candidates"], 1):
        candidate = {key: value for key, value in raw_candidate.items() if key != "target_id"}
        for field in ("title", "test_item", "reason", "preconditions", "input", "steps", "expected_result"):
            if isinstance(candidate.get(field), str):
                candidate[field] = _humanize_regression_text(candidate[field], candidate.get("module", ""))
        sources = candidate["sources"]
        candidates.append(
            RegressionCandidate(
                **candidate,
                id=index,
                risk_level=_risk_level_for_sources(sources, reports),
                source_findings=_source_findings(sources, versions, catalogs),
            )
        )

    records_by_ref = {
        record["ref"]: (module["name"], record) for module in main["facts"]["modules"] for record in module["records"]
    }
    existing_case_recommendations = []
    for index, recommendation in enumerate(result["existing_case_recommendations"], 1):
        record_ref = recommendation.get("record_ref")
        if not record_ref or record_ref not in records_by_ref:
            raise ValueError(
                f"复测建议无法映射到主报告原用例记录：{recommendation['module']} / {recommendation['case_number']}"
            )
        module_name, record = records_by_ref[record_ref]
        if module_name != recommendation["module"] or record["case_number"] != recommendation["case_number"]:
            raise ValueError(f"复测建议 {recommendation['case_number']} 的 record_ref 与原用例不一致")
        sources = [EvidenceRef.model_validate(source) for source in recommendation["evidence_refs"]]
        if not any(source.report_id == main["report_id"] and source.evidence_ref == record_ref for source in sources):
            raise ValueError(f"复测建议 {recommendation['case_number']} 缺少原用例自身的报告证据")
        source_findings = _source_findings([source.model_dump() for source in sources], versions, catalogs)
        existing_case_recommendations.append(
            RegressionExistingCase(
                id=index,
                case_number=recommendation["case_number"],
                record_ref=record_ref,
                title=record["title"],
                module=recommendation["module"],
                source=record["source"],
                status=record["status"],
                priority=recommendation["priority"],
                case_type=_case_type_from_record(record),
                test_type=record.get("case_details", {}).get("test_type", ""),
                test_item=record.get("case_details", {}).get("test_item", ""),
                preconditions=record.get("case_details", {}).get("preconditions", ""),
                input=record.get("case_details", {}).get("input", ""),
                steps=record.get("case_details", {}).get("steps", ""),
                expected_result=record.get("case_details", {}).get("expected_result", ""),
                risk_level=_risk_level_for_sources(sources, reports),
                reason=_existing_case_display_reason(record["status"], source_findings),
                sources=sources,
                source_findings=source_findings,
                source_recommendation_ids=recommendation.get("source_recommendation_ids", []),
            )
        )

    inherited_recommendations = [
        RegressionInheritedRecommendation(
            source_id=item["source_id"],
            content=item["content"],
            status=item["status"],
            assessment_note=item["assessment_note"],
            evidence_refs=item["evidence_refs"],
            related_case_numbers=item.get("related_case_numbers", []),
            source_findings=_source_findings(item.get("sources", []), versions, catalogs),
        )
        for item in result.get("inherited_recommendations", [])
    ]
    review_notes = [
        RegressionReviewNote(
            content=item["content"],
            source_findings=_source_findings(item["evidence_refs"], versions, catalogs),
        )
        for item in result.get("review_notes", [])
    ]
    deferred_targets = [
        RegressionDeferredTargetResult(
            module=item["module"],
            title=item["title"],
            reason=item["reason"],
            source_findings=_source_findings(item["evidence_refs"], versions, catalogs),
        )
        for item in result.get("deferred_targets", [])
    ]
    modules = list(
        dict.fromkeys(
            [
                *result.get("modules", []),
                *(candidate.module for candidate in candidates),
                *(item.module for item in existing_case_recommendations),
                *(item.module for item in deferred_targets),
            ]
        )
    )
    built_result = RegressionResult(
        schema_version=3,
        generation_status="complete_ai",
        project_id=inputs["project_id"],
        main_report_id=main["report_id"],
        main_product_version_id=inputs["main_product_version_id"],
        auxiliary_report_ids=[report["report_id"] for report in inputs["auxiliary"]],
        input_fingerprint=_digest(inputs),
        ai_context_fingerprint=_digest(inputs["version_ai_context"]),
        report_fingerprints={report["report_id"]: report["fact_fingerprint"] for report in reports},
        invocation_id=lease.invocation_id,
        config_fingerprint=lease.config_snapshot["fingerprint"],
        is_mock=is_mock,
        analysis_mode=result.get("analysis_mode", "mock" if is_mock else "inheritance_only"),
        ai_call_count=result.get("ai_call_count", 0),
        generated_at=datetime.now(UTC).isoformat(),
        prompt_version=PROMPT_VERSION,
        analysis_sections=result["analysis_sections"],
        key_changes=result["key_changes"],
        inherited_recommendations=inherited_recommendations,
        review_notes=review_notes,
        deferred_targets=deferred_targets,
        summary=result["summary"],
        modules=modules,
        existing_case_recommendations=existing_case_recommendations,
        candidate_count=len(candidates),
        candidates=candidates,
    )
    built_result.summary = _build_user_facing_summary(main)
    return built_result


def _regression_recommendation_units(inputs: dict, catalogs: dict[int, dict[str, str]]) -> list[dict]:
    """Create one deterministic work unit per original report recommendation."""
    main = inputs["main"]
    main_id = main["report_id"]
    facts = main["facts"]
    modules = facts.get("modules", [])
    module_by_ref = {item["ref"]: item for item in modules}
    record_by_ref = {record["ref"]: (module, record) for module in modules for record in module.get("records", [])}
    issues_by_ref = {item["ref"]: item for item in facts.get("cross_module_issues", []) if item.get("ref")}
    recommendations = (main.get("overall_analysis") or {}).get("regression_recommendations") or []
    units = []
    for index, recommendation in enumerate(recommendations):
        if not isinstance(recommendation, dict):
            continue
        content = str(recommendation.get("content") or "").strip()
        raw_refs = recommendation.get("evidence_refs") or []
        refs = list(dict.fromkeys(str(ref).strip() for ref in raw_refs if str(ref).strip()))
        module_names = []
        record_refs = []
        for ref in refs:
            if ref in module_by_ref:
                module_names.append(module_by_ref[ref]["name"])
            elif ref in record_by_ref:
                module, _ = record_by_ref[ref]
                module_names.append(module["name"])
                record_refs.append(ref)
            elif ref in issues_by_ref:
                case_number = issues_by_ref[ref].get("case_number")
                if case_number:
                    for module in modules:
                        if any(record.get("case_number") == case_number for record in module.get("records", [])):
                            module_names.append(module["name"])
        module_names = list(dict.fromkeys(module_names))
        source_id = f"R{index + 1:02d}"
        key = _digest(
            {
                "phase": "inherit_report_recommendation",
                "report_id": main_id,
                "source_id": source_id,
                "content": content,
                "evidence_refs": refs,
                "prompt": PROMPT_VERSION,
            }
        )[:24]
        units.append(
            {
                "key": key,
                "kind": "recommendation",
                "source_id": source_id,
                "index": index,
                "content": content,
                "evidence_refs": refs,
                "record_refs": list(dict.fromkeys(record_refs)),
                "module_names": module_names,
            }
        )
    return units


def _recommendation_payload(
    unit: dict,
    inputs: dict,
    catalogs: dict[int, dict[str, str]],
) -> tuple[dict, set[tuple[int, str]], list[dict]]:
    """Build a narrow context from only the evidence attached to one recommendation."""
    main = inputs["main"]
    main_id = main["report_id"]
    main_modules = main["facts"].get("modules", [])
    main_by_name = {item["name"]: item for item in main_modules}
    issues_by_ref = {item["ref"]: item for item in main["facts"].get("cross_module_issues", []) if item.get("ref")}
    original_refs = [ref for ref in unit["evidence_refs"] if ref in catalogs.get(main_id, {})]
    allowed_refs: set[tuple[int, str]] = {(main_id, ref) for ref in original_refs}
    related_modules = []
    related_records: list[dict] = []
    related_case_numbers: list[dict] = []
    module_names = [name for name in unit["module_names"] if name in main_by_name]
    for name in module_names:
        module = main_by_name[name]
        direct_records = [record for record in module.get("records", []) if record["ref"] in unit["record_refs"]]
        selected_records = direct_records if direct_records else module.get("records", [])
        allowed_refs.add((main_id, module["ref"]))
        for record in selected_records:
            allowed_refs.add((main_id, record["ref"]))
            related_records.append(
                {
                    "module": name,
                    "ref": record["ref"],
                    "case_number": record["case_number"],
                    "title": record["title"],
                    "status": record["status"],
                }
            )
            related_case_numbers.append(
                {"module": name, "case_number": record["case_number"], "record_ref": record["ref"]}
            )
        related_modules.append(
            {
                "name": name,
                "ref": module["ref"],
                "conclusion": module["conclusion"],
                "counts": module["counts"],
                "records": [_ai_record_payload(record) for record in selected_records],
                "case_inventory": [
                    {
                        "case_number": record["case_number"],
                        "title": record["title"],
                        "test_item": record.get("test_item") or "",
                        "case_type": (record.get("case_details") or {}).get("case_type") or "",
                        "source": record.get("source") or "",
                    }
                    for record in module.get("records", [])[:120]
                ],
                "case_inventory_complete": len(module.get("records", [])) <= 120,
                "source_catalog": _module_source_catalog(
                    (inputs.get("report_analysis_context") or {}).get("source_catalog") or {},
                    name,
                ),
            }
        )

    related_issues = []
    for ref in unit["evidence_refs"]:
        issue = issues_by_ref.get(ref)
        if issue is not None:
            related_issues.append(issue)
            allowed_refs.add((main_id, ref))

    auxiliary_context = []
    for report in inputs["auxiliary"]:
        auxiliary_id = report["report_id"]
        aux_modules = []
        aux_by_name = {item["name"]: item for item in report["facts"].get("modules", [])}
        for name in module_names:
            aux_module = aux_by_name.get(name)
            if aux_module is None:
                continue
            selected_numbers = {item["case_number"] for item in related_case_numbers if item["module"] == name}
            matched_records = [
                record for record in aux_module.get("records", []) if record.get("case_number") in selected_numbers
            ]
            allowed_refs.add((auxiliary_id, aux_module["ref"]))
            for record in matched_records:
                allowed_refs.add((auxiliary_id, record["ref"]))
            aux_modules.append(
                {
                    "name": name,
                    "ref": aux_module["ref"],
                    "conclusion": aux_module["conclusion"],
                    "counts": aux_module["counts"],
                    "records": [_ai_record_payload(record) for record in matched_records],
                }
            )
        auxiliary_context.append(
            {
                "report": _report_context(report),
                "related_modules": aux_modules,
            }
        )

    supporting_evidence = [
        {
            "report_id": report_id,
            "evidence_ref": evidence_ref,
            "finding": catalogs[report_id][evidence_ref],
        }
        for report_id, evidence_ref in sorted(allowed_refs)
        if evidence_ref in catalogs.get(report_id, {})
    ]
    payload = {
        "main_report": _report_context(main),
        "recommendation": {
            "source_id": unit["source_id"],
            "content": unit["content"],
            "original_evidence_refs": unit["evidence_refs"],
        },
        "related_modules": related_modules,
        "related_cross_module_issues": related_issues,
        "related_case_index": related_case_numbers,
        "supporting_evidence": supporting_evidence,
        "auxiliary_reports": auxiliary_context,
        "product_profile": inputs.get("product_profile"),
        "version_ai_context": inputs.get("version_ai_context") or "",
    }
    return payload, allowed_refs, related_case_numbers


def _case_number_is_mentioned(case_number: str, content: str) -> bool:
    if not case_number:
        return False
    if case_number in content:
        return True
    if "-" not in case_number:
        return False
    prefix, suffix = case_number.rsplit("-", 1)
    if not suffix.isdigit():
        return False
    for match in re.finditer(re.escape(prefix), content):
        tail = content[match.end() :]
        sequence = re.match(r"[-0-9/、,，\s]+", tail)
        if sequence and suffix in re.findall(r"\d+", sequence.group(0)):
            return True
    return False


def _recommendation_target_record_refs(unit: dict, payload: dict) -> set[str]:
    """Resolve only records named as regression targets; other cited records remain supporting evidence."""
    content = unit["content"]
    direct_refs = set(unit["record_refs"])
    targets = {
        item["record_ref"]
        for item in payload.get("related_case_index", [])
        if item.get("record_ref") in direct_refs
        and (item["record_ref"] in content or _case_number_is_mentioned(item.get("case_number", ""), content))
        and not _record_is_reference_only(
            content,
            {"ref": item["record_ref"], "case_number": item.get("case_number", "")},
        )
    }
    if not targets and len(direct_refs) == 1:
        targets = set(direct_refs)
    return targets


def _recommendation_needs_ai_review(unit: dict, payload: dict) -> bool:
    """Review ambiguous mappings and diagnose failed/blocked records even when directly mapped."""
    if not unit["module_names"]:
        return False
    related_records = [record for module in payload.get("related_modules", []) for record in module.get("records", [])]
    if any(str(record.get("status") or "").lower() in {"failed", "blocked"} for record in related_records):
        return True
    target_refs = _recommendation_target_record_refs(unit, payload)
    if not target_refs:
        return True
    for module in payload.get("related_modules", []):
        if module.get("ref") not in unit["content"]:
            continue
        module_targets = {
            item["record_ref"]
            for item in payload.get("related_case_index", [])
            if item.get("module") == module.get("name") and item.get("record_ref") in target_refs
        }
        if not module_targets:
            return True
    return False


def _recommendation_is_conditional(content: str) -> bool:
    return bool(
        re.search(
            r"条件式|若|如果|一旦|后续|待.{0,8}确认|确认.{0,8}后|被确认",
            content,
        )
    )


def _record_is_reference_only(content: str, record: dict) -> bool:
    """A passed case explicitly retained as a comparison must not be mislabeled as a retest."""
    needles = [record.get("ref", ""), record.get("case_number", "")]
    for needle in filter(None, needles):
        start = 0
        while True:
            position = content.find(needle, start)
            if position < 0:
                break
            before = content[max(0, position - 32) : position]
            after = content[position + len(needle) : position + len(needle) + 48]
            before = re.split(r"[，,；。;]|record:\d+:\d+", before)[-1]
            after = re.split(r"[，,；。;]|record:\d+:\d+", after)[0]
            window = before + needle + after
            if "对照" in window and any(term in window for term in ("保留", "作为", "对照")):
                return True
            start = position + len(needle)
    return False


def _record_priority(record: dict) -> str:
    status = str(record.get("status") or "").lower()
    if status in {"failed", "blocked"}:
        return "high"
    if status in {"not_executed", "not_run", "skipped"}:
        return "medium"
    return "low"


def _direct_recommendation_cases(unit: dict, inputs: dict, catalogs: dict, payload: dict) -> list[dict]:
    main = inputs["main"]
    main_id = main["report_id"]
    records_by_ref = {
        record["ref"]: (module, record)
        for module in main["facts"].get("modules", [])
        for record in module.get("records", [])
    }
    valid_sources = [
        {"report_id": main_id, "evidence_ref": ref} for ref in unit["evidence_refs"] if ref in catalogs.get(main_id, {})
    ]
    results = []
    for ref in sorted(_recommendation_target_record_refs(unit, payload)):
        pair = records_by_ref.get(ref)
        if pair is None:
            continue
        module, record = pair
        if _record_is_reference_only(unit["content"], record):
            continue
        results.append(
            {
                "module": module["name"],
                "case_number": record["case_number"],
                "record_ref": record["ref"],
                "priority": _record_priority(record),
                "reason": unit["content"],
                "evidence_refs": valid_sources or [{"report_id": main_id, "evidence_ref": ref}],
                "source_recommendation_ids": [unit["source_id"]],
            }
        )
    return results


def _merge_existing_case_drafts(direct: list[dict], reviewed: list[dict]) -> list[dict]:
    """Keep deterministically mapped retests while applying any targeted AI refinement."""
    direct_by_ref = {item["record_ref"]: item for item in direct}
    reviewed_by_ref = {item["record_ref"]: item for item in reviewed}
    merged = []
    for record_ref, item in direct_by_ref.items():
        merged.append({**item, **reviewed_by_ref.pop(record_ref, {})})
    merged.extend(reviewed_by_ref.values())
    return merged


def _recommendation_review_prompt() -> str:
    return (
        "你是资深智能硬件测试负责人。当前只分析一条报告级回归建议及其关联模块、失败记录和证据，"
        "不是重新分析整份报告，也不是重新分析全部模块。"
        "必须先尊重并保留原建议及其触发条件，不得静默删除或把条件式建议变成无条件任务。"
        "已有用例可以覆盖时，返回其真实 module、case_number 和精确 record_ref，复用原定义，不生成重复用例。"
        "但只要关联记录存在 failed 或 blocked，必须进一步开展失败原因排查分析，不能因为已匹配到原用例就停止分析。"
        "先从失败记录的实际结果、步骤、输入、预期结果、模块结论、产品画像和版本上下文提取已确认事实；"
        "若报告没有给出根因，应把根因标记为未知，并提出有上下文依据、可通过测试逐项验证的可能原因。"
        "例如，长时间录制失败可在产品确实具备相应存储/供电能力且证据支持时，"
        "考虑设备剩余存储、电量、TF 卡空间与读写状态、"
        "录制进程卡死或异常退出、日志异常、异常中断后的文件完整性等诊断方向；这些只能作为待验证假设，绝不能写成已确认根因。"
        "逐项检查输入中的 case_inventory、source_catalog 和原用例定义，避免把已有覆盖场景重复生成；"
        "case_inventory 若标记为不完整，不得据此断言某场景不存在。"
        "只有现有用例没有覆盖、且报告失败证据与产品上下文足以支持独立验证时，才提出 new_case_targets。"
        "每个 new_case_target 必须对应一个独立、可执行、可判定的诊断场景；"
        "不同故障假设应拆成不同目标，不能合并成笼统的“全面检查”。"
        "coverage_gap 说明现有覆盖缺口；reason 说明为什么要做这项诊断、它试图区分哪种可能原因；"
        "证据不足时放入 review_notes，不得为凑数量生成用例。"
        "新增目标必须引用至少一条实际失败/受阻记录或直接支持该诊断方向的 supporting_evidence。"
        "输出给用户阅读的文字必须使用自然、专业的中文，不得包含 module:1、record:1:0、evidence_ref 等内部编号，"
        "也不得把 video_frame_rate、video_frame_drop 等程序变量名直接展示给用户。"
        "不得把可能原因写成事实，不得编造硬件能力、接口、阈值或日志内容。"
        "若原建议与事实冲突、证据不足或无法判断，assessment 选择 insufficient_evidence 或 adjusted，"
        "并在 review_notes 中解释原因。"
        "所有 evidence_refs 必须来自本次输入中的 supporting_evidence 或原建议证据。"
        "只返回符合以下 JSON Schema 的对象："
        + json.dumps(RegressionRecommendationReviewOutput.model_json_schema(), ensure_ascii=False)
    )


def _validate_recommendation_review_output(
    raw: dict,
    unit: dict,
    inputs: dict,
    catalogs: dict,
    allowed_refs: set[tuple[int, str]],
) -> dict:
    output = RegressionRecommendationReviewOutput.model_validate(raw)
    main_id = inputs["main"]["report_id"]
    related_modules = set(unit["module_names"])
    existing = []
    for item in output.existing_case_recommendations:
        if item.module not in related_modules:
            raise ValueError(f"增量核验返回了无关模块的已有用例：{item.module}")
        if any((ref.report_id, ref.evidence_ref) not in allowed_refs for ref in item.evidence_refs):
            raise ValueError("增量核验引用了当前建议上下文之外的证据")
        data = item.model_copy(update={"source_recommendation_ids": [unit["source_id"]]})
        existing.extend(_validate_existing_drafts([data], inputs, catalogs))

    main_modules = {item["name"]: item for item in inputs["main"]["facts"].get("modules", [])}
    module_by_ref = {item["ref"]: item["name"] for item in inputs["main"]["facts"].get("modules", [])}
    record_module_by_ref = {
        record["ref"]: module["name"]
        for module in inputs["main"]["facts"].get("modules", [])
        for record in module.get("records", [])
    }
    targets = []
    for target in output.new_case_targets:
        if any((ref.report_id, ref.evidence_ref) not in allowed_refs for ref in target.evidence_refs):
            raise ValueError("新增回归目标引用了当前建议上下文之外的证据")
        _validate_refs(target.evidence_refs, catalogs, require_main=True, main_id=main_id)
        cited_modules = {
            module_by_ref.get(ref.evidence_ref) or record_module_by_ref.get(ref.evidence_ref)
            for ref in target.evidence_refs
            if ref.report_id == main_id
        } - {None}
        cited_record_refs = {
            ref.evidence_ref
            for ref in target.evidence_refs
            if ref.report_id == main_id and ref.evidence_ref in record_module_by_ref
        }
        if not cited_record_refs:
            raise ValueError("新增回归目标必须引用至少一条可定位的原用例记录")
        if target.module == "跨模块":
            if len(cited_modules) < 2 or not cited_modules.issubset(related_modules):
                raise ValueError("增量新增目标只有在当前建议的多个关联模块均有证据时才能标记为跨模块")
        elif target.module not in related_modules or cited_modules != {target.module}:
            raise ValueError(f"增量新增目标模块与当前建议证据不一致：{target.module}")
        if target.module != "跨模块":
            module = main_modules[target.module]
            for record in module.get("records", []):
                if record["title"].strip() == target.title.strip() and any(
                    ref.report_id == main_id and ref.evidence_ref == record["ref"] for ref in target.evidence_refs
                ):
                    raise ValueError("增量新增目标与报告中已有用例完全重合，不得重复创建")
        targets.append(target.model_dump())

    notes = []
    for note in output.review_notes:
        if any((ref.report_id, ref.evidence_ref) not in allowed_refs for ref in note.evidence_refs):
            raise ValueError("增量评审提示引用了当前建议上下文之外的证据")
        _validate_refs(note.evidence_refs, catalogs, require_main=True, main_id=main_id)
        notes.append(note.model_dump())
    return {
        "assessment": output.assessment,
        "assessment_note": output.assessment_note,
        "existing_case_recommendations": existing,
        "new_case_targets": targets,
        "review_notes": notes,
    }


def _process_recommendation_unit(
    unit: dict,
    inputs: dict,
    catalogs: dict,
    request_json,
    *,
    is_mock: bool,
    preserve_current: bool = False,
) -> dict:
    main_id = inputs["main"]["report_id"]
    main_catalog = catalogs.get(main_id, {})
    valid_refs = [ref for ref in unit["evidence_refs"] if ref in main_catalog]
    invalid_refs = [ref for ref in unit["evidence_refs"] if ref not in main_catalog]
    payload, allowed_refs, related_case_index = _recommendation_payload(unit, inputs, catalogs)
    conditional = _recommendation_is_conditional(unit["content"])
    inherited = {
        "source_id": unit["source_id"],
        "content": unit["content"],
        "status": "condition_pending" if conditional else "inherited",
        "assessment_note": (
            "原建议包含触发条件；报告快照未证明该条件已经发生，因此保留条件，不自动转为当前无条件执行项。"
            if conditional
            else "原建议及其证据已继承，未发现需要改变原意的确定性问题。"
        ),
        "evidence_refs": list(unit["evidence_refs"]),
        "related_case_numbers": list(dict.fromkeys(item["case_number"] for item in related_case_index)),
        "sources": [{"report_id": main_id, "evidence_ref": ref} for ref in valid_refs],
    }
    existing = []
    targets = []
    notes = []
    ai_call_count = 0

    if invalid_refs:
        inherited["status"] = "review_required"
        inherited["assessment_note"] = (
            f"以下原始证据引用无法在主报告冻结快照中定位，原建议已保留但不能据此生成用例：{'、'.join(invalid_refs)}"
        )
    elif not unit["module_names"]:
        inherited["status"] = "review_required"
        inherited["assessment_note"] = "原建议引用没有映射到可核验的模块或用例记录；保留原文，暂不推断回归对象。"
    elif _recommendation_needs_ai_review(unit, payload):
        direct_existing = _direct_recommendation_cases(unit, inputs, catalogs, payload)
        if is_mock or request_json is None:
            existing.extend(direct_existing)
            inherited["status"] = "review_required"
            inherited["assessment_note"] = (
                "该建议需要针对性判断；当前为 Mock/无模型调用环境，未模拟专业判断，原建议及证据完整保留。"
            )
        else:
            calls_before = getattr(request_json, "call_count", 0)
            try:
                raw = request_json(
                    "intelligent_regression_review",
                    _recommendation_review_prompt(),
                    payload,
                )
                ai_call_count = getattr(request_json, "call_count", calls_before) - calls_before
                reviewed = _validate_recommendation_review_output(raw, unit, inputs, catalogs, allowed_refs)
                existing.extend(
                    _merge_existing_case_drafts(
                        direct_existing,
                        reviewed["existing_case_recommendations"],
                    )
                )
                targets.extend(reviewed["new_case_targets"])
                notes.extend(reviewed["review_notes"])
                if reviewed["assessment"] == "insufficient_evidence":
                    inherited["status"] = "review_required"
                elif reviewed["assessment"] == "adjusted":
                    inherited["status"] = "adjusted"
                inherited["assessment_note"] = reviewed["assessment_note"]
                if reviewed["assessment"] == "insufficient_evidence" and not notes:
                    notes.append(
                        {
                            "content": reviewed["assessment_note"],
                            "evidence_refs": [{"report_id": main_id, "evidence_ref": valid_refs[0]}],
                        }
                    )
            except (SiliconFlowError, ValidationError, ValueError, TypeError) as error:
                if preserve_current:
                    raise
                existing.extend(direct_existing)
                ai_call_count = getattr(request_json, "call_count", calls_before) - calls_before
                inherited["status"] = "review_required"
                inherited["assessment_note"] = (
                    f"必要的增量核验未完成：{str(error)[:500]}。原建议和已核验证据已保留，不生成未经确认的新用例。"
                )
                if valid_refs:
                    notes.append(
                        {
                            "content": inherited["assessment_note"],
                            "evidence_refs": [{"report_id": main_id, "evidence_ref": valid_refs[0]}],
                        }
                    )
    else:
        existing.extend(_direct_recommendation_cases(unit, inputs, catalogs, payload))

    return {
        "inherited_recommendation": inherited,
        "existing_case_recommendations": existing,
        "new_case_targets": targets,
        "review_notes": notes,
        "ai_call_count": ai_call_count,
    }


def _validate_recommendation_checkpoint(unit: dict, value: dict, inputs: dict, catalogs: dict) -> dict:
    inherited = value.get("inherited_recommendation") if isinstance(value, dict) else None
    if not isinstance(inherited, dict):
        raise ValueError(f"回归建议检查点缺少原始建议：{unit['source_id']}")
    if (
        inherited.get("source_id") != unit["source_id"]
        or inherited.get("content") != unit["content"]
        or inherited.get("evidence_refs") != unit["evidence_refs"]
    ):
        raise ValueError(f"回归建议检查点与当前主报告原建议不一致：{unit['source_id']}")
    valid_refs = [ref for ref in unit["evidence_refs"] if ref in catalogs.get(inputs["main"]["report_id"], {})]
    expected_sources = [{"report_id": inputs["main"]["report_id"], "evidence_ref": ref} for ref in valid_refs]
    if inherited.get("sources", []) != expected_sources:
        raise ValueError(f"回归建议检查点的原始证据映射不一致：{unit['source_id']}")
    assessment = (
        "adjusted"
        if inherited.get("status") == "adjusted"
        else "insufficient_evidence"
        if inherited.get("status") == "review_required"
        else "aligned"
    )
    _, allowed_refs, _ = _recommendation_payload(unit, inputs, catalogs)
    validated = _validate_recommendation_review_output(
        {
            "assessment": assessment,
            "assessment_note": inherited.get("assessment_note") or "已继承原报告建议。",
            "existing_case_recommendations": value.get("existing_case_recommendations", []),
            "new_case_targets": value.get("new_case_targets", []),
            "review_notes": value.get("review_notes", []),
        },
        unit,
        inputs,
        catalogs,
        allowed_refs,
    )
    value["existing_case_recommendations"] = validated["existing_case_recommendations"]
    value["new_case_targets"] = validated["new_case_targets"]
    value["review_notes"] = validated["review_notes"]
    return value


def _merge_recommendation_targets(items: list[dict]) -> list[dict]:
    merged: dict[tuple[str, str, str], dict] = {}
    priority_rank = {"low": 0, "medium": 1, "high": 2}
    for item in items:
        key = (item["module"], item["title"].strip().casefold(), item["test_item"].strip().casefold())
        current = merged.get(key)
        if current is None:
            merged[key] = dict(item)
            continue
        for field in ("reason", "coverage_gap"):
            current[field] = "；".join(dict.fromkeys([current[field], item[field]]))[:2000]
        current["evidence_refs"] = list(
            {
                (ref["report_id"], ref["evidence_ref"]): ref
                for ref in [*current["evidence_refs"], *item["evidence_refs"]]
            }.values()
        )
        if priority_rank[item["priority"]] > priority_rank[current["priority"]]:
            current["priority"] = item["priority"]
    return list(merged.values())


def _fallback_main_evidence(catalogs: dict[int, dict[str, str]], main_id: int) -> list[dict]:
    catalog = catalogs.get(main_id, {})
    ref = "stage_progress" if "stage_progress" in catalog else next(iter(catalog), None)
    return [{"report_id": main_id, "evidence_ref": ref}] if ref else []


def _build_auxiliary_comparison(inputs: dict, catalogs: dict, units: list[dict]) -> dict | None:
    if not inputs["auxiliary"]:
        return None
    main = inputs["main"]
    main_id = main["report_id"]
    main_modules = {item["name"]: item for item in main["facts"].get("modules", [])}
    related_names = list(dict.fromkeys(name for unit in units for name in unit["module_names"]))
    main_record_refs = {ref for unit in units for ref in unit["record_refs"]}
    refs = []
    comparisons = []
    for report in inputs["auxiliary"]:
        auxiliary_id = report["report_id"]
        aux_modules = {item["name"]: item for item in report["facts"].get("modules", [])}
        for name in related_names:
            main_module = main_modules.get(name)
            aux_module = aux_modules.get(name)
            if main_module is None or aux_module is None:
                continue
            main_records = [item for item in main_module.get("records", []) if item["ref"] in main_record_refs]
            refs.extend(
                [
                    {"report_id": main_id, "evidence_ref": main_module["ref"]},
                    {"report_id": auxiliary_id, "evidence_ref": aux_module["ref"]},
                ]
            )
            aux_by_case = {
                (item.get("case_number"), item.get("source")): item for item in aux_module.get("records", [])
            }
            for main_record in main_records:
                aux_record = aux_by_case.get((main_record.get("case_number"), main_record.get("source")))
                if aux_record is None:
                    continue
                refs.extend(
                    [
                        {"report_id": main_id, "evidence_ref": main_record["ref"]},
                        {"report_id": auxiliary_id, "evidence_ref": aux_record["ref"]},
                    ]
                )
                if main_record.get("status") != aux_record.get("status") or main_record.get(
                    "message"
                ) != aux_record.get("message"):
                    comparisons.append(
                        f"{name}/{main_record['case_number']}：主报告状态 {main_record.get('status')}，"
                        f"辅助报告状态 {aux_record.get('status')}；仅据冻结记录差异提示核对，不推断代码变更。"
                    )
    if not refs:
        main_ref = _fallback_main_evidence(catalogs, main_id)
        aux_ref = _fallback_main_evidence(catalogs, inputs["auxiliary"][0]["report_id"])
        refs = [*main_ref, *aux_ref]
    unique_refs = list(
        {
            (item["report_id"], item["evidence_ref"]): item
            for item in refs
            if item["evidence_ref"] in catalogs.get(item["report_id"], {})
        }.values()
    )[:30]
    if not unique_refs:
        return None
    content = (
        "；".join(comparisons)
        if comparisons
        else (
            "已选择辅助报告，但在本轮继承建议关联范围内未发现可直接比较的同名用例结果差异；"
            "不据此推断产品功能或代码发生变化。"
        )
    )
    return {"content": content, "evidence_refs": unique_refs}


def _build_inherited_global_output(
    processed: list[dict],
    units: list[dict],
    inputs: dict,
    catalogs: dict,
    *,
    is_mock: bool,
) -> dict:
    main_id = inputs["main"]["report_id"]
    inherited = [item["inherited_recommendation"] for item in processed]
    existing_raw = [draft for item in processed for draft in item.get("existing_case_recommendations", [])]
    existing = _validate_existing_drafts(
        [RegressionExistingCaseDraft.model_validate(item) for item in existing_raw],
        inputs,
        catalogs,
    )
    targets = _merge_recommendation_targets(
        [target for item in processed for target in item.get("new_case_targets", [])]
    )
    notes_by_content: dict[str, dict] = {}
    for item in processed:
        for note in item.get("review_notes", []):
            content = note["content"]
            current = notes_by_content.get(content)
            if current is None:
                notes_by_content[content] = {
                    "content": content,
                    "evidence_refs": list(note["evidence_refs"]),
                }
            else:
                current["evidence_refs"] = list(
                    {
                        (ref["report_id"], ref["evidence_ref"]): ref
                        for ref in [*current["evidence_refs"], *note["evidence_refs"]]
                    }.values()
                )
    notes = list(notes_by_content.values())

    all_refs = []
    for item in inherited:
        all_refs.extend(item.get("sources", []))
    if not all_refs:
        all_refs = _fallback_main_evidence(catalogs, main_id)
    all_refs = list(
        {
            (ref["report_id"], ref["evidence_ref"]): ref
            for ref in all_refs
            if ref["evidence_ref"] in catalogs.get(ref["report_id"], {})
        }.values()
    )
    if not all_refs:
        raise ValueError("主报告冻结快照没有可用于回归结果追溯的有效证据引用")
    section_refs = all_refs[:30]
    inherited_count = len(inherited)
    conditional_count = sum(item["status"] == "condition_pending" for item in inherited)
    review_count = sum(item["status"] == "review_required" for item in inherited)
    adjusted_count = sum(item["status"] == "adjusted" for item in inherited)
    ai_call_count = sum(item.get("ai_call_count", 0) for item in processed)
    if inherited_count:
        necessity = (
            f"已完整继承主报告中的 {inherited_count} 条回归建议。"
            f"其中 {conditional_count} 条保留原触发条件，{review_count} 条需要进一步核验，"
            f"{adjusted_count} 条经过针对性核验后标记为修正建议；未将条件式建议自动变成无条件执行任务。"
        )
        impact = (
            "本轮以每条原建议的 evidence_refs 为入口核验冻结报告事实，并定位其关联模块和原用例；"
            "不重新对整份报告的全部模块和记录进行模型分析。"
        )
        strategy = (
            f"优先复用并复测 {len(existing)} 条可精确定位的原用例；"
            f"仅在必要的增量核验确认独立覆盖缺口后才生成新增目标（当前确认 {len(targets)} 项）。"
        )
        readiness = (
            "执行前应逐条确认原建议中的版本变更或问题触发条件是否成立，并核对目标软件版本、设备、环境、配置和原用例输入；"
            "报告未提供的阈值与产品约束仍需依据正式规格确认。"
        )
    else:
        necessity = "主报告没有已生成的回归建议；本轮不把一般风险、测试方向或阶段建议自动转换为回归任务。"
        impact = "本轮仅核验主报告冻结快照中可用的总体事实，没有足够依据推导具体回归对象。"
        strategy = "当前没有可直接继承的回归建议，也没有经证据确认的新增覆盖缺口；不生成重复或猜测性的回归用例。"
        readiness = "如后续版本发生明确变更，请先补充相应报告级回归建议或可核验事实，再制定定向回归范围。"

    modules = list(dict.fromkeys(name for unit in units for name in unit["module_names"]))
    modules = list(
        dict.fromkeys(
            [
                *modules,
                *(item["module"] for item in existing),
                *(item["module"] for item in targets),
            ]
        )
    )
    return {
        "analysis_sections": {
            "regression_necessity": {"content": necessity, "evidence_refs": section_refs},
            "impact_analysis": {"content": impact, "evidence_refs": section_refs},
            "execution_strategy": {"content": strategy, "evidence_refs": section_refs},
            "execution_readiness": {"content": readiness, "evidence_refs": section_refs},
        },
        "key_changes": _build_auxiliary_comparison(inputs, catalogs, units),
        "summary": (
            f"已继承 {inherited_count} 条报告回归建议，定位 {len(existing)} 条已有用例复测建议，"
            f"形成 {len(targets)} 个新增回归目标；{conditional_count} 条保留条件，"
            f"{review_count} 条待核验，执行了 {ai_call_count} 次必要增量 AI 调用。"
        ),
        "modules": modules,
        "inherited_recommendations": inherited,
        "existing_case_recommendations": existing,
        "new_case_targets": targets,
        "review_notes": notes,
        "candidates": [],
        "deferred_targets": [],
        "ai_call_count": ai_call_count,
        "analysis_mode": "mock" if is_mock else ("incremental_ai" if ai_call_count else "inheritance_only"),
    }


def _current_row(connection, project_id: int):
    return connection.execute(
        "SELECT * FROM current_regression_recommendations WHERE project_id = ?", (project_id,)
    ).fetchone()


def _attach_manual_applications(connection: sqlite3.Connection, result: RegressionResult) -> None:
    rows = connection.execute(
        """
        SELECT application.recommendation_kind, application.recommendation_id,
               application.target_product_version_id, version.version AS target_product_version,
               application.source_test_case_id, source.case_number, application.applied_at,
               application.target_test_group_id,
               EXISTS(SELECT 1 FROM test_group_source_cases member
                      WHERE member.test_group_id = application.target_test_group_id
                        AND member.source_test_case_id = application.source_test_case_id) AS in_group
        FROM regression_manual_applications application
        JOIN product_versions version ON version.id = application.target_product_version_id
        JOIN source_test_cases source ON source.id = application.source_test_case_id
        WHERE application.invocation_id = ?
        """,
        (result.invocation_id,),
    ).fetchall()
    applications = {
        (row["recommendation_kind"], row["recommendation_id"]): RegressionApplicationSummary(
            target_product_version_id=row["target_product_version_id"],
            target_product_version=row["target_product_version"],
            source_test_case_id=row["source_test_case_id"],
            case_number=row["case_number"],
            applied_at=row["applied_at"],
            target_test_group_id=row["target_test_group_id"],
            test_group_status=(
                ("added" if row["in_group"] else "failed") if row["target_test_group_id"] is not None else None
            ),
        )
        for row in rows
    }
    failures = {(failure.kind, failure.id): failure for failure in result.application_failures}
    result.existing_case_recommendations = [
        item.model_copy(
            update={
                "application": applications.get(("existing", item.id)),
                "application_failure": failures.get(("existing", item.id)),
            }
        )
        for item in result.existing_case_recommendations
    ]
    result.candidates = [
        item.model_copy(
            update={
                "application": applications.get(("new", item.id)),
                "application_failure": failures.get(("new", item.id)),
            }
        )
        for item in result.candidates
    ]


def _attach_automation_applications(connection: sqlite3.Connection, result: RegressionResult) -> None:
    rows = connection.execute(
        """
        SELECT application.recommendation_kind, application.recommendation_id,
               application.target_product_version_id, version.version AS target_product_version,
               application.source_test_case_id, source.case_number, application.applied_at,
               application.target_test_group_id, application.test_group_added_at,
               automation.id AS automation_test_case_id, automation.case_number AS automation_case_number,
               automation.validation_status, automation.validation_message,
               automation.manual_review_status, automation.manual_reviewed_at, automation.manual_review_source
        FROM regression_automation_applications application
        JOIN product_versions version ON version.id = application.target_product_version_id
        JOIN source_test_cases source ON source.id = application.source_test_case_id
        JOIN automation_test_cases automation ON automation.id = application.automation_test_case_id
        WHERE application.invocation_id = ?
        """,
        (result.invocation_id,),
    ).fetchall()
    applications = {
        (row["recommendation_kind"], row["recommendation_id"]): RegressionApplicationSummary(
            target_product_version_id=row["target_product_version_id"],
            target_product_version=row["target_product_version"],
            source_test_case_id=row["source_test_case_id"],
            case_number=row["case_number"],
            applied_at=row["applied_at"],
            automation_test_case_id=row["automation_test_case_id"],
            automation_case_number=row["automation_case_number"],
            validation_status=row["validation_status"],
            validation_message=row["validation_message"],
            manual_review_status=row["manual_review_status"],
            manual_reviewed_at=row["manual_reviewed_at"],
            manual_review_source=row["manual_review_source"],
            target_test_group_id=row["target_test_group_id"],
            test_group_status=(
                (
                    "added"
                    if row["test_group_added_at"]
                    else "pending_validation"
                    if row["validation_status"] != "passed"
                    else "failed"
                )
                if row["target_test_group_id"] is not None
                else None
            ),
        )
        for row in rows
    }
    result.existing_case_recommendations = [
        item.model_copy(update={"application": applications.get(("existing", item.id)) or item.application})
        for item in result.existing_case_recommendations
    ]
    result.candidates = [
        item.model_copy(update={"application": applications.get(("new", item.id)) or item.application})
        for item in result.candidates
    ]


def _read_current(connection, project_id: int) -> dict:
    row = _current_row(connection, project_id)
    if row is None:
        return {"project_id": project_id, "result": None}

    result = RegressionResult.model_validate_json(row["payload"])
    _attach_manual_applications(connection, result)
    _attach_automation_applications(connection, result)
    for recommendation in [*result.existing_case_recommendations, *result.candidates]:
        application = recommendation.application
        if application is None or application.target_test_group_id is None:
            continue
        if application.test_group_status != "failed":
            if recommendation.application_failure and recommendation.application_failure.target_test_group_id:
                recommendation.application_failure = None
            continue
        if recommendation.application_failure is None:
            recommendation.application_failure = RegressionApplicationFailure(
                kind="new" if isinstance(recommendation, RegressionCandidate) else "existing",
                id=recommendation.id,
                target_product_version_id=application.target_product_version_id,
                target_product_version=application.target_product_version,
                target_test_group_id=application.target_test_group_id,
                source_test_case_id=application.source_test_case_id,
                automation_test_case_id=application.automation_test_case_id,
                failure_stage="测试组关系写入",
                message="正式资产已保存，尚未完成测试组关系写入。",
                source_record_created=True,
                automation_record_created=application.automation_test_case_id is not None,
                next_step="重试加入原测试组，仅补写未完成关系。",
                failed_at=application.applied_at,
            )

    try:
        inputs, _ = load_inputs(connection, result.main_report_id, result.auxiliary_report_ids)
        # Refresh only the presentation summary when the frozen source inputs still match.
        # This updates already-persisted G05 results without another AI call or changing cases.
        if _digest(inputs) == result.input_fingerprint:
            result.summary = _build_user_facing_summary(inputs["main"])
    except (HTTPException, ValueError, TypeError, KeyError, AttributeError):
        # Keep the saved result readable if a historical source report is no longer available.
        pass
    return {"project_id": project_id, "result": result}


def _report_project(connection, report_id: int) -> int:
    row = connection.execute(
        """SELECT v.project_id FROM online_reports r
           JOIN product_versions v ON v.id = r.product_version_id WHERE r.id = ?""",
        (report_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "主报告不存在")
    return int(row["project_id"])


@router.get("/api/test-groups/{group_id}/intelligent-regression/current")
def current_regression_for_group(group_id: int) -> dict:
    with open_database() as connection:
        row = connection.execute(
            """SELECT v.project_id FROM test_groups g
               JOIN product_versions v ON v.id = g.product_version_id WHERE g.id = ?""",
            (group_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "测试组不存在")
        return _read_current(connection, int(row["project_id"]))


@router.get(REPORT_ROUTE + "/current")
def current_regression_for_report(report_id: int) -> dict:
    with open_database() as connection:
        return _read_current(connection, _report_project(connection, report_id))


def _manual_application_target(
    result: RegressionResult, item: RegressionManualApplyItem
) -> tuple[RegressionCandidate | RegressionExistingCase, dict[str, str]]:
    if item.kind == "existing":
        recommendation = next(
            (value for value in result.existing_case_recommendations if value.id == item.id),
            None,
        )
    else:
        recommendation = next((value for value in result.candidates if value.id == item.id), None)
    if recommendation is None:
        raise HTTPException(422, f"所选回归建议不存在：{item.kind} #{item.id}")
    if recommendation.case_type != "manual":
        raise HTTPException(422, f"所选建议不是人工用例，不能通过 T18 写入：{item.kind} #{item.id}")
    if item.kind == "new" and recommendation.completion_status != "ready":
        raise HTTPException(409, f"所选建议尚未达到可执行状态：{recommendation.title}")

    values = {
        "title": recommendation.title,
        "priority": {"high": "高", "medium": "中", "low": "低"}[recommendation.priority],
        "preconditions": recommendation.preconditions,
        "input": recommendation.input,
        "steps": recommendation.steps,
        "expected_result": recommendation.expected_result,
        "test_type": "回归测试",
        "module": recommendation.module,
        "test_item": recommendation.test_item or recommendation.title,
    }
    required = ("title", "module", "test_item", "preconditions", "input", "steps", "expected_result")
    missing = [field for field in required if not values[field].strip()]
    if missing:
        raise HTTPException(
            422,
            f"所选人工建议缺少正式用例必填内容（{', '.join(missing)}），未执行任何写入",
        )
    return recommendation, values


def _automation_application_target(
    result: RegressionResult, item: RegressionManualApplyItem
) -> tuple[RegressionCandidate | RegressionExistingCase, dict[str, str]]:
    if item.kind == "existing":
        recommendation = next(
            (value for value in result.existing_case_recommendations if value.id == item.id),
            None,
        )
    else:
        recommendation = next((value for value in result.candidates if value.id == item.id), None)
    if recommendation is None:
        raise HTTPException(422, f"所选回归建议不存在：{item.kind} #{item.id}")
    if recommendation.case_type != "automation":
        raise HTTPException(422, f"所选建议不是自动化用例，不能通过 T19 写入：{item.kind} #{item.id}")
    if item.kind == "new" and recommendation.completion_status != "ready":
        raise HTTPException(409, f"所选自动化建议尚未达到可执行状态：{recommendation.title}")

    values = {
        "title": recommendation.title,
        "priority": {"high": "高", "medium": "中", "low": "低"}[recommendation.priority],
        "preconditions": getattr(recommendation, "preconditions", "") or "",
        "input": getattr(recommendation, "input", "") or "",
        "steps": getattr(recommendation, "steps", "") or "",
        "expected_result": getattr(recommendation, "expected_result", "") or "",
        "test_type": "回归测试",
        "module": recommendation.module,
        "test_item": getattr(recommendation, "test_item", "") or recommendation.title,
    }
    required = ("title", "module", "test_item", "preconditions", "input", "steps", "expected_result")
    missing = [field for field in required if not values[field].strip()]
    if missing:
        raise HTTPException(
            422,
            f"所选自动化建议缺少正式来源用例必填内容（{', '.join(missing)}），未执行任何写入",
        )
    return recommendation, values


def _generated_regression_case_number(connection: sqlite3.Connection, version_id: int, source_case_id: int) -> str:
    base = f"REG-{source_case_id:06d}"
    candidate = base
    suffix = 1
    while connection.execute(
        "SELECT 1 FROM source_test_cases WHERE product_version_id = ? AND case_number = ? LIMIT 1",
        (version_id, candidate),
    ).fetchone():
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def _update_manual_application_failure(
    connection: sqlite3.Connection,
    current: sqlite3.Row,
    item: RegressionManualApplyItem,
    failure: dict | None,
) -> None:
    write_application_failure(connection, current, item.kind, item.id, failure)


def _apply_one_manual_recommendation(
    *,
    project_id: int,
    invocation_id: str,
    main_report_id: int,
    target_version_id: int,
    target_version: str,
    item: RegressionManualApplyItem,
    recommendation: RegressionCandidate | RegressionExistingCase,
    values: dict[str, str],
    target_test_group_id: int | None = None,
) -> dict:
    timestamp = datetime.now(UTC).isoformat()
    stage = "数据库事务"
    try:
        with open_database() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = _current_row(connection, project_id)
            if current is None or current["invocation_id"] != invocation_id:
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "failed",
                    "target_product_version_id": target_version_id,
                    "target_product_version": target_version,
                    "source_test_case_id": None,
                    "case_number": None,
                    "applied_at": None,
                    "failed_at": timestamp,
                    "failure_stage": "应用前校验",
                    "source_record_created": False,
                    "next_step": "当前建议已更新，请刷新页面后重新选择最新建议。",
                    "message": "当前回归建议已更新，本条未写入",
                }

            target = connection.execute(
                "SELECT id, project_id, version FROM product_versions WHERE id = ?",
                (target_version_id,),
            ).fetchone()
            if target is None or target["project_id"] != project_id:
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "failed",
                    "target_product_version_id": target_version_id,
                    "target_product_version": target_version,
                    "source_test_case_id": None,
                    "case_number": None,
                    "applied_at": None,
                    "failed_at": timestamp,
                    "failure_stage": "应用前校验",
                    "source_record_created": False,
                    "next_step": "目标产品版本已不存在或归属发生变化，请刷新项目版本后重新选择。",
                    "message": "目标产品版本已不存在或不属于当前项目，本条未写入",
                }

            previous = connection.execute(
                """
                SELECT application.target_product_version_id, version.version AS target_product_version,
                       application.source_test_case_id, source.case_number, application.applied_at
                FROM regression_manual_applications application
                JOIN product_versions version ON version.id = application.target_product_version_id
                JOIN source_test_cases source ON source.id = application.source_test_case_id
                WHERE application.project_id = ? AND application.invocation_id = ?
                  AND application.recommendation_kind = ? AND application.recommendation_id = ?
                """,
                (project_id, invocation_id, item.kind, item.id),
            ).fetchone()
            if previous is not None:
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "already_applied",
                    "target_product_version_id": previous["target_product_version_id"],
                    "target_product_version": previous["target_product_version"],
                    "source_test_case_id": previous["source_test_case_id"],
                    "case_number": previous["case_number"],
                    "applied_at": previous["applied_at"],
                    "failed_at": None,
                    "failure_stage": None,
                    "source_record_created": True,
                    "next_step": "",
                    "message": f"此前已加入版本 {previous['target_product_version']}，未重复创建",
                }

            savepoint = "regression_manual_apply"
            connection.execute(f"SAVEPOINT {savepoint}")
            try:
                stage = "来源用例创建"
                source_case_columns = (
                    "product_version_id",
                    "import_record_id",
                    "case_number",
                    "title",
                    "priority",
                    "preconditions",
                    "input",
                    "steps",
                    "expected_result",
                    "test_type",
                    "module",
                    "test_item",
                    "test_result",
                    "test_record",
                    "pre_test_notes",
                    "planned_execution_time",
                    "attachment",
                    "software_version",
                    "source_import_deleted",
                    "created_at",
                )
                source_case_values = (
                    target_version_id,
                    None,
                    "REG-PENDING",
                    values["title"],
                    values["priority"],
                    values["preconditions"],
                    values["input"],
                    values["steps"],
                    values["expected_result"],
                    "回归测试",
                    values["module"],
                    values["test_item"],
                    "",
                    "",
                    "",
                    "",
                    "",
                    values["software_version"],
                    0,
                    timestamp,
                )
                cursor = connection.execute(
                    f"INSERT INTO source_test_cases ({', '.join(source_case_columns)}) "
                    f"VALUES ({', '.join('?' for _ in source_case_columns)})",
                    source_case_values,
                )
                source_case_id = cursor.lastrowid
                if source_case_id is None:
                    raise sqlite3.DatabaseError("来源用例 ID 未生成")

                stage = "来源用例编号生成"
                case_number = _generated_regression_case_number(connection, target_version_id, source_case_id)
                connection.execute(
                    "UPDATE source_test_cases SET case_number = ? WHERE id = ?",
                    (case_number, source_case_id),
                )

                stage = "建议来源映射写入"
                connection.execute(
                    """
                    INSERT INTO regression_manual_applications
                        (project_id, invocation_id, main_report_id, recommendation_kind,
                         recommendation_id, target_product_version_id, source_test_case_id,
                         source_case_number, recommendation_snapshot, applied_at, target_test_group_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id,
                        invocation_id,
                        main_report_id,
                        item.kind,
                        item.id,
                        target_version_id,
                        source_case_id,
                        getattr(recommendation, "case_number", ""),
                        json.dumps(recommendation.model_dump(mode="json"), ensure_ascii=False),
                        timestamp,
                        target_test_group_id,
                    ),
                )

                stage = "项目更新时间写入"
                connection.execute(
                    "UPDATE projects SET updated_at = ? WHERE id = ?",
                    (timestamp, project_id),
                )

                stage = "失败状态清理"
                _update_manual_application_failure(connection, current, item, None)
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            except sqlite3.Error as error:
                connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                detail = str(error).strip() or "数据库操作异常"
                failure = RegressionApplicationFailure(
                    kind=item.kind,
                    id=item.id,
                    target_product_version_id=target_version_id,
                    target_product_version=target_version,
                    target_test_group_id=target_test_group_id,
                    failure_stage=stage,
                    message=f"{stage}失败：{detail}。本条来源用例已回滚，未创建正式记录。",
                    source_record_created=False,
                    next_step="检查数据库或连接问题后，重新选择本条建议并重试。",
                    failed_at=timestamp,
                )
                _update_manual_application_failure(connection, current, item, failure.model_dump(mode="json"))
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "failed",
                    "target_product_version_id": target_version_id,
                    "target_product_version": target_version,
                    "source_test_case_id": None,
                    "case_number": None,
                    "applied_at": None,
                    "failed_at": timestamp,
                    "failure_stage": failure.failure_stage,
                    "source_record_created": failure.source_record_created,
                    "next_step": failure.next_step,
                    "message": failure.message,
                }

            return {
                "kind": item.kind,
                "id": item.id,
                "status": "applied",
                "target_product_version_id": target_version_id,
                "target_product_version": target["version"],
                "source_test_case_id": source_case_id,
                "case_number": case_number,
                "applied_at": timestamp,
                "failed_at": None,
                "failure_stage": None,
                "source_record_created": True,
                "next_step": "",
                "message": f"已新增到版本 {target['version']}",
            }
    except sqlite3.Error as error:
        detail = str(error).strip() or "数据库事务异常"
        return {
            "kind": item.kind,
            "id": item.id,
            "status": "failed",
            "target_product_version_id": target_version_id,
            "target_product_version": target_version,
            "source_test_case_id": None,
            "case_number": None,
            "applied_at": None,
            "failed_at": timestamp,
            "failure_stage": "数据库事务",
            "source_record_created": False,
            "next_step": "检查数据库连接与事务状态后，重新选择本条建议并重试。",
            "message": f"数据库事务失败：{detail}；未确认创建正式来源用例。",
        }


def _apply_one_automation_recommendation(
    *,
    project_id: int,
    invocation_id: str,
    main_report_id: int,
    target_version_id: int,
    target_version: str,
    item: RegressionManualApplyItem,
    recommendation: RegressionCandidate | RegressionExistingCase,
    values: dict[str, str],
    target_test_group_id: int | None = None,
) -> dict:
    timestamp = datetime.now(UTC).isoformat()
    stage = "数据库事务"
    try:
        with open_database() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = _current_row(connection, project_id)
            if current is None or current["invocation_id"] != invocation_id:
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "failed",
                    "target_product_version_id": target_version_id,
                    "target_product_version": target_version,
                    "source_test_case_id": None,
                    "case_number": None,
                    "automation_test_case_id": None,
                    "automation_case_number": None,
                    "validation_status": None,
                    "validation_message": "",
                    "manual_review_status": None,
                    "manual_reviewed_at": None,
                    "manual_review_source": "",
                    "applied_at": None,
                    "failed_at": timestamp,
                    "failure_stage": "应用前校验",
                    "source_record_created": False,
                    "automation_record_created": False,
                    "next_step": "当前建议已更新，请刷新页面后重新选择最新建议。",
                    "message": "当前回归建议已更新，本条未写入",
                }

            target = connection.execute(
                "SELECT id, project_id, version FROM product_versions WHERE id = ?",
                (target_version_id,),
            ).fetchone()
            if target is None or target["project_id"] != project_id:
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "failed",
                    "target_product_version_id": target_version_id,
                    "target_product_version": target_version,
                    "source_test_case_id": None,
                    "case_number": None,
                    "automation_test_case_id": None,
                    "automation_case_number": None,
                    "validation_status": None,
                    "validation_message": "",
                    "manual_review_status": None,
                    "manual_reviewed_at": None,
                    "manual_review_source": "",
                    "applied_at": None,
                    "failed_at": timestamp,
                    "failure_stage": "应用前校验",
                    "source_record_created": False,
                    "automation_record_created": False,
                    "next_step": "目标产品版本已不存在或归属发生变化，请刷新项目版本后重新选择。",
                    "message": "目标产品版本已不存在或不属于当前项目，本条未写入",
                }

            previous = connection.execute(
                """
                SELECT application.target_product_version_id,
                       version.version AS target_product_version,
                       application.source_test_case_id, source.case_number,
                       application.automation_test_case_id, automation.case_number AS automation_case_number,
                       automation.validation_status, automation.validation_message,
                       automation.manual_review_status, automation.manual_reviewed_at,
                       automation.manual_review_source, application.applied_at
                FROM regression_automation_applications application
                JOIN product_versions version ON version.id = application.target_product_version_id
                JOIN source_test_cases source ON source.id = application.source_test_case_id
                JOIN automation_test_cases automation ON automation.id = application.automation_test_case_id
                WHERE application.project_id = ? AND application.invocation_id = ?
                  AND application.recommendation_kind = ? AND application.recommendation_id = ?
                """,
                (project_id, invocation_id, item.kind, item.id),
            ).fetchone()
            if previous is not None:
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "already_applied",
                    "target_product_version_id": previous["target_product_version_id"],
                    "target_product_version": previous["target_product_version"],
                    "source_test_case_id": previous["source_test_case_id"],
                    "case_number": previous["case_number"],
                    "automation_test_case_id": previous["automation_test_case_id"],
                    "automation_case_number": previous["automation_case_number"],
                    "validation_status": previous["validation_status"],
                    "validation_message": previous["validation_message"],
                    "manual_review_status": previous["manual_review_status"],
                    "manual_reviewed_at": previous["manual_reviewed_at"],
                    "manual_review_source": previous["manual_review_source"],
                    "applied_at": previous["applied_at"],
                    "failed_at": None,
                    "failure_stage": None,
                    "source_record_created": True,
                    "automation_record_created": True,
                    "next_step": "",
                    "message": f"此前已加入版本 {previous['target_product_version']} 的自动化用例表，未重复创建",
                }

            savepoint = "regression_automation_apply"
            connection.execute(f"SAVEPOINT {savepoint}")
            try:
                stage = "来源用例创建"
                source_case_columns = (
                    "product_version_id",
                    "import_record_id",
                    "case_number",
                    "title",
                    "priority",
                    "preconditions",
                    "input",
                    "steps",
                    "expected_result",
                    "test_type",
                    "module",
                    "test_item",
                    "test_result",
                    "test_record",
                    "pre_test_notes",
                    "planned_execution_time",
                    "attachment",
                    "software_version",
                    "source_import_deleted",
                    "created_at",
                )
                source_case_values = (
                    target_version_id,
                    None,
                    "REG-PENDING",
                    values["title"],
                    values["priority"],
                    values["preconditions"],
                    values["input"],
                    values["steps"],
                    values["expected_result"],
                    "回归测试",
                    values["module"],
                    values["test_item"],
                    "",
                    "",
                    "",
                    "",
                    "",
                    values["software_version"],
                    0,
                    timestamp,
                )
                cursor = connection.execute(
                    f"INSERT INTO source_test_cases ({', '.join(source_case_columns)}) "
                    f"VALUES ({', '.join('?' for _ in source_case_columns)})",
                    source_case_values,
                )
                source_case_id = cursor.lastrowid
                if source_case_id is None:
                    raise sqlite3.DatabaseError("来源用例 ID 未生成")

                stage = "来源用例编号生成"
                source_case_number = _generated_regression_case_number(connection, target_version_id, source_case_id)
                connection.execute(
                    "UPDATE source_test_cases SET case_number = ? WHERE id = ?",
                    (source_case_number, source_case_id),
                )

                stage = "自动化用例资产创建"
                cursor = connection.execute(
                    """
                    INSERT INTO automation_test_cases
                        (product_version_id, source_test_case_id, conversion_status, confidence, review_note,
                         title, input, steps, expected_result, manual_review_status, manual_reviewed_at,
                         manual_review_source, created_at, updated_at)
                    VALUES (?, ?, 'candidate', 'low', ?, ?, ?, ?, ?, 'confirmed', ?, ?, ?, ?)
                    """,
                    (
                        target_version_id,
                        source_case_id,
                        "智能回归自动化建议已由用户明确确认应用。",
                        values["title"],
                        values["input"],
                        values["steps"],
                        values["expected_result"],
                        timestamp,
                        "intelligent_regression_apply",
                        timestamp,
                        timestamp,
                    ),
                )
                automation_case_id = cursor.lastrowid
                if automation_case_id is None:
                    raise sqlite3.DatabaseError("自动化用例 ID 未生成")
                automation_case_number = f"AUTO-{automation_case_id:06d}"
                connection.execute(
                    "UPDATE automation_test_cases SET case_number = ? WHERE id = ?",
                    (automation_case_number, automation_case_id),
                )

                stage = "自动化用例确定性校验"
                row = connection.execute(
                    """
                    SELECT automation.*, source.case_number AS source_case_number
                    FROM automation_test_cases automation
                    JOIN source_test_cases source ON source.id = automation.source_test_case_id
                        AND source.product_version_id = automation.product_version_id
                    WHERE automation.product_version_id = ? AND automation.id = ?
                    """,
                    (target_version_id, automation_case_id),
                ).fetchone()
                if row is None:
                    raise sqlite3.DatabaseError("新建自动化用例无法读取")
                created_case = AutomationTestCase(**dict(row))
                record_automation_case_history(connection, created_case, "created")
                validation_error = validation_message(created_case)
                validation_status = "failed" if validation_error else "passed"
                connection.execute(
                    """
                    UPDATE automation_test_cases
                    SET validation_status = ?, validation_message = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (validation_status, validation_error, timestamp, automation_case_id),
                )
                validated_row = connection.execute(
                    """
                    SELECT automation.*, source.case_number AS source_case_number
                    FROM automation_test_cases automation
                    JOIN source_test_cases source ON source.id = automation.source_test_case_id
                        AND source.product_version_id = automation.product_version_id
                    WHERE automation.product_version_id = ? AND automation.id = ?
                    """,
                    (target_version_id, automation_case_id),
                ).fetchone()
                if validated_row is None:
                    raise sqlite3.DatabaseError("自动化用例校验结果无法读取")
                validated_case = AutomationTestCase(**dict(validated_row))
                record_automation_case_history(connection, validated_case, "validated")

                stage = "建议来源映射写入"
                connection.execute(
                    """
                    INSERT INTO regression_automation_applications
                        (project_id, invocation_id, main_report_id, recommendation_kind,
                         recommendation_id, target_product_version_id, source_test_case_id,
                         automation_test_case_id, source_case_number, automation_case_number,
                         recommendation_snapshot, applied_at, target_test_group_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id,
                        invocation_id,
                        main_report_id,
                        item.kind,
                        item.id,
                        target_version_id,
                        source_case_id,
                        automation_case_id,
                        source_case_number,
                        automation_case_number,
                        json.dumps(recommendation.model_dump(mode="json"), ensure_ascii=False),
                        timestamp,
                        target_test_group_id,
                    ),
                )

                stage = "项目更新时间写入"
                connection.execute(
                    "UPDATE projects SET updated_at = ? WHERE id = ?",
                    (timestamp, project_id),
                )

                stage = "失败状态清理"
                _update_manual_application_failure(connection, current, item, None)
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            except sqlite3.Error as error:
                connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                detail = str(error).strip() or "数据库操作异常"
                failure = RegressionApplicationFailure(
                    kind=item.kind,
                    id=item.id,
                    target_product_version_id=target_version_id,
                    target_product_version=target_version,
                    target_test_group_id=target_test_group_id,
                    failure_stage=stage,
                    message=f"{stage}失败：{detail}。本条来源用例及自动化资产已回滚，未创建孤立记录。",
                    source_record_created=False,
                    next_step="检查数据库或连接问题后，重新选择本条建议并重试。",
                    automation_record_created=False,
                    failed_at=timestamp,
                )
                _update_manual_application_failure(connection, current, item, failure.model_dump(mode="json"))
                return {
                    "kind": item.kind,
                    "id": item.id,
                    "status": "failed",
                    "target_product_version_id": target_version_id,
                    "target_product_version": target_version,
                    "source_test_case_id": None,
                    "case_number": None,
                    "automation_test_case_id": None,
                    "automation_case_number": None,
                    "validation_status": None,
                    "validation_message": "",
                    "manual_review_status": None,
                    "manual_reviewed_at": None,
                    "manual_review_source": "",
                    "applied_at": None,
                    "failed_at": timestamp,
                    "failure_stage": failure.failure_stage,
                    "source_record_created": False,
                    "automation_record_created": False,
                    "next_step": failure.next_step,
                    "message": failure.message,
                }

            return {
                "kind": item.kind,
                "id": item.id,
                "status": "applied",
                "target_product_version_id": target_version_id,
                "target_product_version": target["version"],
                "source_test_case_id": source_case_id,
                "case_number": source_case_number,
                "automation_test_case_id": automation_case_id,
                "automation_case_number": automation_case_number,
                "validation_status": validation_status,
                "validation_message": validation_error,
                "manual_review_status": "confirmed",
                "manual_reviewed_at": timestamp,
                "manual_review_source": "intelligent_regression_apply",
                "applied_at": timestamp,
                "failed_at": None,
                "failure_stage": None,
                "source_record_created": True,
                "automation_record_created": True,
                "next_step": "",
                "message": (
                    f"已新增自动化用例 {automation_case_number}，技术校验通过"
                    if validation_status == "passed"
                    else f"已保存自动化用例 {automation_case_number}，技术校验未通过：{validation_error}"
                ),
            }
    except sqlite3.Error as error:
        detail = str(error).strip() or "数据库事务异常"
        return {
            "kind": item.kind,
            "id": item.id,
            "status": "failed",
            "target_product_version_id": target_version_id,
            "target_product_version": target_version,
            "source_test_case_id": None,
            "case_number": None,
            "automation_test_case_id": None,
            "automation_case_number": None,
            "validation_status": None,
            "validation_message": "",
            "manual_review_status": None,
            "manual_reviewed_at": None,
            "manual_review_source": "",
            "applied_at": None,
            "failed_at": timestamp,
            "failure_stage": "数据库事务",
            "source_record_created": False,
            "automation_record_created": False,
            "next_step": "检查数据库连接与事务状态后，重新选择本条建议并重试。",
            "message": f"数据库事务失败：{detail}；未创建来源用例或自动化资产。",
        }


@router.post(REPORT_ROUTE + "/apply-manual")
def apply_manual_regression_to_source_cases(report_id: int, command: RegressionManualApplyCommand) -> dict:
    with open_database() as connection:
        project_id = _report_project(connection, report_id)
        current = _current_row(connection, project_id)
        if current is None:
            raise HTTPException(409, "当前项目没有可应用的智能回归建议")
        result = RegressionResult.model_validate_json(current["payload"])
        if result.generation_status != "complete_ai" or result.schema_version != 3:
            raise HTTPException(409, "当前智能回归结果不完整，不能应用")
        if result.main_report_id != report_id:
            raise HTTPException(409, "当前智能回归建议已由其他报告替换，请刷新后重试")

        target = connection.execute(
            "SELECT id, project_id, version FROM product_versions WHERE id = ?",
            (command.target_product_version_id,),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "目标产品版本不存在")
        if target["project_id"] != project_id:
            raise HTTPException(422, "目标产品版本必须属于当前智能回归建议所在项目")

        target_version = target["version"]
        software_version = (command.software_version or "").strip() or target_version
        prepared: list[
            tuple[RegressionManualApplyItem, RegressionCandidate | RegressionExistingCase, dict[str, str]]
        ] = []
        for item in command.items:
            recommendation, values = _manual_application_target(result, item)
            values["software_version"] = software_version
            prepared.append((item, recommendation, values))
        invocation_id = result.invocation_id
        main_report_id = result.main_report_id

    results = [
        _apply_one_manual_recommendation(
            project_id=project_id,
            invocation_id=invocation_id,
            main_report_id=main_report_id,
            target_version_id=command.target_product_version_id,
            target_version=target_version,
            item=item,
            recommendation=recommendation,
            values=values,
        )
        for item, recommendation, values in prepared
    ]
    return {
        "project_id": project_id,
        "main_report_id": report_id,
        "target_product_version_id": command.target_product_version_id,
        "target_product_version": target_version,
        "results": results,
    }


@router.post(REPORT_ROUTE + "/apply-automation")
def apply_automation_regression_to_automation_cases(report_id: int, command: RegressionAutomationApplyCommand) -> dict:
    with open_database() as connection:
        project_id = _report_project(connection, report_id)
        current = _current_row(connection, project_id)
        if current is None:
            raise HTTPException(409, "当前项目没有可应用的智能回归建议")
        result = RegressionResult.model_validate_json(current["payload"])
        if result.generation_status != "complete_ai" or result.schema_version != 3:
            raise HTTPException(409, "当前智能回归结果不完整，不能应用")
        if result.main_report_id != report_id:
            raise HTTPException(409, "当前智能回归建议已由其他报告替换，请刷新后重试")

        target = connection.execute(
            "SELECT id, project_id, version FROM product_versions WHERE id = ?",
            (command.target_product_version_id,),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "目标产品版本不存在")
        if target["project_id"] != project_id:
            raise HTTPException(422, "目标产品版本必须属于当前智能回归建议所在项目")

        target_version = target["version"]
        software_version = (command.software_version or "").strip() or target_version
        prepared: list[
            tuple[RegressionManualApplyItem, RegressionCandidate | RegressionExistingCase, dict[str, str]]
        ] = []
        for item in command.items:
            recommendation, values = _automation_application_target(result, item)
            values["software_version"] = software_version
            prepared.append((item, recommendation, values))
        invocation_id = result.invocation_id
        main_report_id = result.main_report_id

    results = [
        _apply_one_automation_recommendation(
            project_id=project_id,
            invocation_id=invocation_id,
            main_report_id=main_report_id,
            target_version_id=command.target_product_version_id,
            target_version=target_version,
            item=item,
            recommendation=recommendation,
            values=values,
        )
        for item, recommendation, values in prepared
    ]
    return {
        "project_id": project_id,
        "main_report_id": report_id,
        "target_product_version_id": command.target_product_version_id,
        "target_product_version": target_version,
        "results": results,
    }


def _group_failure(applied, group_id, error):
    if isinstance(error, HTTPException):
        detail = str(error.detail)
    else:
        detail = str(error).strip() or "数据库关系写入异常"
    failure = RegressionApplicationFailure.model_validate(
        group_failure_payload(
            kind=applied["kind"],
            recommendation_id=applied["id"],
            version_id=applied["target_product_version_id"],
            version=applied["target_product_version"],
            group_id=group_id,
            source_id=applied.get("source_test_case_id"),
            automation_id=applied.get("automation_test_case_id"),
            detail=detail,
        )
    )
    applied.update(failure.model_dump(mode="json"), status="failed", test_group_status="failed")
    return failure


def _complete_group_application(*, project_id, invocation_id, item, applied, group_id, version_id, automation):
    """Compensate the relationship only, using the durable per-recommendation asset mapping."""
    from app.regression_test_group import add_authorized_automation_to_group

    applied["target_test_group_id"] = group_id
    if applied["status"] == "failed":
        return
    table = "regression_automation_applications" if automation else "regression_manual_applications"
    try:
        with open_database() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = _current_row(connection, project_id)
            if current is None or current["invocation_id"] != invocation_id:
                raise HTTPException(409, "当前回归建议已更新，请刷新页面")
            group = connection.execute(
                "SELECT product_version_id FROM test_groups WHERE id = ?", (group_id,)
            ).fetchone()
            if group is None or group["product_version_id"] != version_id:
                raise HTTPException(409, "目标测试组已失效或产品版本不匹配")
            mapping = connection.execute(
                f"""SELECT * FROM {table}
                    WHERE project_id = ? AND invocation_id = ?
                      AND recommendation_kind = ? AND recommendation_id = ?""",
                (project_id, invocation_id, item.kind, item.id),
            ).fetchone()
            if mapping is None or mapping["target_product_version_id"] != version_id:
                raise HTTPException(409, "回归资产与目标测试组版本不一致")
            if mapping["target_test_group_id"] not in (None, group_id):
                raise HTTPException(409, "该建议已绑定其他测试组")
            source = connection.execute(
                "SELECT product_version_id FROM source_test_cases WHERE id = ?",
                (mapping["source_test_case_id"],),
            ).fetchone()
            if source is None or source["product_version_id"] != version_id:
                raise HTTPException(409, "来源用例不属于目标测试组产品版本")

            # Keep the original authorization even if the following relationship write fails.
            connection.execute(f"UPDATE {table} SET target_test_group_id = ? WHERE id = ?", (group_id, mapping["id"]))
            connection.execute("SAVEPOINT regression_group_membership")
            try:
                if automation:
                    added = add_authorized_automation_to_group(
                        connection,
                        application_id=mapping["id"],
                        test_group_id=group_id,
                        automation_test_case_id=mapping["automation_test_case_id"],
                    )
                    applied["test_group_status"] = "added" if added else "pending_validation"
                    if added:
                        applied["message"] = "已加入目标测试组，未重复创建正式资产。"
                    else:
                        applied["message"] = "自动化资产已保存，待技术校验。"
                        applied["next_step"] = "修正技术校验问题并重新校验，通过后自动加入原测试组。"
                else:
                    position = connection.execute(
                        "SELECT COALESCE(MAX(position), 0) + 1 FROM test_group_source_cases WHERE test_group_id = ?",
                        (group_id,),
                    ).fetchone()[0]
                    inserted = connection.execute(
                        "INSERT OR IGNORE INTO test_group_source_cases "
                        "(test_group_id, source_test_case_id, position) VALUES (?, ?, ?)",
                        (group_id, mapping["source_test_case_id"], position),
                    ).rowcount
                    if inserted:
                        timestamp = datetime.now(UTC).isoformat()
                        connection.execute("UPDATE test_groups SET updated_at = ? WHERE id = ?", (timestamp, group_id))
                        connection.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (timestamp, project_id))
                    applied["test_group_status"] = "added" if inserted else "already_in_group"
                    applied["message"] = "已加入目标测试组，未重复创建正式资产。"
                connection.execute("RELEASE SAVEPOINT regression_group_membership")
            except (sqlite3.Error, ValueError) as error:
                connection.execute("ROLLBACK TO SAVEPOINT regression_group_membership")
                connection.execute("RELEASE SAVEPOINT regression_group_membership")
                failure = _group_failure(applied, group_id, error)
                _update_manual_application_failure(connection, current, item, failure.model_dump(mode="json"))
                return
            _update_manual_application_failure(connection, current, item, None)
    except (sqlite3.Error, HTTPException, ValueError) as error:
        # The asset transaction is already committed. A subsequent read can recover
        # incomplete group writes from the saved target even if this transaction failed.
        _group_failure(applied, group_id, error)


@router.post(REPORT_ROUTE + "/apply-test-group")
def apply_regression_to_test_group(report_id: int, command: RegressionTestGroupApplyCommand) -> dict:
    """Apply mixed regression recommendations to one existing, project-owned test group."""
    with open_database() as connection:
        project_id = _report_project(connection, report_id)
        current = _current_row(connection, project_id)
        if current is None:
            raise HTTPException(409, "当前项目没有可应用的智能回归建议")
        result = RegressionResult.model_validate_json(current["payload"])
        if result.generation_status != "complete_ai" or result.schema_version != 3:
            raise HTTPException(409, "当前智能回归结果不完整，不能应用")
        if result.main_report_id != report_id:
            raise HTTPException(409, "当前智能回归建议已由其他报告替换，请刷新后重试")
        group = connection.execute(
            """SELECT groups.id, groups.name, groups.product_version_id,
                      versions.version, versions.project_id
               FROM test_groups groups
               JOIN product_versions versions ON versions.id = groups.product_version_id
               WHERE groups.id = ?""",
            (command.test_group_id,),
        ).fetchone()
        if group is None:
            raise HTTPException(404, "目标测试组不存在")
        if group["project_id"] != project_id:
            raise HTTPException(422, "目标测试组必须属于当前智能回归建议所在项目")

        target_version_id = int(group["product_version_id"])
        target_version = str(group["version"])
        software_version = (command.software_version or "").strip() or target_version
        manual_prepared = []
        automation_prepared = []
        for item in command.manual_items:
            recommendation, values = _manual_application_target(result, item)
            values["software_version"] = software_version
            manual_prepared.append((item, recommendation, values))
        for item in command.automation_items:
            recommendation, values = _automation_application_target(result, item)
            values["software_version"] = software_version
            automation_prepared.append((item, recommendation, values))

        # Reject a previously applied recommendation bound to another version/group before
        # any item in this mixed request is written.
        for table, items in (
            ("regression_manual_applications", command.manual_items),
            ("regression_automation_applications", command.automation_items),
        ):
            for item in items:
                failure = next(
                    (entry for entry in result.application_failures if (entry.kind, entry.id) == (item.kind, item.id)),
                    None,
                )
                if failure and failure.target_test_group_id not in (None, command.test_group_id):
                    raise HTTPException(409, "该建议存在未完成的原测试组应用，请重试原目标")
                previous = connection.execute(
                    f"""SELECT target_product_version_id, target_test_group_id
                        FROM {table} WHERE project_id = ? AND invocation_id = ?
                          AND recommendation_kind = ? AND recommendation_id = ?""",
                    (project_id, result.invocation_id, item.kind, item.id),
                ).fetchone()
                if previous is None:
                    continue
                if previous["target_product_version_id"] != target_version_id:
                    raise HTTPException(409, "该建议此前已应用到其他产品版本，不能重复创建到当前测试组")
                if previous["target_test_group_id"] not in (None, command.test_group_id):
                    raise HTTPException(409, "该建议已授权加入其他测试组；请勿静默变更原授权目标")

        invocation_id = result.invocation_id
        main_report_id = result.main_report_id

    manual_results = []
    for item, recommendation, values in manual_prepared:
        applied = _apply_one_manual_recommendation(
            project_id=project_id,
            invocation_id=invocation_id,
            main_report_id=main_report_id,
            target_version_id=target_version_id,
            target_version=target_version,
            item=item,
            recommendation=recommendation,
            values=values,
            target_test_group_id=command.test_group_id,
        )
        _complete_group_application(
            project_id=project_id,
            invocation_id=invocation_id,
            item=item,
            applied=applied,
            group_id=command.test_group_id,
            version_id=target_version_id,
            automation=False,
        )
        manual_results.append(applied)

    automation_results = []
    deferred_automation = []
    if command.automation_action == "defer":
        deferred_automation = [item.model_dump(mode="json") for item in command.automation_items]
    else:
        for item, recommendation, values in automation_prepared:
            applied = _apply_one_automation_recommendation(
                project_id=project_id,
                invocation_id=invocation_id,
                main_report_id=main_report_id,
                target_version_id=target_version_id,
                target_version=target_version,
                item=item,
                recommendation=recommendation,
                values=values,
                target_test_group_id=command.test_group_id,
            )
            _complete_group_application(
                project_id=project_id,
                invocation_id=invocation_id,
                item=item,
                applied=applied,
                group_id=command.test_group_id,
                version_id=target_version_id,
                automation=True,
            )
            automation_results.append(applied)

    return {
        "project_id": project_id,
        "main_report_id": report_id,
        "test_group_id": command.test_group_id,
        "test_group_name": group["name"],
        "target_product_version_id": target_version_id,
        "target_product_version": target_version,
        "automation_action": command.automation_action,
        "manual_results": manual_results,
        "automation_results": automation_results,
        "deferred_automation": deferred_automation,
    }


@router.get(REPORT_ROUTE + "/progress")
def intelligent_regression_progress(report_id: int) -> dict | None:
    """Expose the active regression phase without leaking report contents or model prompts."""
    with open_database() as connection:
        active = connection.execute(
            """SELECT invocation_id, started_at, cancel_requested_at
               FROM ai_active_invocation
               WHERE id = 1 AND status = 'running'
                 AND operation_type = 'intelligent_regression' AND resource_id = ?""",
            (report_id,),
        ).fetchone()
        if active is None:
            return None
        run = connection.execute(
            "SELECT status, plan_json FROM ai_batch_runs WHERE invocation_id = ?",
            (active["invocation_id"],),
        ).fetchone()
        if run is None:
            return {
                "invocation_id": active["invocation_id"],
                "status": "running",
                "started_at": active["started_at"],
                "stopping": active["cancel_requested_at"] is not None,
                "phase": "preparing",
                "current_batch_index": 0,
                "completed_batches": 0,
                "total_batches": None,
                "current_module": None,
                "stream_response_chars": 0,
                "stream_event_count": 0,
                "stream_last_chunk_at": None,
            }
        plan = json.loads(run["plan_json"] or "{}")
        completed = plan.get("completed_batch_keys", [])
        return {
            "invocation_id": active["invocation_id"],
            "status": run["status"],
            "started_at": active["started_at"],
            "stopping": active["cancel_requested_at"] is not None,
            "phase": plan.get("phase", "preparing"),
            "current_batch_index": plan.get("current_batch_index", 0),
            "completed_batches": len(completed) if isinstance(completed, list) else 0,
            "total_batches": plan.get("regression_batch_count"),
            "current_module": plan.get("current_module"),
            "stream_response_chars": plan.get("stream_response_chars", 0),
            "stream_event_count": plan.get("stream_event_count", 0),
            "stream_last_chunk_at": plan.get("stream_last_chunk_at"),
        }


def _same_input(row, fingerprint: str, config_fingerprint: str, is_mock: bool) -> bool:
    if not (
        row
        and row["input_fingerprint"] == fingerprint
        and row["config_fingerprint"] == config_fingerprint
        and row["prompt_version"] == PROMPT_VERSION
        and bool(row["is_mock"]) == is_mock
    ):
        return False
    try:
        saved = RegressionResult.model_validate_json(row["payload"])
    except (ValidationError, ValueError, TypeError):
        return False
    return saved.generation_status == "complete_ai"


def _saved_regression_plan(invocation_id: str | None) -> dict:
    if not invocation_id:
        return {}
    with open_database() as connection:
        row = connection.execute(
            "SELECT plan_json FROM ai_batch_runs WHERE invocation_id = ?",
            (invocation_id,),
        ).fetchone()
    if row is None:
        return {}
    try:
        value = json.loads(row["plan_json"] or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


@router.post(REPORT_ROUTE + "/repeat-info")
def regression_repeat_info(report_id: int, selection: RegressionAuxiliarySelection) -> dict:
    with open_database() as connection:
        connection.execute("BEGIN")
        inputs, catalogs = load_inputs(connection, report_id, sorted(selection.report_ids))
        project_id = inputs["project_id"]
        row = _current_row(connection, project_id)
        config = get_selected_snapshot(connection)
        if config is None:
            raise HTTPException(409, "智能回归需要有效的 AI 配置；请先完成 AI 配置并通过连接测试")
        fingerprint = _digest(inputs)
        is_mock = current_settings().mode == "mock"
        same = _same_input(row, fingerprint, config["fingerprint"], is_mock)
        units = _regression_recommendation_units(inputs, catalogs)
        plan = _regression_plan_metadata(units, inputs)
        resumable = (
            resume_source(
                "intelligent_regression",
                report_id,
                fingerprint,
                config["fingerprint"],
                expected_plan=_resume_plan_expectation(plan),
            )
            if units
            else None
        )
        completed = completed_units(resumable)
        previous_plan = _saved_regression_plan(resumable)
    active = get_active_invocation().active
    own = bool(active and active.operation_type == "intelligent_regression" and active.project_id == project_id)
    completed_modules = list(
        dict.fromkeys(name for unit in units if unit["key"] in completed for name in unit["module_names"])
    )
    return {
        "same_input": same,
        "has_previous": row is not None,
        "running_same_operation": own,
        "occupied_other": bool(active and not own),
        "active_invocation_id": active.invocation_id if own else None,
        "resume_available": resumable is not None,
        "completed_batches": len(completed),
        "total_batches": previous_plan.get("regression_batch_count", len(units)),
        "completed_modules": completed_modules,
        "total_modules": len({name for unit in units for name in unit["module_names"]}),
        "total_recommendations": len(units),
    }


def _save_current(connection, result: RegressionResult) -> None:
    connection.execute(
        """INSERT INTO current_regression_recommendations
           (project_id, invocation_id, input_fingerprint, config_fingerprint,
            prompt_version, is_mock, payload, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(project_id) DO UPDATE SET invocation_id=excluded.invocation_id,
           input_fingerprint=excluded.input_fingerprint, config_fingerprint=excluded.config_fingerprint,
           prompt_version=excluded.prompt_version, is_mock=excluded.is_mock,
           payload=excluded.payload, created_at=excluded.created_at""",
        (
            result.project_id,
            result.invocation_id,
            result.input_fingerprint,
            result.config_fingerprint,
            result.prompt_version,
            int(result.is_mock),
            result.model_dump_json(),
            result.generated_at,
        ),
    )


@router.post(REPORT_ROUTE, response_model=RegressionResult)
def generate_regression(
    report_id: int, selection: RegressionAuxiliarySelection, force: bool = False
) -> RegressionResult:
    with open_database() as connection:
        connection.execute("BEGIN")
        inputs, catalogs = load_inputs(connection, report_id, sorted(selection.report_ids))

    recommendation_units = _regression_recommendation_units(inputs, catalogs)
    plan = _regression_plan_metadata(recommendation_units, inputs)
    fingerprint = _digest(inputs)
    with open_database() as connection:
        config_row = get_selected_snapshot(connection)
        if config_row is None:
            raise HTTPException(409, "智能回归需要有效的 AI 配置；请先完成 AI 配置并通过连接测试")
        config_fingerprint = config_row["fingerprint"]
        is_mock = current_settings().mode == "mock"
        resumed_from = (
            resume_source(
                "intelligent_regression",
                report_id,
                fingerprint,
                config_fingerprint,
                expected_plan=_resume_plan_expectation(plan),
            )
            if selection.resume and recommendation_units
            else None
        )
        resumed_plan = _saved_regression_plan(resumed_from)
    if selection.resume and resumed_from is None:
        raise HTTPException(409, "没有与当前报告、AI 配置和建议继承计划匹配的有效检查点，请选择重新生成")

    lease = begin_invocation(
        operation_type="intelligent_regression",
        project_id=inputs["project_id"],
        resource_id=report_id,
        execution_mode="checkpointed_batch",
        input_fingerprint=fingerprint,
        resumed_from_invocation_id=resumed_from,
    )
    outcome: Literal["completed", "failed", "cancelled"] = "failed"
    adapter = None
    checkpoints = RegressionCheckpoints(lease, resumed_from)
    completed_keys: set[str] = set(checkpoints.previous)
    current_module: str | None = None
    current_stage = "preparing"
    batch_settings = _regression_batch_config()

    try:
        config = lease.config_snapshot
        with open_database() as connection:
            previous = _current_row(connection, inputs["project_id"])
            if not force and _same_input(previous, fingerprint, config["fingerprint"], is_mock):
                raise HTTPException(409, "输入与当前建议相同，结果可能重复；请选择重新执行或取消")
            preserve_current = False
            if previous is not None:
                try:
                    preserve_current = (
                        RegressionResult.model_validate_json(previous["payload"]).generation_status == "complete_ai"
                    )
                except (ValidationError, ValueError, TypeError):
                    pass

        if lease.cancel_requested():
            raise AiInvocationCancelled("智能回归已取消")

        needs_incremental_ai = False
        if not is_mock:
            for unit in recommendation_units:
                cached = checkpoints.get(unit["key"])
                if cached is not None:
                    if cached.get("new_case_targets"):
                        needs_incremental_ai = True
                        break
                    continue
                if any(ref not in catalogs.get(inputs["main"]["report_id"], {}) for ref in unit["evidence_refs"]):
                    continue
                payload, _, _ = _recommendation_payload(unit, inputs, catalogs)
                if _recommendation_needs_ai_review(unit, payload):
                    needs_incremental_ai = True
                    break
        if needs_incremental_ai:
            adapter = get_provider_adapter(config["provider"])
            if hasattr(adapter, "request_log_sink"):
                adapter.request_log_sink = save_request_logs
            adapter.network_mode = config["network_mode"]
            adapter._endpoint = config["endpoint"]
            adapter._cancel_event = lease.cancel_requested
            adapter.max_calls = batch_settings.call_limit

        save_plan(lease.invocation_id, plan)

        def request_json(stage: str, prompt: str, payload: dict) -> dict:
            if adapter is None:
                raise RuntimeError("当前 G05 链路不需要模型调用，禁止创建意外 AI 请求")
            evidence = json.dumps(payload, ensure_ascii=False)
            request_config = (
                _regression_detail_batch_config(config["provider"], config["model"], batch_settings)
                if stage == "intelligent_regression_detail"
                else batch_settings
            )
            preflight_budget(prompt + evidence, request_config, stage=stage)
            _update_regression_plan(
                lease.invocation_id,
                {
                    "stream_response_chars": 0,
                    "stream_event_count": 0,
                    "stream_last_chunk_at": None,
                },
            )
            progress_state = {"response_chars": 0, "event_count": 0}
            last_progress_write = 0.0

            def on_stream_progress(response_chars: int, event_count: int) -> None:
                nonlocal last_progress_write
                progress_state["response_chars"] = response_chars
                progress_state["event_count"] = event_count
                now = time.monotonic()
                if now - last_progress_write < 1.0:
                    return
                last_progress_write = now
                try:
                    _update_regression_plan(
                        lease.invocation_id,
                        {
                            "stream_response_chars": response_chars,
                            "stream_event_count": event_count,
                            "stream_last_chunk_at": datetime.now(UTC).isoformat(),
                        },
                    )
                except Exception:
                    pass

            try:
                request_options = _regression_request_options(
                    config["provider"], config["model"], request_config, stage=stage
                )
                prompt_version = (
                    DETAIL_PROMPT_VERSION
                    if stage == "intelligent_regression_detail"
                    else RECOMMENDATION_REVIEW_VERSION
                    if stage == "intelligent_regression_review"
                    else PROMPT_VERSION
                )
                request_json.call_count += 1
                return adapter.generate_json(
                    api_key=configured_api_key(config["provider"]),
                    model=config["model"],
                    evidence_json=evidence,
                    system_prompt=prompt,
                    prompt_version=prompt_version,
                    stage=stage,
                    on_stream_progress=on_stream_progress,
                    **request_options,
                )
            finally:
                try:
                    _update_regression_plan(
                        lease.invocation_id,
                        {
                            "stream_response_chars": progress_state["response_chars"],
                            "stream_event_count": progress_state["event_count"],
                            "stream_last_chunk_at": datetime.now(UTC).isoformat()
                            if progress_state["event_count"]
                            else None,
                        },
                    )
                except Exception:
                    pass

        request_json.call_count = 0
        processed = []
        for index, unit in enumerate(recommendation_units, 1):
            if lease.cancel_requested():
                raise AiInvocationCancelled("智能回归已取消")
            current_module = f"{unit['source_id']} · {'、'.join(unit['module_names']) or '待核验建议'}"
            cached = checkpoints.get(unit["key"])
            unit_payload, _, _ = _recommendation_payload(unit, inputs, catalogs)
            unit_needs_ai = (
                not is_mock
                and not any(ref not in catalogs.get(inputs["main"]["report_id"], {}) for ref in unit["evidence_refs"])
                and _recommendation_needs_ai_review(unit, unit_payload)
            )
            current_stage = (
                "inherit_recommendations" if cached is not None or not unit_needs_ai else "incremental_review"
            )
            if cached is not None:
                try:
                    item_result = _validate_recommendation_checkpoint(unit, cached, inputs, catalogs)
                except (ValidationError, ValueError, TypeError) as error:
                    raise ValueError(
                        f"已保存的原建议继承检查点校验失败（{unit['source_id']}），请重新生成：{error}"
                    ) from error
            else:
                _update_regression_plan(
                    lease.invocation_id,
                    {
                        "phase": current_stage,
                        "current_batch_index": index,
                        "current_module": current_module,
                        "completed_batch_keys": sorted(completed_keys),
                    },
                )
                item_result = _process_recommendation_unit(
                    unit,
                    inputs,
                    catalogs,
                    request_json if adapter is not None else None,
                    is_mock=is_mock,
                    preserve_current=preserve_current,
                )
                # Failed incremental review is never a reusable completed checkpoint.
                if not item_result["inherited_recommendation"]["assessment_note"].startswith("必要的增量核验未完成："):
                    checkpoints.save(unit["key"], index - 1, item_result)
            processed.append(item_result)
            completed_keys.add(unit["key"])
            _update_regression_plan(
                lease.invocation_id,
                {
                    "phase": current_stage,
                    "current_batch_index": index,
                    "current_module": current_module,
                    "completed_batch_keys": sorted(completed_keys),
                },
            )

        if lease.cancel_requested():
            raise AiInvocationCancelled("智能回归已取消")

        global_output = _build_inherited_global_output(
            processed,
            recommendation_units,
            inputs,
            catalogs,
            is_mock=is_mock,
        )
        ai_call_count = sum(item.get("ai_call_count", 0) for item in processed)
        detail_batch_settings = _regression_detail_batch_config(config["provider"], config["model"], batch_settings)
        saved_detail_batches = (
            resumed_plan.get("regression_detail_target_batches")
            if isinstance(resumed_plan, dict)
            and resumed_plan.get("detail_batch_layout_version") == DETAIL_BATCH_LAYOUT_VERSION
            else None
        )
        deferred = []
        try:
            detail_units = _build_regression_detail_units(
                global_output,
                inputs,
                catalogs,
                detail_batch_settings,
                max_targets_per_batch=_regression_detail_batch_size(config["provider"], config["model"]),
                target_batches=saved_detail_batches,
            )
        except (SiliconFlowError, ValidationError, ValueError, TypeError) as error:
            if preserve_current:
                raise
            detail_units = []
            for target in global_output["new_case_targets"]:
                deferred.append(
                    {
                        "module": target["module"],
                        "title": target["title"],
                        "reason": f"新增用例详情无法进入安全生成流程：{str(error)[:500]}",
                        "evidence_refs": target["evidence_refs"],
                    }
                )

        all_batch_keys = [
            *(unit["key"] for unit in recommendation_units),
            *(unit["key"] for unit in detail_units),
        ]
        plan.update(
            {
                "regression_batch_keys": all_batch_keys,
                "regression_batch_count": len(all_batch_keys),
                "detail_batch_layout_version": DETAIL_BATCH_LAYOUT_VERSION,
                "regression_detail_target_batches": [unit["target_ids"] for unit in detail_units],
                "total_modules": len({name for unit in recommendation_units for name in unit["module_names"]}),
                "recommendation_count": len(recommendation_units),
                "incremental_ai_required": needs_incremental_ai,
            }
        )
        save_plan(lease.invocation_id, plan)

        candidates: list[dict] = []
        detail_index = 0
        while detail_index < len(detail_units):
            index = detail_index + 1
            unit = detail_units[detail_index]
            if lease.cancel_requested():
                raise AiInvocationCancelled("智能回归已取消")
            current_module = "、".join(unit["module_names"]) or "新增回归场景"
            current_stage = "detail_generation"
            cached = checkpoints.get(unit["key"])
            if cached is not None:
                try:
                    detail_output = _validate_detail_output(cached, unit, inputs, catalogs)
                except (ValidationError, ValueError, TypeError) as error:
                    raise ValueError(
                        f"已保存的新增用例检查点校验失败（{current_module}），请重新生成：{error}"
                    ) from error
            else:
                _update_regression_plan(
                    lease.invocation_id,
                    {
                        "phase": current_stage,
                        "current_batch_index": len(recommendation_units) + index,
                        "current_module": current_module,
                        "completed_batch_keys": sorted(completed_keys),
                    },
                )
                calls_before_detail = getattr(request_json, "call_count", 0)
                try:
                    raw = (
                        _mock_detail_output(unit)
                        if is_mock
                        else request_json("intelligent_regression_detail", _regression_detail_prompt(), unit["payload"])
                    )
                    detail_output = _validate_detail_output(raw, unit, inputs, catalogs)
                except SiliconFlowError as error:
                    if error.kind == ModelErrorKind.OUTPUT_TRUNCATED:
                        split_units = _split_regression_detail_unit(
                            unit, global_output, inputs, catalogs, detail_batch_settings
                        )
                        if split_units:
                            detail_units[detail_index : detail_index + 1] = split_units
                            all_batch_keys = [
                                *(item["key"] for item in recommendation_units),
                                *(item["key"] for item in detail_units),
                            ]
                            plan.update(
                                {
                                    "regression_batch_keys": all_batch_keys,
                                    "regression_batch_count": len(all_batch_keys),
                                    "detail_batch_layout_version": DETAIL_BATCH_LAYOUT_VERSION,
                                    "regression_detail_target_batches": [item["target_ids"] for item in detail_units],
                                }
                            )
                            save_plan(lease.invocation_id, plan)
                            continue
                    if preserve_current:
                        raise
                    detail_output = None
                    for target in unit["payload"]["targets"]:
                        deferred.append(
                            {
                                "module": target["module"],
                                "title": target["title"],
                                "reason": f"新增用例详情生成未完成：{str(error)[:500]}",
                                "evidence_refs": target["evidence_refs"],
                            }
                        )
                except (ValidationError, ValueError, TypeError) as error:
                    if preserve_current:
                        raise
                    detail_output = None
                    for target in unit["payload"]["targets"]:
                        deferred.append(
                            {
                                "module": target["module"],
                                "title": target["title"],
                                "reason": f"新增用例详情未通过结构或证据校验：{str(error)[:500]}",
                                "evidence_refs": target["evidence_refs"],
                            }
                        )
                finally:
                    ai_call_count += getattr(request_json, "call_count", calls_before_detail) - calls_before_detail
                if detail_output is not None:
                    checkpoints.save(
                        unit["key"],
                        len(recommendation_units) + index - 1,
                        RegressionDetailOutput.model_validate(raw).model_dump(),
                    )
            if detail_output is not None:
                candidates.extend(detail_output["candidates"])
                deferred.extend(detail_output["deferred_targets"])
            completed_keys.add(unit["key"])
            _update_regression_plan(
                lease.invocation_id,
                {
                    "phase": current_stage,
                    "current_batch_index": len(recommendation_units) + index,
                    "current_module": current_module,
                    "completed_batch_keys": sorted(completed_keys),
                },
            )
            detail_index += 1

        if lease.cancel_requested():
            raise AiInvocationCancelled("智能回归已取消")

        candidate_map: dict[tuple[str, str, str, str, str], dict] = {}
        for candidate in candidates:
            key = (
                candidate["module"],
                candidate["case_type"],
                candidate["test_item"],
                candidate["title"],
                candidate["steps"],
            )
            existing_candidate = candidate_map.get(key)
            if existing_candidate is None:
                candidate_map[key] = candidate
                continue
            existing_candidate["reason"] = "；".join(
                dict.fromkeys([existing_candidate["reason"], candidate["reason"]])
            )[:4000]
            existing_candidate["sources"] = list(
                {
                    (source["report_id"], source["evidence_ref"]): source
                    for source in [*existing_candidate["sources"], *candidate["sources"]]
                }.values()
            )

        target_by_id = {_digest(target)[:24]: target for target in global_output["new_case_targets"]}
        deferred_results = []
        for item in deferred:
            target_id = item.get("target_id")
            target = target_by_id.get(target_id) if target_id else None
            if target is None:
                deferred_results.append(item)
            else:
                deferred_results.append(
                    {
                        "module": target["module"],
                        "title": target["title"],
                        "reason": item["reason"],
                        "evidence_refs": item.get("evidence_refs") or target["evidence_refs"],
                    }
                )

        final_payload = {
            **global_output,
            "candidates": list(candidate_map.values()),
            "deferred_targets": deferred_results,
            "ai_call_count": ai_call_count,
            "analysis_mode": "mock" if is_mock else ("incremental_ai" if ai_call_count else "inheritance_only"),
        }
        summary = global_output["summary"]
        summary += (
            f" 最终形成 {len(candidate_map)} 条可执行新增回归用例，"
            f"{len(deferred_results)} 项因证据或详情不足列为待确认。"
        )
        final_payload["summary"] = summary
        current_stage = "validating"
        _update_regression_plan(
            lease.invocation_id,
            {
                "phase": current_stage,
                "current_batch_index": len(all_batch_keys),
                "current_module": None,
                "completed_batch_keys": sorted(completed_keys),
                "ai_call_count": ai_call_count,
            },
        )
        result = _build_result(final_payload, inputs, catalogs, lease, is_mock=is_mock)

        if adapter is not None:
            save_request_logs(getattr(adapter, "request_logs", []))
            adapter = None
        current_stage = "publishing"
        with open_database() as connection:
            connection.execute("BEGIN IMMEDIATE")
            lease.assert_can_commit(connection)
            _save_current(connection, result)
            if finish_invocation_in_transaction(connection, lease.invocation_id, status="completed") != "completed":
                raise AiInvocationCancelled("智能回归已取消")
            connection.commit()
        outcome = "completed"
        return result

    except AiInvocationCancelled as exc:
        outcome = "cancelled"
        raise HTTPException(
            409,
            "智能回归已取消，未发布新建议；上一份有效建议保持不变。",
        ) from exc
    except SiliconFlowError as exc:
        reasons = {
            ModelErrorKind.NETWORK: "模型响应传输中断",
            ModelErrorKind.CONNECTION: "模型连接失败",
            ModelErrorKind.DNS: "DNS 解析失败",
            ModelErrorKind.TLS: "TLS 安全连接失败",
            ModelErrorKind.PROXY: "代理连接失败",
            ModelErrorKind.TIMEOUT: "模型调用超时",
            ModelErrorKind.RATE_LIMIT: "模型服务限流",
            ModelErrorKind.TEMPORARY_SERVICE: "模型服务暂时不可用",
            ModelErrorKind.AUTHENTICATION: "模型鉴权失败",
            ModelErrorKind.PERMISSION: "模型访问权限不足",
            ModelErrorKind.INVALID_MODEL: "当前模型不可用",
            ModelErrorKind.INVALID_REQUEST: "模型输入或上下文预算无效",
            ModelErrorKind.OUTPUT_TRUNCATED: "模型输出被截断",
            ModelErrorKind.INVALID_RESPONSE: "模型响应格式无效",
            ModelErrorKind.MALFORMED_RESPONSE: "模型响应结构异常",
            ModelErrorKind.SCHEMA_VALIDATION: "模型输出未通过结构校验",
        }
        reason = reasons.get(exc.kind, "模型请求发生未分类错误")
        detail = f"智能回归生成失败（{exc.stage or current_stage}）：{reason}（错误类型：{exc.kind}"
        if exc.diagnostic and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,80}", exc.diagnostic):
            detail += f" · {exc.diagnostic}"
        if exc.response_chars is not None:
            detail += f" · 响应 {exc.response_chars} 字符"
        if exc.finish_reason is not None:
            detail += f" · finish_reason={exc.finish_reason}"
        if exc.http_status is not None:
            detail += f" · HTTP {exc.http_status}"
        if exc.elapsed_ms is not None:
            detail += f" · 耗时 {exc.elapsed_ms / 1000:.1f} 秒"
        if exc.diagnostic == "RemoteDisconnected":
            detail += "；远端是否已处理当前请求无法确认，继续时只会重试未保存单元，可能产生额外模型调用及费用"
        completed_count = len(completed_keys)
        if completed_count:
            detail += (
                f"；已保存 {completed_count}/"
                f"{plan.get('regression_batch_count', len(recommendation_units))} 个继承/生成检查点，"
                "可选择继续复用已完成单元"
            )
        detail += "；本次未发布新建议，上一份有效建议保持不变。"
        raise HTTPException(422, detail) from exc
    except (ValidationError, ValueError, TypeError) as exc:
        if isinstance(exc, ValidationError):
            errors = exc.errors(include_input=False)[:5]
            diagnostic = "；".join(
                f"{'.'.join(str(part) for part in item.get('loc', []))}: {item.get('msg', '结构不符合要求')}"
                for item in errors
            )
        else:
            diagnostic = str(exc) or type(exc).__name__
        raise HTTPException(
            422,
            f"智能回归结果校验失败（{current_stage}）：{diagnostic}；未发布新建议，上一份有效建议保持不变。",
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(500, "智能回归结果保存失败，上一份有效建议保持不变。") from exc
    finally:
        try:
            if adapter is not None:
                save_request_logs(getattr(adapter, "request_logs", []))
        finally:
            final = lease.finish(outcome)
        if final == "cancelled":
            raise HTTPException(409, "智能回归已取消，未发布新建议；上一份有效建议保持不变。")


@router.post(REPORT_ROUTE + "/cancel")
def cancel_regression(report_id: int) -> dict[str, bool]:
    active = get_active_invocation().active
    if not active or active.operation_type != "intelligent_regression" or active.resource_id != report_id:
        raise HTTPException(404, "当前报告没有正在运行的智能回归")
    request_invocation_cancel(active.invocation_id)
    return {"stopping": True}
