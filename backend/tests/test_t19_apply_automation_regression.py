"""V030-T19: apply automation regression recommendations as linked, audited assets."""

import json

from app import intelligent_regression
from app.database import open_database
from tests import test_t15_intelligent_regression as t15
from tests import test_t18_apply_manual_regression as t18

prepared = t15.prepared


def _seed_automation_recommendations(prepared, monkeypatch):
    client, project_id, source_version_id, group_id, report, payload = t18._seed_manual_recommendations(
        prepared, monkeypatch
    )
    return client, project_id, source_version_id, group_id, report, payload


def _apply_url(report):
    return t15.endpoint(report) + "/apply-automation"


def _source_cases(client, version_id):
    response = client.get(f"/api/product-versions/{version_id}/source-test-cases")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_t19_creates_linked_source_and_automation_assets_with_separate_audit_and_validation(prepared, monkeypatch):
    client, project_id, _, group_id, report, payload = _seed_automation_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")

    command = {
        "target_product_version_id": target_version_id,
        "items": [{"kind": "new", "id": 2}],
    }
    applied = client.post(_apply_url(report), json=command)
    assert applied.status_code == 200, applied.text
    item = applied.json()["results"][0]
    assert item["status"] == "applied"
    assert item["source_record_created"] is True
    assert item["automation_record_created"] is True
    assert item["source_test_case_id"]
    assert item["automation_test_case_id"]
    assert item["case_number"].startswith("REG-")
    assert item["automation_case_number"].startswith("AUTO-")
    assert item["manual_review_status"] == "confirmed"
    assert item["manual_reviewed_at"]
    assert item["manual_review_source"] == "intelligent_regression_apply"
    assert item["validation_status"] == "passed"
    assert item["validation_message"] == ""

    source_cases = _source_cases(client, target_version_id)
    assert len(source_cases) == 1
    source = source_cases[0]
    assert source["id"] == item["source_test_case_id"]
    assert source["case_number"] == item["case_number"]
    assert source["test_type"] == "回归测试"
    assert source["software_version"] == "EVT2"

    with open_database() as connection:
        automation = connection.execute(
            "SELECT * FROM automation_test_cases WHERE id = ?",
            (item["automation_test_case_id"],),
        ).fetchone()
        assert automation is not None
        assert automation["source_test_case_id"] == source["id"]
        assert automation["product_version_id"] == target_version_id
        assert automation["case_number"] == item["automation_case_number"]
        assert automation["manual_review_status"] == "confirmed"
        assert automation["manual_reviewed_at"] == item["manual_reviewed_at"]
        assert automation["manual_review_source"] == "intelligent_regression_apply"
        assert automation["validation_status"] == "passed"
        assert automation["validation_status"] != automation["manual_review_status"]

        mapping = connection.execute(
            """
            SELECT * FROM regression_automation_applications
            WHERE project_id = ? AND invocation_id = ?
            """,
            (project_id, payload["invocation_id"]),
        ).fetchone()
        assert mapping is not None
        assert mapping["source_test_case_id"] == source["id"]
        assert mapping["automation_test_case_id"] == item["automation_test_case_id"]
        assert mapping["main_report_id"] == report["id"]
        assert json.loads(mapping["recommendation_snapshot"])["id"] == 2

        history = connection.execute(
            """
            SELECT event_type, snapshot FROM automation_test_case_history
            WHERE automation_test_case_id = ? ORDER BY id
            """,
            (item["automation_test_case_id"],),
        ).fetchall()
        assert [row["event_type"] for row in history] == ["created", "validated"]
        assert json.loads(history[0]["snapshot"])["manual_review_status"] == "confirmed"
        assert json.loads(history[1]["snapshot"])["validation_status"] == "passed"

    repeated = client.post(_apply_url(report), json=command)
    assert repeated.status_code == 200, repeated.text
    repeated_item = repeated.json()["results"][0]
    assert repeated_item["status"] == "already_applied"
    assert repeated_item["source_test_case_id"] == source["id"]
    assert repeated_item["automation_test_case_id"] == item["automation_test_case_id"]
    assert len(_source_cases(client, target_version_id)) == 1

    current = client.get(f"/api/test-groups/{group_id}/intelligent-regression/current").json()["result"]
    recommendation = next(candidate for candidate in current["candidates"] if candidate["id"] == 2)
    assert recommendation["application"]["source_test_case_id"] == source["id"]
    assert recommendation["application"]["automation_test_case_id"] == item["automation_test_case_id"]
    assert recommendation["application"]["manual_review_status"] == "confirmed"
    assert recommendation["application"]["validation_status"] == "passed"


