"""报告 AI 契约回归：真实 Schema、有限修复、明确事实引用。"""

import json
import sqlite3

import pytest

from app.ai_batching import BatchConfig, semantic_batches, split_batch
from app.ai_invocation import AiInvocationCancelled
from app.fact_report_models import ProfessionalReportAnalysisOutput, ReportAnalysisOutput
from app.report_analysis import _from_row, _generate_validated_output
from app.report_analysis_batching import validate_professional_output
from app.report_analysis_contract import (
    BATCH_PROMPT_VERSION,
    REPAIR_PROMPT_VERSION,
    REPORT_PROMPT_VERSION,
    missing_simulation_analysis,
    normalize_report_output,
    professional_to_stored,
    report_system_prompt,
    synthesize_overall_evaluation,
)
from app.report_analysis_inputs import analysis_input, build_mock_analysis, source_catalog_context
from app.siliconflow import ModelErrorKind, SiliconFlowError
from app.structured_repair import RepairBudget


class Lease:
    cancelled = False

    def cancel_requested(self):
        return self.cancelled


class Adapter:
    max_calls = 10

    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
        self.call_count = 0

    def generate_json(self, **kwargs):
        self.calls.append(kwargs)
        self.call_count += 1
        return next(self.responses)


def output(ref="record:0:0"):
    return {
        "test_directions": [
            {
                "dimension": "functional",
                "priority": "high",
                "title": "功能复核",
                "coverage_gap": "仅包含当前记录",
                "risk": "覆盖有限",
                "direction": "复核记录",
                "evidence_refs": [ref],
            }
        ],
        "verified_strengths": [],
        "regression_recommendations": [],
        "stage_recommendation": {
            "suggestion": "人工复核",
            "content": "建议仅供参考",
            "evidence_refs": ["stage_progress"],
        },
    }


def invoke(adapter, *, batch=False, budget=None, lease=None):
    return _generate_validated_output(
        adapter=adapter,
        api_key="fake-key",
        model="test-model",
        data={"stage_progress": {"conclusion": "事实"}, "modules": []},
        refs={"stage_progress", "record:0:0"},
        config=BatchConfig(),
        lease=lease or Lease(),
        repair_budget=budget or RepairBudget(10),
        batch=batch,
    )


@pytest.mark.parametrize("batch", [False, True])
def test_prompt_uses_schema_and_exact_reference_allowlist(batch):
    adapter = Adapter([output()])
    result = invoke(adapter, batch=batch)
    assert result.test_directions == ProfessionalReportAnalysisOutput.model_validate(output()).test_directions
    assert result.risks[0].content == "功能复核：覆盖有限"
    assert result.additional_verifications[0].content == "功能复核：复核记录"
    assert len(adapter.calls) == 1
    call = adapter.calls[0]
    assert call["prompt_version"] == (BATCH_PROMPT_VERSION if batch else REPORT_PROMPT_VERSION)
    schema = json.loads(call["system_prompt"].split("输出契约 JSON Schema：")[1])
    assert schema == ProfessionalReportAnalysisOutput.model_json_schema()
    assert set(schema["required"]) == set(output())
    assert json.loads(call["evidence_json"])["allowed_evidence_refs"] == ["record:0:0", "stage_progress"]


def test_professional_analysis_prompt_adapts_to_object_and_requires_a_real_quality_evaluation():
    for batch in (False, True):
        prompt = report_system_prompt(batch=batch)
        for requirement in (
            "资深软硬件、嵌入式、Web、移动应用及系统集成测试工程师",
            "硬件与配套软件",
            "Web 关注业务流程",
            "App 关注业务流程",
            "项目说明、产品版本说明及版本补充信息",
            "来源文件名称",
            "最多三层",
            "覆盖缺口",
            "data_driven_simulation",
            "优先级",
            "不编写测试步骤",
            "目录未纳入本报告不代表未执行或失败",
            "边界值",
            "运行安全",
            "条件式回归建议",
            "不能断言整个项目从未测试",
            "已验证成果",
            "verified_strengths",
            "没有明确验收标准",
            "禁止使用“多批次分析”",
            "最终总体评价由程序在汇总全部批次的事实记录后生成",
            "stage_recommendation.suggestion 只用一句话概括本批已见证据的局部状态",
            "content 最多用一句话说明本批依据",
            "不得在单批输出中总结整个项目",
            "总体评价分区",
            "质量状态由程序依据事实记录计算",
            "module:N 或 record:N:M",
            "正文必须使用自然语言",
            "不得在正文出现 module:N、record:N:M",
            "内部证据标识只能放入 evidence_refs",
            "避免堆砌参数名、字段名和用例编号",
        ):
            assert requirement in prompt


