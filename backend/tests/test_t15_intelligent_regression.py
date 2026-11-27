"""T15: regression recommendation inheritance, scoped verification, and asset safety."""

import json

import pytest

from app import intelligent_regression as regression
from app.database import open_database
from app.fact_report_models import ReportAnalysis, ReportAnalysisOutput
from app.siliconflow import ModelErrorKind, SiliconFlowError
from tests import test_t05_report_ai_gate as t05
from tests.test_t13_report_source_snapshot import _batch, _create_group, _report

prepared = t05.prepared
enable_ai = t05.enable_ai


def endpoint(report):
    return f"/api/fact-reports/{report['id']}/intelligent-regression"


def ready(prepared, monkeypatch):
    client, _, _, _, report = prepared
    enable_ai(client, monkeypatch)
    monkeypatch.setenv("REPORT_ANALYSIS_MODE", "mock")
    assert client.post(f"/api/fact-reports/{report['id']}/analysis").json()["status"] == "completed"
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "mock")

    recommendations = []
    directions = []
    risks = []
    for index, module in enumerate(report["snapshot"]["modules"]):
        if not module["records"]:
            continue
        reference = f"record:{index}:0"
        title = module["name"]
        recommendations.append(
            {
                "content": f"复测{title}中已验证的关键场景，确认本次发现不会在目标版本复现",
                "evidence_refs": [reference],
            }
        )
        directions.append(
            {
                "dimension": "functional",
                "priority": "high",
                "title": f"{title}关键场景复测",
                "coverage_gap": "确认已验证场景在目标版本中的表现",
                "risk": "来源报告记录了需要复核的测试结果",
                "direction": "复现来源场景并核对可观察结果",
                "evidence_refs": [reference],
            }
        )
        risks.append(
            {
                "content": f"{title}存在需要复核的测试结果",
                "evidence_refs": [reference],
            }
        )
    first_ref = recommendations[0]["evidence_refs"][0]
    analysis_output = ReportAnalysisOutput.model_validate(
        {
            "risks": risks,
            "additional_verifications": [],
            "regression_recommendations": recommendations,
            "stage_recommendation": {
                "suggestion": "优先复核报告中的回归风险",
                "content": "报告建议只是分析线索，需结合事实重新判断",
                "evidence_refs": [first_ref],
            },
            "test_directions": directions,
        }
    )
    completed_analysis = ReportAnalysis(
        status="completed",
        message="报告 AI 总体分析已完成",
        output=analysis_output,
    )
    monkeypatch.setattr(
        regression,
        "latest_analysis",
        lambda _connection, report_id: (
            completed_analysis
            if report_id == report["id"]
            else ReportAnalysis(status="not_enabled", message="辅助报告未进行 AI 总体分析", output=None)
        ),
    )
    return client, report


def _load_inputs(report):
    with open_database() as connection:
        inputs, catalogs = regression.load_inputs(connection, report["id"], [])
    return inputs, catalogs


def set_report_recommendations(monkeypatch, report, recommendations):
    inputs, _ = _load_inputs(report)
    analysis_payload = dict(inputs["main"]["overall_analysis"])
    analysis_payload["regression_recommendations"] = recommendations
    output = ReportAnalysisOutput.model_validate(analysis_payload)
    completed = ReportAnalysis(
        status="completed",
        message="报告 AI 总体分析已完成",
        output=output,
    )
    monkeypatch.setattr(
        regression,
        "latest_analysis",
        lambda _connection, report_id: (
            completed
            if report_id == report["id"]
            else ReportAnalysis(status="not_enabled", message="辅助报告未进行 AI 总体分析", output=None)
        ),
    )
    return inputs








