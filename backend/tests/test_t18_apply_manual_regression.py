"""V030-T18: apply only selected manual regression recommendations to a chosen version."""

import json

from app.database import open_database
from tests import test_t15_intelligent_regression as t15

prepared = t15.prepared


def _seed_manual_recommendations(prepared, monkeypatch):
    client, project_id, source_version_id, group_id, report = prepared
    client, report = t15.ready(prepared, monkeypatch)
    generated = client.post(t15.endpoint(report), json={"report_ids": []})
    assert generated.status_code == 200, generated.text
    payload = generated.json()

    inputs, _ = t15._load_inputs(report)
    module = next(item for item in inputs["main"]["facts"]["modules"] if item["records"])
    record = module["records"][0]
    evidence_ref = record["ref"]
    product_version = report["snapshot"]["basic_information"]["product_version"]
    source = [{"report_id": report["id"], "evidence_ref": evidence_ref}]
    source_findings = [
        {
            "report_id": report["id"],
            "evidence_ref": evidence_ref,
            "product_version": product_version,
            "finding": "来源报告记录了需要复测的异常",
        }
    ]
    title = "录像文件完整性"
    details = {
        "title": title,
        "module": module["name"],
        "priority": "high",
        "test_item": title,
        "reason": "复核来源报告中的失败场景，确认修复后目标版本恢复正常。",
        "preconditions": "设备已启动，存储空间充足",
        "input": "连续录像数据",
        "steps": "1. 启动录像\n2. 中断后恢复\n3. 检查文件",
        "expected_result": "录像文件可读取且内容完整",
        "test_type": "回归测试",
        "sources": source,
        "source_findings": source_findings,
        "risk_level": "high",
    }
    payload["existing_case_recommendations"] = [
        {
            "id": 7,
            "case_number": record.get("case_number") or "ORIGIN-007",
            "record_ref": evidence_ref,
            "title": title,
            "module": module["name"],
            "source": "原始人工用例",
            "status": "failed",
            "priority": "high",
            "case_type": "manual",
            "test_type": "功能测试",
            "test_item": title,
            "preconditions": details["preconditions"],
            "input": details["input"],
            "steps": details["steps"],
            "expected_result": details["expected_result"],
            "risk_level": "high",
            "reason": details["reason"],
            "sources": source,
            "source_findings": source_findings,
            "source_recommendation_ids": ["R01"],
        }
    ]
    payload["candidates"] = [
        {"id": 1, "case_type": "manual", "completion_status": "ready", **details},
        {
            "id": 2,
            "case_type": "automation",
            "completion_status": "ready",
            **{**details, "title": "自动化录像文件完整性", "test_item": "自动化录像文件完整性"},
        },
        {
            "id": 3,
            "case_type": "manual",
            "completion_status": "ready",
            **{**details, "title": "未选择的人工回归建议", "test_item": "未选择的人工回归建议"},
        },
    ]
    payload["candidate_count"] = len(payload["candidates"])
    with open_database() as connection:
        connection.execute(
            "UPDATE current_regression_recommendations SET payload = ? WHERE project_id = ?",
            (json.dumps(payload, ensure_ascii=False), project_id),
        )
    return client, project_id, source_version_id, group_id, report, payload


def _apply_url(report):
    return t15.endpoint(report) + "/apply-manual"