def test_mock_report_analysis_emits_module_specific_regression_seeds():
    output = build_mock_analysis(
        {
            "modules": [
                {
                    "ref": "module:0",
                    "name": "蓝牙连接",
                    "records": [
                        {
                            "ref": "record:0:0",
                            "case_number": "BT-001",
                            "status": "failed",
                        }
                    ],
                },
                {"ref": "module:1", "name": "无执行记录模块", "records": []},
            ]
        }
    )
    assert len(output.regression_recommendations) == 1
    assert output.regression_recommendations[0].evidence_refs == ["record:0:0"]
    assert output.test_directions[0].evidence_refs == ["record:0:0"]


def test_simulation_mode_and_profile_references_survive_batching():
    data, refs = analysis_input(
        {
            "modules": [],
            "cross_module_issues": [],
            "stage_progress": {"conclusion": "建议进入下一阶段"},
            "scope_overview": {"automation_case_count": 3, "manual_case_count": 0},
            "basic_information": {
                "project_name": "头环项目",
                "product_name": "双摄设备",
                "project_description": "多传感器图像采集产品",
                "product_version": "EVT1",
                "product_version_name": "工程验证版本",
                "product_version_description": "本阶段开发计划：完成图像链路验证",
                "version_ai_context": "本轮重点关注四路图像同步",
                "automation_execution": {"execution_mode": "data_driven_simulation"},
                "manual_batches": [],
            },
        }
    )
    assert {"execution_context", "scope_overview", "project_context"} <= refs
    assert data["project_context"]["project_description"] == "多传感器图像采集产品"
    assert data["project_context"]["product_version_description"] == "本阶段开发计划：完成图像链路验证"
    data["product_profile"] = {"physical_keys": 2, "cameras": 2}
    batch = semantic_batches(data, BatchConfig())[0]
    assert batch["execution_context"]["automation_execution"]["execution_mode"] == "data_driven_simulation"
    assert {"product_profile", "execution_context", "scope_overview", "project_context"} <= set(batch["refs"])
    raw = output()
    raw["test_directions"] = []
    assert missing_simulation_analysis(validate_professional_output(raw, refs), data)
    raw = output("execution_context")
    assert not missing_simulation_analysis(validate_professional_output(raw, refs), data)


def test_overall_evaluation_acknowledges_verified_results_and_does_not_hide_real_failures():
    raw = output()
    raw["verified_strengths"] = [
        {
            "content": "蓝牙连接的人工测试已通过。",
            "evidence_refs": ["record:0:0"],
        }
    ]
    raw["test_directions"] = [
        {
            "dimension": "reliability",
            "priority": "high",
            "title": "录制恢复",
            "coverage_gap": "异常恢复场景仍有缺口",
            "risk": "录制中断后可能无法恢复",
            "direction": "补齐异常中断后的恢复验证",
            "evidence_refs": ["record:0:1"],
        }
    ]
    stored = professional_to_stored(validate_professional_output(raw, {"stage_progress", "record:0:0", "record:0:1"}))
    result = synthesize_overall_evaluation(
        stored,
        {
            "execution_context": {},
            "modules": [
                {
                    "name": "蓝牙连接",
                    "records": [
                        {
                            "ref": "record:0:0",
                            "case_number": "BT-001",
                            "source": "人工",
                            "status": "passed",
                        }
                    ],
                },
                {
                    "name": "录制恢复",
                    "records": [
                        {
                            "ref": "record:0:1",
                            "case_number": "REC-001",
                            "source": "人工",
                            "status": "failed",
                        }
                    ],
                },
            ],
        },
    )

    assert result.quality_status == "not_met"
    assert "1 项已确认的实际执行不通过记录" in result.stage_recommendation.suggestion
    assert "已验证成果" not in result.stage_recommendation.content
    assert "本轮纳入报告的执行记录共 2 项" in result.stage_recommendation.content
    assert result.verified_strengths[0].content == "蓝牙连接的人工测试已通过。"
    assert result.verified_strengths[0].evidence_refs == ["record:0:0"]
    assert result.overall_evaluation is not None
    assert any("录制恢复" in item.content for item in result.overall_evaluation.main_issues)
    assert any("录制恢复" in item.content for item in result.overall_evaluation.quality_risks)
    assert any("补齐异常中断后的恢复验证" in item.content for item in result.overall_evaluation.next_steps)