def _detail_output(payload):
    candidates = []
    for target in payload["targets"]:
        candidates.append(
            {
                "target_id": target["target_id"],
                "title": target["title"],
                "case_type": "manual",
                "module": target["module"],
                "priority": target["priority"],
                "test_item": target["test_item"],
                "reason": target["reason"],
                "preconditions": "目标设备和软件版本已部署，测试环境与原报告保持可比。",
                "input": "使用报告中对应的设备、配置和测试数据。",
                "steps": "1. 准备目标版本和设备环境\n2. 执行目标异常恢复场景\n3. 检查恢复后的文件状态和可读性",
                "expected_result": "恢复过程符合产品规格，生成文件可读取且内容完整；未定义的数值阈值按产品规格评审。",
                "sources": target["evidence_refs"],
                "completion_status": "ready",
            }
        )
    return {"candidates": candidates, "deferred_targets": []}








def test_case_number_shorthand_resolves_all_named_existing_records():
    content = "复测 EGO-SYNC-001/002/003，确认三个场景均正常。"
    assert regression._case_number_is_mentioned("EGO-SYNC-001", content)
    assert regression._case_number_is_mentioned("EGO-SYNC-002", content)
    assert regression._case_number_is_mentioned("EGO-SYNC-003", content)
    assert not regression._case_number_is_mentioned("EGO-SYNC-004", content)


def test_target_record_resolution_does_not_treat_supporting_records_as_retests():
    unit = {
        "content": "修复后应复测 record:0:1，record:0:0 仅作为历史对照。",
        "record_refs": ["record:0:0", "record:0:1"],
        "module_names": ["模块 A"],
    }
    payload = {
        "related_case_index": [
            {"module": "模块 A", "case_number": "CASE-001", "record_ref": "record:0:0"},
            {"module": "模块 A", "case_number": "CASE-002", "record_ref": "record:0:1"},
        ],
        "related_modules": [{"name": "模块 A", "ref": "module:0"}],
    }
    assert regression._recommendation_target_record_refs(unit, payload) == {"record:0:1"}
    assert regression._recommendation_needs_ai_review(unit, payload) is False


def test_existing_case_identity_uses_record_ref_when_case_number_repeats():
    inputs = {
        "main": {
            "report_id": 14,
            "facts": {
                "modules": [
                    {
                        "name": "录像完整性",
                        "records": [
                            {
                                "ref": "record:0:0",
                                "case_number": "EGO-REC-001",
                                "title": "异常断电后的文件完整性（人工）",
                                "status": "passed",
                                "source": "manual",
                            },
                            {
                                "ref": "record:0:1",
                                "case_number": "EGO-REC-001",
                                "title": "异常断电后的文件完整性（自动化）",
                                "status": "failed",
                                "source": "automation",
                            },
                        ],
                    }
                ]
            },
        }
    }
    catalogs = {
        14: {
            "record:0:0": "人工用例已通过",
            "record:0:1": "自动化用例失败",
        }
    }
    draft = regression.RegressionExistingCaseDraft(
        module="录像完整性",
        case_number="EGO-REC-001",
        record_ref="record:0:1",
        priority="high",
        reason="自动化记录失败，需要复测。",
        evidence_refs=[{"report_id": 14, "evidence_ref": "record:0:1"}],
    )
    validated = regression._validate_existing_drafts([draft], inputs, catalogs)
    assert len(validated) == 1
    assert validated[0]["record_ref"] == "record:0:1"
    assert validated[0]["case_number"] == "EGO-REC-001"


def test_request_options_stream_g05_and_keep_output_budget():
    config = regression._regression_batch_config()
    assert config.modules_per_batch == 2
    assert config.records_per_batch == 20
    assert regression._regression_request_options("siliconflow", "Qwen/Qwen3.8-27B", config) == {
        "stream": True,
        "max_output_tokens": config.output_reserve_tokens,
    }
    assert regression._regression_request_options("deepseek", "deepseek-chat", config) == {
        "stream": True,
        "max_output_tokens": config.output_reserve_tokens,
    }
    detail_config = regression._regression_detail_batch_config("siliconflow", "deepseek-ai/DeepSeek-V4.1-Flash", config)
    assert detail_config.output_reserve_tokens == 40960
    assert regression._regression_detail_batch_size("siliconflow", "deepseek-ai/DeepSeek-V4.1-Flash") == 64
    assert regression._regression_request_options(
        "siliconflow",
        "deepseek-ai/DeepSeek-V4.1-Flash",
        detail_config,
        stage="intelligent_regression_detail",
    ) == {
        "stream": True,
        "max_output_tokens": 40960,
        "thinking_budget": 2048,
    }
    assert regression._regression_detail_batch_size("deepseek", "deepseek-chat") == 8