def _source_cases(client, version_id):
    response = client.get(f"/api/product-versions/{version_id}/source-test-cases")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_t18_applies_only_selected_manual_suggestions_to_explicit_target_version_and_is_idempotent(
    prepared, monkeypatch
):
    client, project_id, source_version_id, group_id, report, payload = _seed_manual_recommendations(
        prepared, monkeypatch
    )
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    old_import = client.post(
        f"/api/product-versions/{target_version_id}/source-test-case-imports",
        json={
            "source_filename": "existing.csv",
            "field_mapping": {
                "case_number": "编号",
                "title": "标题",
                "priority": "优先级",
                "preconditions": "前置条件",
                "input": "输入",
                "steps": "步骤",
                "expected_result": "预期结果",
                "test_type": "测试类型",
                "module": "模块",
                "test_item": "测试项",
            },
            "rows": [
                {
                    "编号": "OLD-001",
                    "标题": "录像文件完整性",
                    "优先级": "高",
                    "前置条件": "设备已启动，存储空间充足",
                    "输入": "连续录像数据",
                    "步骤": "1. 启动录像\n2. 中断后恢复\n3. 检查文件",
                    "预期结果": "录像文件可读取且内容完整",
                    "测试类型": "功能测试",
                    "模块": payload["candidates"][0]["module"],
                    "测试项": "录像文件完整性",
                }
            ],
        },
    )
    assert old_import.status_code == 201, old_import.text
    old_case = _source_cases(client, target_version_id)[0]
    old_snapshot = dict(old_case)
    assert old_case["software_version"] == "EVT2"
    filtered_by_inherited_version = client.get(
        f"/api/product-versions/{target_version_id}/source-test-cases",
        params={"software_version": "EVT2"},
    )
    assert filtered_by_inherited_version.status_code == 200
    assert any(item["id"] == old_case["id"] for item in filtered_by_inherited_version.json()["items"])

    command = {
        "target_product_version_id": target_version_id,
        "items": [{"kind": "existing", "id": 7}, {"kind": "new", "id": 1}],
    }
    applied = client.post(_apply_url(report), json=command)
    assert applied.status_code == 200, applied.text
    assert [item["status"] for item in applied.json()["results"]] == ["applied", "applied"]
    assert all(item["target_product_version_id"] == target_version_id for item in applied.json()["results"])

    cases = _source_cases(client, target_version_id)
    assert len(cases) == 3
    assert next(item for item in cases if item["id"] == old_case["id"]) == old_snapshot
    created = [item for item in cases if item["id"] != old_case["id"]]
    assert len(created) == 2
    assert all(item["import_record_id"] is None for item in created)
    assert all(item["case_type"] == "manual" for item in created)
    assert all(item["test_type"] == "回归测试" for item in created)
    with open_database() as connection:
        persisted_versions = connection.execute(
            "SELECT id, product_version_id, software_version FROM source_test_cases WHERE id IN (?, ?)",
            tuple(item["id"] for item in created),
        ).fetchall()
    assert len(persisted_versions) == len(created)
    assert all(row["product_version_id"] == target_version_id for row in persisted_versions)
    # With no independent software version supplied, the selected product version is inherited.
    assert all(row["software_version"] == "EVT2" for row in persisted_versions)
    assert all(item["priority"] == "高" for item in created)
    assert all(item["case_number"].startswith("REG-") for item in created)
    assert all(item["title"] == "录像文件完整性" for item in created)
    assert {item["id"] for item in created}.isdisjoint({old_case["id"]})

    with open_database() as connection:
        applications = connection.execute(
            """
            SELECT * FROM regression_manual_applications
            WHERE project_id = ? AND invocation_id = ?
            ORDER BY recommendation_kind
            """,
            (project_id, payload["invocation_id"]),
        ).fetchall()
        assert len(applications) == 2
        assert {row["target_product_version_id"] for row in applications} == {target_version_id}
        assert {row["source_test_case_id"] for row in applications} == {item["id"] for item in created}
        assert all(json.loads(row["recommendation_snapshot"])["reason"] for row in applications)
        assert all(row["main_report_id"] == report["id"] for row in applications)

    repeated = client.post(_apply_url(report), json=command)
    assert repeated.status_code == 200, repeated.text
    assert [item["status"] for item in repeated.json()["results"]] == [
        "already_applied",
        "already_applied",
    ]
    assert len(_source_cases(client, target_version_id)) == 3

    current = client.get(f"/api/test-groups/{group_id}/intelligent-regression/current").json()["result"]
    assert (
        next(item for item in current["existing_case_recommendations"] if item["id"] == 7)["application"][
            "target_product_version_id"
        ]
        == target_version_id
    )
    assert next(item for item in current["candidates"] if item["id"] == 1)["application"]["case_number"].startswith(
        "REG-"
    )
    assert next(item for item in current["candidates"] if item["id"] == 3)["application"] is None