def test_conflicting_automation_and_manual_facts_are_not_promoted_to_a_product_failure():
    stored = professional_to_stored(
        validate_professional_output(output(), {"stage_progress", "record:0:0", "record:0:1"})
    )
    result = synthesize_overall_evaluation(
        stored,
        {
            "execution_context": {},
            "modules": [
                {
                    "name": "视频录制",
                    "records": [
                        {
                            "ref": "record:0:0",
                            "module": "视频录制",
                            "case_number": "REC-001",
                            "title": "连续录制",
                            "test_item": "录制完整性",
                            "source": "自动化",
                            "status": "failed",
                            "result_consistency": "自动化与人工结果不一致",
                        },
                        {
                            "ref": "record:0:1",
                            "module": "视频录制",
                            "case_number": "REC-001",
                            "title": "连续录制",
                            "test_item": "录制完整性",
                            "source": "人工",
                            "status": "passed",
                            "result_consistency": "自动化与人工结果不一致",
                        },
                    ],
                }
            ],
        },
    )

    assert result.quality_status == "undetermined"
    assert "失败记录存在来源结果冲突" in result.stage_recommendation.suggestion
    assert result.overall_evaluation is not None
    assert any(
        "自动化与人工结果不一致" in item.content and "尚不能直接认定为产品缺陷" in item.content
        for item in result.overall_evaluation.main_issues
    )


def test_simulation_failure_cannot_be_presented_as_a_real_product_failure():
    stored = professional_to_stored(validate_professional_output(output(), {"stage_progress", "record:0:0"}))
    result = synthesize_overall_evaluation(
        stored,
        {
            "execution_context": {"automation_execution": {"execution_mode": "data_driven_simulation"}},
            "modules": [
                {
                    "name": "图像帧率",
                    "records": [
                        {
                            "ref": "record:0:0",
                            "case_number": "IMG-FPS-001",
                            "source": "自动化",
                            "status": "failed",
                        }
                    ],
                }
            ],
        },
    )

    assert result.quality_status == "undetermined"
    assert "模拟执行结果尚未由实机或人工记录核实" in result.stage_recommendation.suggestion
    assert result.verified_strengths == []
    assert result.overall_evaluation is not None
    assert any("自动化模拟结果待核查" in item.content for item in result.overall_evaluation.main_issues)
    assert all("产品不通过" not in item.content for item in result.overall_evaluation.main_issues)


def test_all_passed_manual_scope_is_acknowledged_without_claiming_whole_product_quality():
    stored = professional_to_stored(validate_professional_output(output(), {"stage_progress", "record:0:0"}))
    result = synthesize_overall_evaluation(
        stored,
        {
            "execution_context": {},
            "modules": [
                {
                    "name": "设备连接",
                    "records": [
                        {
                            "ref": "record:0:0",
                            "case_number": "CONN-001",
                            "source": "人工",
                            "status": "passed",
                        }
                    ],
                }
            ],
        },
    )

    assert result.quality_status == "met"
    assert "本轮选定范围内的 1 项有效执行记录全部通过" in result.stage_recommendation.suggestion
    assert "不外推至未纳入本报告的其他产品能力" in result.stage_recommendation.suggestion
    assert result.verified_strengths[0].content == "设备连接：本轮纳入的 1 项测试记录全部通过。"


def test_overall_evaluation_names_the_actual_product_and_version():
    stored = professional_to_stored(validate_professional_output(output(), {"stage_progress", "record:0:0"}))
    result = synthesize_overall_evaluation(
        stored,
        {
            "project_context": {
                "project_name": "头环项目",
                "product_name": "数采头环",
                "product_version": "EVT1",
            },
            "execution_context": {},
            "modules": [
                {
                    "name": "视频录制",
                    "records": [
                        {
                            "ref": "record:0:0",
                            "case_number": "REC-001",
                            "source": "人工",
                            "status": "passed",
                        }
                    ],
                }
            ],
        },
    )

    assert result.quality_status == "met"
    assert result.stage_recommendation.suggestion.startswith("数采头环（版本 EVT1）")
    assert "评估对象：数采头环（版本 EVT1）" in result.stage_recommendation.content