def test_t19_retains_asset_when_deterministic_validation_fails(prepared, monkeypatch):
    client, project_id, _, _, report, _ = _seed_automation_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    monkeypatch.setattr(intelligent_regression, "validation_message", lambda case: "测试校验失败：缺少可断言的预期信号")

    response = client.post(
        _apply_url(report),
        json={"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 2}]},
    )
    assert response.status_code == 200, response.text
    item = response.json()["results"][0]
    assert item["status"] == "applied"
    assert item["source_record_created"] is True
    assert item["automation_record_created"] is True
    assert item["manual_review_status"] == "confirmed"
    assert item["validation_status"] == "failed"
    assert "缺少可断言" in item["validation_message"]

    with open_database() as connection:
        row = connection.execute(
            "SELECT manual_review_status, validation_status, validation_message "
            "FROM automation_test_cases WHERE id = ?",
            (item["automation_test_case_id"],),
        ).fetchone()
        assert row["manual_review_status"] == "confirmed"
        assert row["validation_status"] == "failed"
        assert "缺少可断言" in row["validation_message"]


def test_t19_rejects_manual_unknown_and_foreign_suggestions_without_writes(prepared, monkeypatch):
    client, project_id, _, _, report, _ = _seed_automation_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    _, foreign_version_id, _ = t15._create_group(client, version="FOREIGN")

    manual = client.post(
        _apply_url(report),
        json={"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 1}]},
    )
    assert manual.status_code == 422
    assert "不是自动化用例" in manual.json()["detail"]

    unknown = client.post(
        _apply_url(report),
        json={"target_product_version_id": target_version_id, "items": [{"kind": "new", "id": 999}]},
    )
    assert unknown.status_code == 422
    assert "不存在" in unknown.json()["detail"]

    foreign = client.post(
        _apply_url(report),
        json={"target_product_version_id": foreign_version_id, "items": [{"kind": "new", "id": 2}]},
    )
    assert foreign.status_code == 422
    assert "必须属于当前" in foreign.json()["detail"]

    duplicate = client.post(
        _apply_url(report),
        json={
            "target_product_version_id": target_version_id,
            "items": [{"kind": "new", "id": 2}, {"kind": "new", "id": 2}],
        },
    )
    assert duplicate.status_code == 422

    assert _source_cases(client, target_version_id) == []
    with open_database() as connection:
        assert connection.execute("SELECT COUNT(*) FROM automation_test_cases").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM regression_automation_applications").fetchone()[0] == 0


def test_t19_existing_automation_recommendation_creates_a_new_source_not_reusing_the_old_case(prepared, monkeypatch):
    client, project_id, source_version_id, _, report, payload = _seed_automation_recommendations(prepared, monkeypatch)
    recommendation = payload["existing_case_recommendations"][0]
    recommendation["case_type"] = "automation"
    with open_database() as connection:
        connection.execute(
            "UPDATE current_regression_recommendations SET payload = ? WHERE project_id = ?",
            (json.dumps(payload, ensure_ascii=False), project_id),
        )

    original_cases = _source_cases(client, source_version_id)
    original_source = next(case for case in original_cases if case["case_number"] == recommendation["case_number"])
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    response = client.post(
        _apply_url(report),
        json={
            "target_product_version_id": target_version_id,
            "items": [{"kind": "existing", "id": recommendation["id"]}],
        },
    )
    assert response.status_code == 200, response.text
    item = response.json()["results"][0]
    assert item["status"] == "applied"
    assert item["source_test_case_id"] != original_source["id"]
    assert item["case_number"] != original_source["case_number"]

    target_cases = _source_cases(client, target_version_id)
    assert len(target_cases) == 1
    new_source = target_cases[0]
    assert new_source["id"] == item["source_test_case_id"]
    assert new_source["test_type"] == "回归测试"

    with open_database() as connection:
        automation = connection.execute(
            "SELECT source_test_case_id FROM automation_test_cases WHERE id = ?",
            (item["automation_test_case_id"],),
        ).fetchone()
        mapping = connection.execute(
            """
            SELECT recommendation_kind, recommendation_id, source_test_case_id,
                   automation_test_case_id
            FROM regression_automation_applications
            WHERE invocation_id = ?
            """,
            (payload["invocation_id"],),
        ).fetchone()
    assert automation["source_test_case_id"] == new_source["id"]
    assert mapping["recommendation_kind"] == "existing"
    assert mapping["recommendation_id"] == recommendation["id"]
    assert mapping["source_test_case_id"] == new_source["id"]
    assert mapping["automation_test_case_id"] == item["automation_test_case_id"]


def test_t19_rolls_back_both_assets_when_mapping_write_fails_then_allows_retry(prepared, monkeypatch):
    client, project_id, _, group_id, report, payload = _seed_automation_recommendations(prepared, monkeypatch)
    _, target_version_id, _ = t15._create_group(client, project_id=project_id, version="EVT2")
    with open_database() as connection:
        connection.execute(
            """
            CREATE TRIGGER fail_regression_automation_application
            BEFORE INSERT ON regression_automation_applications
            BEGIN
                SELECT RAISE(ABORT, 'fixture automation mapping failure');
            END
            """
        )

    command = {
        "target_product_version_id": target_version_id,
        "items": [{"kind": "new", "id": 2}],
    }
    failed = client.post(_apply_url(report), json=command)
    assert failed.status_code == 200, failed.text
    item = failed.json()["results"][0]
    assert item["status"] == "failed"
    assert item["failure_stage"] == "建议来源映射写入"
    assert item["source_record_created"] is False
    assert item["automation_record_created"] is False
    assert "fixture automation mapping failure" in item["message"]
    assert _source_cases(client, target_version_id) == []
    with open_database() as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM automation_test_cases WHERE product_version_id = ?",
                (target_version_id,),
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM automation_test_case_history WHERE product_version_id = ?",
                (target_version_id,),
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM regression_automation_applications WHERE invocation_id = ?",
                (payload["invocation_id"],),
            ).fetchone()[0]
            == 0
        )

    current = client.get(f"/api/test-groups/{group_id}/intelligent-regression/current").json()["result"]
    recommendation = next(candidate for candidate in current["candidates"] if candidate["id"] == 2)
    assert recommendation["application"] is None
    assert recommendation["application_failure"]["failure_stage"] == "建议来源映射写入"
    assert recommendation["application_failure"]["automation_record_created"] is False

    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_regression_automation_application")
    retried = client.post(_apply_url(report), json=command)
    assert retried.status_code == 200, retried.text
    assert retried.json()["results"][0]["status"] == "applied"
    assert len(_source_cases(client, target_version_id)) == 1
    with open_database() as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM automation_test_cases WHERE product_version_id = ?",
                (target_version_id,),
            ).fetchone()[0]
            == 1
        )