def test_t18_accepts_optional_explicit_software_version(prepared, monkeypatch):
    client, project_id, _, _, report, _ = _seed_manual_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    response = client.post(
        _apply_url(report),
        json={
            "target_product_version_id": target_version_id,
            "software_version": "V1.2.3",
            "items": [{"kind": "new", "id": 1}],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["results"][0]["status"] == "applied"
    created = _source_cases(client, target_version_id)
    assert len(created) == 1
    assert created[0]["software_version"] == "V1.2.3"


def test_t18_rejects_automation_foreign_target_and_unknown_suggestions_without_writes(prepared, monkeypatch):
    client, project_id, _, _, report, _ = _seed_manual_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    _, foreign_version_id, _ = t15._create_group(client, version="FOREIGN")

    automation = client.post(
        _apply_url(report),
        json={"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 2}]},
    )
    assert automation.status_code == 422
    assert "不是人工用例" in automation.json()["detail"]

    foreign = client.post(
        _apply_url(report),
        json={"target_product_version_id": foreign_version_id, "items": [{"kind": "new", "id": 1}]},
    )
    assert foreign.status_code == 422
    assert "必须属于当前" in foreign.json()["detail"]

    unknown = client.post(
        _apply_url(report),
        json={"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 999}]},
    )
    assert unknown.status_code == 422
    assert "不存在" in unknown.json()["detail"]

    assert _source_cases(client, target_version_id) == []
    with open_database() as connection:
        assert connection.execute("SELECT COUNT(*) FROM regression_manual_applications").fetchone()[0] == 0


def test_t18_rolls_back_source_case_when_application_mapping_write_fails(prepared, monkeypatch):
    client, project_id, _, group_id, report, payload = _seed_manual_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    with open_database() as connection:
        connection.execute(
            """
            CREATE TRIGGER fail_regression_manual_application
            BEFORE INSERT ON regression_manual_applications
            BEGIN
                SELECT RAISE(ABORT, 'fixture application mapping failure');
            END
            """
        )

    command = {"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 1}]}
    failed = client.post(_apply_url(report), json=command)
    assert failed.status_code == 200, failed.text
    item = failed.json()["results"][0]
    assert item["status"] == "failed"
    assert item["failure_stage"] == "建议来源映射写入"
    assert item["source_record_created"] is False
    assert item["failed_at"]
    assert "fixture application mapping failure" in item["message"]
    assert item["next_step"]
    assert _source_cases(client, target_version_id) == []
    with open_database() as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM regression_manual_applications WHERE invocation_id = ?",
                (payload["invocation_id"],),
            ).fetchone()[0]
            == 0
        )

    current = client.get(f"/api/test-groups/{group_id}/intelligent-regression/current").json()["result"]
    failed_candidate = next(candidate for candidate in current["candidates"] if candidate["id"] == 1)
    assert failed_candidate["application"] is None
    assert failed_candidate["application_failure"]["failure_stage"] == "建议来源映射写入"
    assert failed_candidate["application_failure"]["source_record_created"] is False

    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_regression_manual_application")
    retried = client.post(_apply_url(report), json=command)
    assert retried.status_code == 200, retried.text
    assert retried.json()["results"][0]["status"] == "applied"
    assert len(_source_cases(client, target_version_id)) == 1

    refreshed = client.get(f"/api/test-groups/{group_id}/intelligent-regression/current").json()["result"]
    candidate = next(candidate for candidate in refreshed["candidates"] if candidate["id"] == 1)
    assert candidate["application"]["case_number"].startswith("REG-")
    assert candidate["application_failure"] is None


def test_t18_batch_failure_does_not_rollback_other_manual_recommendations(prepared, monkeypatch):
    client, project_id, _, _, report, payload = _seed_manual_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    with open_database() as connection:
        connection.execute(
            """
            CREATE TRIGGER fail_only_new_recommendation
            BEFORE INSERT ON regression_manual_applications
            WHEN NEW.recommendation_kind = 'new' AND NEW.recommendation_id = 1
            BEGIN
                SELECT RAISE(ABORT, 'fixture selected-item failure');
            END
            """
        )

    response = client.post(
        _apply_url(report),
        json={
            "target_product_version_id": target_version_id,
            "items": [{"kind": "new", "id": 1}, {"kind": "existing", "id": 7}],
        },
    )
    assert response.status_code == 200, response.text
    assert [item["status"] for item in response.json()["results"]] == ["failed", "applied"]
    assert len(_source_cases(client, target_version_id)) == 1
    with open_database() as connection:
        applications = connection.execute(
            """
            SELECT recommendation_kind, recommendation_id
            FROM regression_manual_applications
            WHERE invocation_id = ?
            """,
            (payload["invocation_id"],),
        ).fetchall()
    assert [(row["recommendation_kind"], row["recommendation_id"]) for row in applications] == [("existing", 7)]

    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_only_new_recommendation")
    retry = client.post(
        _apply_url(report),
        json={"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 1}]},
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["results"][0]["status"] == "applied"
    assert len(_source_cases(client, target_version_id)) == 2