def test_saved_analysis_is_resynthesized_from_its_fact_snapshot_without_another_model_call():
    stored = professional_to_stored(
        validate_professional_output(output(), {"stage_progress", "record:0:0", "record:0:1"})
    )
    input_snapshot = {
        "project_context": {"project_name": "头环项目", "product_name": "数采头环", "product_version": "EVT1"},
        "execution_context": {},
        "modules": [
            {
                "name": "视频录制",
                "records": [
                    {
                        "ref": "record:0:0",
                        "module": "视频录制",
                        "case_number": "REC-001",
                        "title": "连续录制",
                        "test_item": "文件完整性",
                        "source": "人工",
                        "status": "passed",
                    },
                    {
                        "ref": "record:0:1",
                        "module": "视频录制",
                        "case_number": "REC-002",
                        "title": "异常恢复",
                        "test_item": "异常恢复",
                        "source": "人工",
                        "status": "blocked",
                    },
                ],
            }
        ],
    }
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT 'completed' AS status, ? AS output, ? AS input_snapshot, 7 AS id",
        (stored.model_dump_json(), json.dumps(input_snapshot, ensure_ascii=False)),
    ).fetchone()

    result = _from_row(row)

    assert result.output is not None
    assert result.output.quality_status == "undetermined"
    assert result.output.overall_evaluation is not None
    assert any("测试阻塞" in item.content for item in result.output.overall_evaluation.main_issues)
    assert "数采头环（版本 EVT1）" in result.output.stage_recommendation.content


def test_analysis_input_includes_selected_case_requirements_and_source_traceability():
    data, refs = analysis_input(
        {
            "modules": [
                {
                    "name": "图像输出",
                    "conclusion": "通过",
                    "counts": {},
                    "records": [
                        {
                            "case_number": "IMG-001",
                            "title": "四路视频输出",
                            "test_item": "分辨率一致性",
                            "test_type": "manual",
                            "case_type": "功能",
                            "priority": "high",
                            "test_environment": "实验室",
                            "preconditions": "四路相机均已连接",
                            "input": "3840×2160",
                            "expected_result": "四路输出分辨率一致",
                            "source_filename": "EVT1_图像测试用例.xlsx",
                            "source": "人工",
                            "status": "passed",
                            "message": "四路输出一致",
                            "result_consistency": "",
                        }
                    ],
                }
            ],
            "cross_module_issues": [],
            "stage_progress": {"conclusion": "事实"},
            "scope_overview": {},
            "basic_information": {},
        }
    )
    record = data["modules"][0]["records"][0]
    assert record["expected_result"] == "四路输出分辨率一致"
    assert record["preconditions"] == "四路相机均已连接"
    assert record["source_filename"] == "EVT1_图像测试用例.xlsx"
    assert "record:0:0" in refs


def test_deterministic_normalization_needs_no_second_model_request():
    raw = output()
    raw["test_directions"][0]["evidence_refs"] = "record:0:0"
    adapter = Adapter([raw])
    assert invoke(adapter).test_directions[0].direction == "复核记录"
    assert len(adapter.calls) == 1
    assert raw["test_directions"][0]["evidence_refs"] == "record:0:0"


@pytest.mark.parametrize("ref", ["invented", None])
def test_missing_or_unknown_evidence_is_not_fabricated(ref):
    raw = output()
    if ref:
        raw["test_directions"][0]["evidence_refs"] = [ref]
    else:
        raw["test_directions"][0].pop("evidence_refs")
    with pytest.raises(ValueError):
        validate_professional_output(normalize_report_output(raw), {"stage_progress", "record:0:0"})


