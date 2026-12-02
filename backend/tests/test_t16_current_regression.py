"""T16: project-current replacement, cancellation and failure atomicity for AI-first G05."""

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import intelligent_regression as regression
from app.ai_invocation import recover_interrupted_invocations
from app.database import open_database
from tests import test_t15_intelligent_regression as t15

prepared = t15.prepared


def _current(client, group):
    response = client.get(f"/api/test-groups/{group}/intelligent-regression/current")
    assert response.status_code == 200, response.text
    return response.json()["result"]


def _generate(client, report, *, force=False, resume=False):
    response = client.post(
        t15.endpoint(report) + ("?force=true" if force else ""),
        json={"report_ids": [], "resume": resume},
    )
    return response


def test_project_current_repeat_and_refresh(prepared, monkeypatch):
    client, project, _, group, _ = prepared
    client, report = t15.ready(prepared, monkeypatch)
    assert _current(client, group) is None
    first = _generate(client, report)
    assert first.status_code == 200, first.text
    assert _current(client, group) == first.json()
    with open_database() as connection:
        row = connection.execute(
            "SELECT payload FROM current_regression_recommendations WHERE project_id = ?",
            (project,),
        ).fetchone()
        stale_payload = json.loads(row["payload"])
        stale_payload["summary"] = "旧版摘要：只按模块列出回归优先级"
        connection.execute(
            "UPDATE current_regression_recommendations SET payload = ? WHERE project_id = ?",
            (json.dumps(stale_payload, ensure_ascii=False), project),
        )
    refreshed = _current(client, group)
    assert "旧版摘要" not in refreshed["summary"]
    assert "本轮已验证" in refreshed["summary"]
    assert refreshed == first.json()
    _, _, other_group = t15._create_group(client, project_id=project, version="EVT-2")
    assert _current(client, other_group) == first.json()
    _, _, foreign_group = t15._create_group(client, version="FOREIGN")
    assert _current(client, foreign_group) is None
    info = client.post(t15.endpoint(report) + "/repeat-info", json={"report_ids": []}).json()
    assert info["same_input"] and info["has_previous"] and not info["running_same_operation"]
    rejected = _generate(client, report)
    assert rejected.status_code == 409
    assert _current(client, group) == first.json()
    second = _generate(client, report, force=True)
    assert second.status_code == 200, second.text
    assert second.json()["invocation_id"] != first.json()["invocation_id"]
    assert _current(client, group) == second.json()
    assert _current(client, other_group) == second.json()
    with open_database() as connection:
        rows = connection.execute("SELECT * FROM current_regression_recommendations").fetchall()
        assert len(rows) == 1 and rows[0]["project_id"] == project
        assert rows[0]["invocation_id"] == second.json()["invocation_id"]
        assert connection.execute("PRAGMA user_version").fetchone()[0] >= 43
    assert client.get(f"/api/fact-reports/{report['id']}").json()["snapshot"] == report["snapshot"]