def test_detail_batch_layout_can_be_restored_from_checkpoint_plan(prepared, monkeypatch):
    _, report = ready(prepared, monkeypatch)
    inputs, catalogs = _load_inputs(report)
    first_module = next(module for module in inputs["main"]["facts"]["modules"] if module["records"])
    first_record = first_module["records"][0]
    first = {
        "module": first_module["name"],
        "title": "录像异常恢复后的文件完整性",
        "test_item": "异常恢复与文件完整性",
        "priority": "high",
        "reason": "报告事实表明异常恢复路径存在回归风险。",
        "coverage_gap": "现有报告用例未独立验证恢复后的文件可读性和完整性。",
        "evidence_refs": [{"report_id": report["id"], "evidence_ref": first_record["ref"]}],
    }
    evidence = first["evidence_refs"]
    output = {
        "analysis_sections": {
            "regression_necessity": {"content": "定向回归", "evidence_refs": evidence},
            "impact_analysis": {"content": "影响范围", "evidence_refs": evidence},
            "execution_strategy": {"content": "优先复测", "evidence_refs": evidence},
            "execution_readiness": {"content": "确认环境", "evidence_refs": evidence},
        },
        "existing_case_recommendations": [],
        "new_case_targets": [first],
    }
    output["new_case_targets"] = [
        first,
        {
            **first,
            "title": "录像异常恢复后的重复启动检查",
            "test_item": "恢复后重复启动",
            "reason": "需要确认恢复后再次启动不会引入新的异常。",
            "coverage_gap": "缺少恢复完成后再次启动的独立验证。",
        },
    ]
    config = regression._regression_batch_config()

    initial_units = regression._build_regression_detail_units(output, inputs, catalogs, config)
    assert len(initial_units) == 1
    saved_batches = [[initial_units[0]["target_ids"][0]], [initial_units[0]["target_ids"][1]]]

    resumed_units = regression._build_regression_detail_units(
        output, inputs, catalogs, config, target_batches=saved_batches
    )

    assert [unit["target_ids"] for unit in resumed_units] == saved_batches
    assert "case_index" not in resumed_units[0]["payload"]["modules"][0]
    assert len(resumed_units[0]["payload"]["modules"][0]["related_records"]) == 1


def test_main_requires_successful_report_analysis(prepared, monkeypatch):
    client, _, _, _, report = prepared
    enable_ai(client, monkeypatch)
    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 409, response.text