def test_repair_uses_same_schema_without_reinjecting_bad_output():
    raw = output()
    raw["stage_recommendation"] = {"secret_payload_marker": "do-not-echo", "evidence_refs": ["stage_progress"]}
    adapter = Adapter([raw, output()])
    assert invoke(adapter).stage_recommendation.suggestion == "人工复核"
    assert len(adapter.calls) == 2
    repair = adapter.calls[1]
    assert repair["prompt_version"] == REPAIR_PROMPT_VERSION
    assert repair["system_prompt"] == report_system_prompt(repair=True)
    data = json.loads(repair["evidence_json"])
    assert "secret_payload_marker" not in repair["evidence_json"]
    assert data["allowed_evidence_refs"] == ["record:0:0", "stage_progress"]
    assert data["report_input"]["allowed_evidence_refs"] == data["allowed_evidence_refs"]


def test_repair_budget_shared_across_batches_and_invalid_result_stays_failed():
    budget = RepairBudget(10)
    bad = {"risks": []}
    first = Adapter([bad, output()])
    invoke(first, batch=True, budget=budget)
    second = Adapter([bad])
    with pytest.raises(SiliconFlowError) as caught:
        invoke(second, batch=True, budget=budget)
    assert caught.value.kind == ModelErrorKind.SCHEMA_VALIDATION
    assert len(second.calls) == 1


def test_cancelled_before_model_request():
    lease = Lease()
    lease.cancelled = True
    adapter = Adapter([])
    with pytest.raises(AiInvocationCancelled):
        invoke(adapter, lease=lease)
    assert not adapter.calls


def test_batch_and_split_preserve_global_context_and_correct_refs():
    data = {
        "stage_progress": {"conclusion": "事实"},
        "scope_overview": {"total": 3},
        "historical_reports": [{"ref": "history_report:7", "report_id": 7}],
        "cross_module_issues": [{"ref": "cross_issue:0"}],
        "product_profile": {"physical_keys": 3},
        "version_ai_context": "补充说明",
        "modules": [
            {"ref": "module:0", "records": [{"ref": "record:0:0"}, {"ref": "record:0:1"}]},
            {"ref": "module:1", "records": [{"ref": "record:1:0"}]},
        ],
    }
    batches = semantic_batches(data, BatchConfig(modules_per_batch=1))
    assert len(batches) == 2
    for batch in batches:
        for field in (
            "scope_overview",
            "historical_reports",
            "cross_module_issues",
            "product_profile",
            "version_ai_context",
        ):
            assert batch[field] == data[field]
        assert {"history_report:7", "cross_issue:0", "stage_progress"} <= set(batch["refs"])
    first, second = split_batch(batches[0])
    assert "record:0:0" in first["refs"] and "record:0:1" not in first["refs"]
    assert "record:0:1" in second["refs"] and "record:0:0" not in second["refs"]
    assert {"history_report:7", "cross_issue:0"} <= set(second["refs"])


def test_legacy_saved_analysis_still_readable():
    legacy = {
        "risks": [],
        "additional_verifications": [],
        "regression_recommendations": [],
        "stage_recommendation": output()["stage_recommendation"],
    }
    assert ReportAnalysisOutput.model_validate(legacy).test_directions is None
    with pytest.raises(ValueError):
        validate_professional_output(legacy, {"stage_progress"})


def test_catalog_only_current_version_and_no_execution_fields():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE source_test_cases (id, product_version_id, case_number, title, "
        "module, test_type, test_item, test_result)"
    )
    connection.executemany(
        "INSERT INTO source_test_cases VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1, 11, "A", "按键A", "按键", "功能", "按键A", "passed"),
            (2, 11, "B", "按键B", "按键", "功能", "按键B", "failed"),
            (3, 12, "C", "另一版本", "其他", "功能", "其他", "passed"),
        ],
    )
    data = {
        "modules": [
            {
                "name": "按键",
                "records": [
                    {
                        "case_number": "A",
                        "status": "passed",
                        "source_filename": "按键测试用例.xlsx",
                    }
                ],
            }
        ]
    }
    result = source_catalog_context(connection, 11, data)
    assert result["defined_count"] == 2
    assert result["matching_report_number_count"] == 1
    assert result["source_files"] == ["按键测试用例.xlsx"]
    encoded = json.dumps(result, ensure_ascii=False)
    assert "按键B" in encoded
    assert "另一版本" not in encoded
    assert "failed" not in encoded and "passed" not in encoded
    data["source_catalog"] = result
    data["stage_progress"] = {}
    batch = semantic_batches(data, BatchConfig())[0]
    assert batch["source_catalog"] == result
    assert "source_catalog" in batch["refs"]