def test_failed_save_keeps_current_and_invalid_ai_falls_back_to_inherited_result(prepared, monkeypatch):
    client, _, _, group, _ = prepared
    client, report = t15.ready(prepared, monkeypatch)
    first = _generate(client, report).json()
    original_save = regression._save_current

    def fail_after_write(connection, result):
        original_save(connection, result)
        raise sqlite3.OperationalError("fixture write failure")

    monkeypatch.setattr(regression, "_save_current", fail_after_write)
    failed = _generate(client, report, force=True)
    assert failed.status_code == 500, failed.text
    assert _current(client, group) == first
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None
    monkeypatch.setattr(regression, "_save_current", original_save)
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    refs = ["record:0:0", "record:1:0"]
    t15.set_report_recommendations(
        monkeypatch,
        report,
        [{"content": "若后续修复跨模块采集链路，应核验相关模块的回归覆盖是否完整。", "evidence_refs": refs}],
    )

    class InvalidAdapter:
        request_logs = []

        def generate_json(self, **kwargs):
            payload = json.loads(kwargs["evidence_json"])
            assert kwargs["stage"] == "intelligent_regression_review"
            assert len(payload["related_modules"]) == 2
            return {
                "assessment": "aligned",
                "assessment_note": "模型返回了无法在主报告快照中定位的新增目标证据。",
                "existing_case_recommendations": [],
                "new_case_targets": [
                    {
                        "module": "跨模块",
                        "title": "跨模块采集恢复后的数据一致性",
                        "test_item": "采集恢复与数据一致性",
                        "priority": "high",
                        "reason": "需要核验两个模块之间的协同恢复。",
                        "coverage_gap": "需要确认跨模块恢复后的数据一致性。",
                        "evidence_refs": [{"report_id": report["id"], "evidence_ref": "not-a-real-reference"}],
                    }
                ],
                "review_notes": [],
            }

    monkeypatch.setattr(regression, "get_provider_adapter", lambda _provider: InvalidAdapter())
    invalid = _generate(client, report, force=True)
    assert invalid.status_code == 422, invalid.text
    assert "上一份有效建议保持不变" in invalid.json()["detail"]
    assert _current(client, group) == first
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None


def test_cancel_before_commit_keeps_old_and_blocks_concurrent_call(prepared, monkeypatch):
    client, _, _, group, _ = prepared
    client, report = t15.ready(prepared, monkeypatch)
    first = _generate(client, report).json()
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    refs = ["record:0:0", "record:1:0"]
    t15.set_report_recommendations(
        monkeypatch,
        report,
        [{"content": "若后续修复跨模块采集链路，应核验相关模块的回归覆盖是否完整。", "evidence_refs": refs}],
    )
    entered, release = threading.Event(), threading.Event()

    class SlowAdapter:
        request_logs = []

        def generate_json(self, **kwargs):
            entered.set()
            assert release.wait(15)
            payload = json.loads(kwargs["evidence_json"])
            assert kwargs["stage"] == "intelligent_regression_review"
            assert len(payload["related_modules"]) == 2
            return {
                "assessment": "aligned",
                "assessment_note": "两条关联记录均已核验，当前没有必须新增的独立覆盖场景。",
                "existing_case_recommendations": [],
                "new_case_targets": [],
                "review_notes": [],
            }

    monkeypatch.setattr(regression, "get_provider_adapter", lambda _provider: SlowAdapter())
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_generate, client, report, force=True)
        try:
            assert entered.wait(10)
            info = client.post(t15.endpoint(report) + "/repeat-info", json={"report_ids": []}).json()
            assert info["running_same_operation"] and info["active_invocation_id"]
            assert _generate(client, report, force=True).status_code == 409
            assert client.post(t15.endpoint(report) + "/cancel").status_code == 200
            assert _current(client, group) == first
        finally:
            release.set()
        assert future.result(timeout=15).status_code == 409
    assert _current(client, group) == first
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None


def test_interrupted_recovery_retains_current(prepared, monkeypatch):
    client, project, _, group, _ = prepared
    client, report = t15.ready(prepared, monkeypatch)
    first = _generate(client, report).json()
    regression.begin_invocation(
        operation_type="intelligent_regression",
        project_id=project,
        resource_id=report["id"],
    )
    assert recover_interrupted_invocations() == 1
    assert _current(client, group) == first
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None


def test_legacy_current_result_is_visible_as_incomplete_not_as_success(prepared, monkeypatch):
    client, _, _, group, _ = prepared
    client, report = t15.ready(prepared, monkeypatch)
    current = _generate(client, report).json()
    payload = dict(current)
    payload["schema_version"] = 1
    payload.pop("analysis_sections", None)
    payload.pop("generation_status", None)
    payload["generation_mode"] = "local"
    payload["ai_enhancement_status"] = "not_requested"
    with open_database() as connection:
        connection.execute(
            "UPDATE current_regression_recommendations SET payload = ? WHERE project_id = ?",
            (json.dumps(payload, ensure_ascii=False), current["project_id"]),
        )
    restored = _current(client, group)
    assert restored["generation_status"] == "legacy_incomplete"
    assert restored["schema_version"] == 1