def test_mock_pipeline_inherits_report_recommendations_without_model_calls(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 200, response.text
    data = response.json()
    inputs, _ = _load_inputs(report)
    expected = inputs["main"]["overall_analysis"]["regression_recommendations"]
    assert data["schema_version"] == 3
    assert data["generation_status"] == "complete_ai"
    assert data["analysis_mode"] == "mock"
    assert data["ai_call_count"] == 0
    assert set(data["analysis_sections"]) == {
        "regression_necessity",
        "impact_analysis",
        "execution_strategy",
        "execution_readiness",
    }
    assert "generation_mode" not in data
    assert "ai_enhancement_status" not in data
    assert data["candidate_count"] == len(data["candidates"]) == 0
    assert len(data["inherited_recommendations"]) == len(expected)
    assert all(item["status"] == "inherited" for item in data["inherited_recommendations"])
    assert data["key_changes"] is None
    assert data["summary"]
    assert set(data["report_fingerprints"]) == {str(report["id"])}
    assert client.get(f"/api/fact-reports/{report['id']}").json()["snapshot"] == report["snapshot"]
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None

def test_selected_ai_configuration_is_required_before_g05_run(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    monkeypatch.setattr(regression, "get_selected_snapshot", lambda _connection: None)
    monkeypatch.setattr(
        regression,
        "get_provider_adapter",
        lambda _provider: pytest.fail("未配置 AI 时不允许退回本地生成"),
    )
    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 409
    assert "有效的 AI 配置" in response.json()["detail"]
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None


def test_one_click_inherits_report_recommendations_without_unnecessary_model_calls(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    inputs, _ = _load_inputs(report)
    monkeypatch.setattr(
        regression,
        "get_provider_adapter",
        lambda _provider: pytest.fail("原建议和证据可直接核验时不应调用模型"),
    )

    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 200, response.text
    data = response.json()
    expected = inputs["main"]["overall_analysis"]["regression_recommendations"]
    assert data["generation_status"] == "complete_ai"
    assert data["analysis_mode"] == "inheritance_only"
    assert data["ai_call_count"] == 0
    assert len(data["inherited_recommendations"]) == len(expected)
    assert [item["content"] for item in data["inherited_recommendations"]] == [
        item["content"] for item in expected
    ]
    assert all(item["status"] == "inherited" for item in data["inherited_recommendations"])
    assert len(data["existing_case_recommendations"]) == len(expected)
    assert data["candidate_count"] == 0
    assert data["report_fingerprints"][str(report["id"])] == inputs["main"]["fact_fingerprint"]

def test_only_ambiguous_recommendation_uses_scoped_incremental_ai_and_detail_generation(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    refs = ["record:0:0", "record:1:0"]
    recommendation = {
        "content": "若后续修复跨模块采集链路，应核验相关模块的回归覆盖是否完整。",
        "evidence_refs": refs,
    }
    set_report_recommendations(monkeypatch, report, [recommendation])
    calls = []

    class Adapter:
        request_logs = []

        def generate_json(self, **kwargs):
            calls.append(kwargs)
            payload = json.loads(kwargs["evidence_json"])
            if kwargs["stage"] == "intelligent_regression_review":
                assert "main_overall_analysis" not in payload
                assert len(payload["related_modules"]) == 2
                assert all(len(module["records"]) == 1 for module in payload["related_modules"])
                assert payload["recommendation"]["content"] == recommendation["content"]
                return {
                    "assessment": "aligned",
                    "assessment_note": "两条关联记录均已核验，当前没有可复用用例覆盖的独立新增场景。",
                    "existing_case_recommendations": [],
                    "new_case_targets": [
                        {
                            "module": "跨模块",
                            "title": "跨模块采集恢复后的数据一致性",
                            "test_item": "采集恢复与数据一致性",
                            "priority": "high",
                            "reason": "报告建议涉及两个模块的协同恢复。",
                            "coverage_gap": "需要验证两个模块协同恢复后的数据一致性。",
                            "evidence_refs": [
                                {"report_id": report["id"], "evidence_ref": ref}
                                for ref in refs
                            ],
                        }
                    ],
                    "review_notes": [],
                }
            if kwargs["stage"] == "intelligent_regression_detail":
                return _detail_output(payload)
            raise AssertionError(f"意外 AI 阶段：{kwargs['stage']}")

    monkeypatch.setattr(regression, "get_provider_adapter", lambda _provider: Adapter())
    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["generation_status"] == "complete_ai"
    assert data["analysis_mode"] == "incremental_ai"
    assert data["ai_call_count"] == 2
    assert len(data["inherited_recommendations"]) == 1
    assert data["inherited_recommendations"][0]["content"] == recommendation["content"]
    assert data["candidate_count"] == 1
    candidate = data["candidates"][0]
    assert candidate["title"] == "跨模块采集恢复后的数据一致性"
    assert candidate["preconditions"] and candidate["input"] and candidate["steps"]
    assert candidate["expected_result"]
    assert candidate["completion_status"] == "ready"
    assert candidate["sources"]
    assert [call["stage"] for call in calls] == [
        "intelligent_regression_review",
        "intelligent_regression_detail",
    ]

def test_invalid_original_evidence_is_preserved_and_marked_for_review(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    recommendation = {
        "content": "若修复采集链路，应复测相关场景。",
        "evidence_refs": ["not-a-real-reference"],
    }
    set_report_recommendations(monkeypatch, report, [recommendation])
    monkeypatch.setattr(
        regression,
        "get_provider_adapter",
        lambda _provider: pytest.fail("无效原始证据不应通过模型补造"),
    )
    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 200, response.text
    data = response.json()
    inherited = data["inherited_recommendations"][0]
    assert inherited["content"] == recommendation["content"]
    assert inherited["evidence_refs"] == ["not-a-real-reference"]
    assert inherited["status"] == "review_required"
    assert "无法在主报告冻结快照中定位" in inherited["assessment_note"]
    assert data["candidate_count"] == 0
    assert client.get(endpoint(report) + "/current").json()["result"]["invocation_id"] == data["invocation_id"]
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None

def test_incremental_ai_failure_preserves_original_recommendation_and_publishes_other_results(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    first = client.post(endpoint(report), json={"report_ids": []})
    assert first.status_code == 200, first.text
    previous = first.json()

    refs = ["record:0:0", "record:1:0"]
    recommendation = {
        "content": "若后续修复跨模块链路，应核验相关用例覆盖是否完整。",
        "evidence_refs": refs,
    }
    set_report_recommendations(monkeypatch, report, [recommendation])
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    calls = []

    class FailedAdapter:
        request_logs = []

        def generate_json(self, **kwargs):
            calls.append(kwargs)
            raise SiliconFlowError(
                ModelErrorKind.NETWORK,
                "模型响应传输中断",
                False,
                stage=kwargs["stage"],
                diagnostic="RemoteDisconnected",
                elapsed_ms=240300,
            )

    monkeypatch.setattr(regression, "get_provider_adapter", lambda _provider: FailedAdapter())
    result = client.post(endpoint(report) + "?force=true", json={"report_ids": []})
    assert result.status_code == 200, result.text
    data = result.json()
    assert len(calls) == 1
    assert data["analysis_mode"] == "incremental_ai"
    assert data["ai_call_count"] == 1
    inherited = data["inherited_recommendations"][0]
    assert inherited["content"] == recommendation["content"]
    assert inherited["evidence_refs"] == refs
    assert inherited["status"] == "review_required"
    assert "增量核验未完成" in inherited["assessment_note"]
    assert data["candidate_count"] == 0
    current = client.get(endpoint(report) + "/current")
    assert current.json()["result"]["invocation_id"] != previous["invocation_id"]
    assert current.json()["result"]["inherited_recommendations"][0]["content"] == recommendation["content"]
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None



def test_auxiliary_report_without_ai_can_be_used_for_version_comparison(prepared, monkeypatch):
    client, project_id, _, _, report = prepared
    _, other_version, other_group = _create_group(client, project_id=project_id, version="EVT-0")
    _, batch = _batch(client, other_version, other_group, "passed")
    auxiliary = _report(client, other_group, automation_execution_id=None, manual_batch_ids=[batch]).json()
    assert auxiliary["analysis"]["status"] == "not_enabled"
    client, report = ready(prepared, monkeypatch)
    response = client.post(endpoint(report), json={"report_ids": [auxiliary["id"]]})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["auxiliary_report_ids"] == [auxiliary["id"]]
    assert result["key_changes"] is not None
    cited_ids = {item["report_id"] for item in result["key_changes"]["evidence_refs"]}
    assert report["id"] in cited_ids and auxiliary["id"] in cited_ids


def test_legacy_local_payload_is_read_but_marked_incomplete(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    response = client.post(endpoint(report), json={"report_ids": []})
    assert response.status_code == 200, response.text
    legacy = response.json()
    legacy["schema_version"] = 1
    legacy.pop("analysis_sections", None)
    legacy.pop("generation_status", None)
    legacy["generation_mode"] = "local"
    legacy["ai_enhancement_status"] = "not_requested"
    parsed = regression.RegressionResult.model_validate(legacy)
    assert parsed.generation_status == "legacy_incomplete"
    assert parsed.schema_version == 1


def test_same_input_guard_only_applies_to_complete_ai_result(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    first = client.post(endpoint(report), json={"report_ids": []})
    assert first.status_code == 200, first.text
    info = client.post(endpoint(report) + "/repeat-info", json={"report_ids": []})
    assert info.status_code == 200, info.text
    assert info.json()["same_input"] is True
    legacy = first.json()
    legacy["schema_version"] = 1
    legacy.pop("analysis_sections", None)
    legacy.pop("generation_status", None)
    legacy["generation_mode"] = "local"
    row = {
        "input_fingerprint": legacy["input_fingerprint"],
        "config_fingerprint": legacy["config_fingerprint"],
        "prompt_version": legacy["prompt_version"],
        "is_mock": int(legacy["is_mock"]),
        "payload": json.dumps(legacy, ensure_ascii=False),
    }
    assert not regression._same_input(
        row,
        legacy["input_fingerprint"],
        legacy["config_fingerprint"],
        True,
    )


def test_resume_reuses_completed_recommendation_checkpoint(prepared, monkeypatch):
    client, report = ready(prepared, monkeypatch)
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    refs = ["record:0:0", "record:1:0"]
    recommendations = [
        {
            "content": f"若修复跨模块链路，核验相关覆盖是否完整（第 {index + 1} 项）。",
            "evidence_refs": refs,
        }
        for index in range(2)
    ]
    set_report_recommendations(monkeypatch, report, recommendations)
    calls = []

    class Adapter:
        request_logs = []

        def generate_json(self, **kwargs):
            calls.append(kwargs)
            assert kwargs["stage"] == "intelligent_regression_review"
            return {
                "assessment": "aligned",
                "assessment_note": "关联记录已核验。",
                "existing_case_recommendations": [],
                "new_case_targets": [],
                "review_notes": [],
            }

    adapter = Adapter()
    monkeypatch.setattr(regression, "get_provider_adapter", lambda _provider: adapter)
    original_save = regression.RegressionCheckpoints.save
    save_count = 0

    def fail_second_checkpoint(self, key, index, output):
        nonlocal save_count
        save_count += 1
        if save_count == 2:
            raise ValueError("模拟第二条建议检查点写入中断")
        return original_save(self, key, index, output)

    monkeypatch.setattr(regression.RegressionCheckpoints, "save", fail_second_checkpoint)
    failed = client.post(endpoint(report), json={"report_ids": []})
    assert failed.status_code == 422, failed.text
    assert len(calls) == 2

    info = client.post(endpoint(report) + "/repeat-info", json={"report_ids": []})
    assert info.status_code == 200, info.text
    assert info.json()["resume_available"] is True
    assert info.json()["completed_batches"] == 1
    assert info.json()["total_recommendations"] == 2
    calls_before_resume = len(calls)

    monkeypatch.setattr(regression.RegressionCheckpoints, "save", original_save)
    resumed = client.post(
        endpoint(report),
        json={"report_ids": [], "resume": True},
    )
    assert resumed.status_code == 200, resumed.text
    data = resumed.json()
    assert data["generation_status"] == "complete_ai"
    assert len(data["inherited_recommendations"]) == 2
    assert len(calls) == calls_before_resume + 1
    assert data["ai_call_count"] == 2
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None