@pytest.mark.parametrize("failure", ["network", "timeout", "output_truncated", "invalid_steps", "invalid_expected"])
def test_t24_failed_regeneration_keeps_applied_assets_and_allows_successful_retry(prepared, monkeypatch, failure):
    from app.siliconflow import ModelErrorKind, SiliconFlowError
    from tests import test_t18_apply_manual_regression as t18

    client, project, _, group, report, first = t18._seed_manual_recommendations(prepared, monkeypatch)
    _, target_version, _ = t15._create_group(client, project_id=project, version="EVT2")
    applied = client.post(
        t18._apply_url(report),
        json={
            "target_product_version_id": target_version,
            "items": [{"kind": "new", "id": 1}],
        },
    )
    assert applied.status_code == 200, applied.text
    before_assets = t18._source_cases(client, target_version)
    assert len(before_assets) == 1
    before = _current(client, group)
    monkeypatch.setenv("AI_DIAGNOSIS_MODE", "deepseek")
    refs = ["record:0:0", "record:1:0"]
    t15.set_report_recommendations(
        monkeypatch,
        report,
        [
            {
                "content": "若后续修复跨模块采集链路，应核验相关模块的回归覆盖是否完整。",
                "evidence_refs": refs,
            }
        ],
    )
    calls = []

    class Adapter:
        request_logs = []

        def generate_json(self, **kwargs):
            stage = kwargs["stage"]
            calls.append(stage)
            payload = json.loads(kwargs["evidence_json"])
            if stage == "intelligent_regression_review":
                if failure == "network":
                    raise SiliconFlowError(ModelErrorKind.NETWORK, "mock network failure", False)
                return {
                    "assessment": "aligned",
                    "assessment_note": "两条记录需要验证独立覆盖场景。",
                    "existing_case_recommendations": [],
                    "new_case_targets": [
                        {
                            "module": "跨模块",
                            "title": "跨模块采集恢复后的数据一致性",
                            "test_item": "采集恢复与数据一致性",
                            "priority": "high",
                            "reason": "两个模块的协同恢复",
                            "coverage_gap": "恢复后数据一致性",
                            "evidence_refs": [{"report_id": report["id"], "evidence_ref": ref} for ref in refs],
                        }
                    ],
                    "review_notes": [],
                }
            assert stage == "intelligent_regression_detail"
            if failure in ("timeout", "output_truncated"):
                kind = ModelErrorKind.TIMEOUT if failure == "timeout" else ModelErrorKind.OUTPUT_TRUNCATED
                raise SiliconFlowError(kind, "mock detail failure", False)
            output = t15._detail_output(payload)
            if failure in ("invalid_steps", "invalid_expected"):
                key = "steps" if failure == "invalid_steps" else "expected_result"
                output["candidates"][0][key] = ""
            return output

    monkeypatch.setattr(regression, "get_provider_adapter", lambda _: Adapter())
    failed = _generate(client, report, force=True)
    assert failed.status_code == 422, failed.text
    assert "上一份有效建议保持不变" in failed.json()["detail"]
    assert _current(client, group) == before
    assert t18._source_cases(client, target_version) == before_assets
    assert client.get("/api/settings/ai/active-invocation").json()["active"] is None
    failure = "none"
    retry = _generate(client, report, force=True)
    assert retry.status_code == 200, retry.text
    assert retry.json()["candidate_count"] == 1
    assert retry.json()["invocation_id"] != first["invocation_id"]
    assert _current(client, group) == retry.json()
    assert t18._source_cases(client, target_version) == before_assets
