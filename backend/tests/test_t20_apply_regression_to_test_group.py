"""V030-T20: mixed regression application to an explicitly selected test group."""

from app import automation_test_cases, intelligent_regression
from app.database import open_database
from tests import test_t15_intelligent_regression as t15
from tests import test_t19_apply_automation_regression as t19

prepared = t19.prepared


def _apply_url(report):
    return t15.endpoint(report) + "/apply-test-group"


def _group_detail(client, group_id):
    response = client.get(f"/api/test-groups/{group_id}")
    assert response.status_code == 200, response.text
    return response.json()


def test_t20_applies_mixed_manual_and_authorized_automation_to_selected_group_idempotently(prepared, monkeypatch):
    client, project_id, _, _, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, target_version_id, target_group_id = t15._create_group(client, project_id=project_id, version="EVT2")

    command = {
        "test_group_id": target_group_id,
        "manual_items": [{"kind": "new", "id": 1}],
        "automation_items": [{"kind": "new", "id": 2}],
        "automation_action": "add",
    }
    response = client.post(_apply_url(report), json=command)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["target_product_version_id"] == target_version_id
    assert payload["test_group_id"] == target_group_id
    assert payload["manual_results"][0]["test_group_status"] == "added"
    assert payload["automation_results"][0]["test_group_status"] == "added"
    assert payload["automation_results"][0]["validation_status"] == "passed"

    detail = _group_detail(client, target_group_id)
    assert len(detail["source_test_cases"]) == 1
    assert len(detail["automation_test_cases"]) == 1

    repeated = client.post(_apply_url(report), json=command)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["manual_results"][0]["status"] == "already_applied"
    assert repeated.json()["automation_results"][0]["status"] == "already_applied"
    detail = _group_detail(client, target_group_id)
    assert len(detail["source_test_cases"]) == 1
    assert len(detail["automation_test_cases"]) == 1


def test_t20_deferring_automation_still_applies_manual_without_creating_automation_assets(prepared, monkeypatch):
    client, project_id, _, _, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, _, target_group_id = t15._create_group(client, project_id=project_id, version="EVT2")

    response = client.post(
        _apply_url(report),
        json={
            "test_group_id": target_group_id,
            "manual_items": [{"kind": "new", "id": 1}],
            "automation_items": [{"kind": "new", "id": 2}],
            "automation_action": "defer",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["manual_results"][0]["test_group_status"] == "added"
    assert payload["automation_results"] == []
    assert payload["deferred_automation"] == [{"kind": "new", "id": 2}]
    detail = _group_detail(client, target_group_id)
    assert len(detail["source_test_cases"]) == 1
    assert detail["automation_test_cases"] == []
    with open_database() as connection:
        assert connection.execute("SELECT COUNT(*) FROM automation_test_cases").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM regression_automation_applications").fetchone()[0] == 0


def test_t20_failed_validation_keeps_authorization_and_automatically_joins_after_later_pass(prepared, monkeypatch):
    client, project_id, _, _, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, target_version_id, target_group_id = t15._create_group(client, project_id=project_id, version="EVT2")
    monkeypatch.setattr(intelligent_regression, "validation_message", lambda case: "缺少可判定的预期信号")

    response = client.post(
        _apply_url(report),
        json={
            "test_group_id": target_group_id,
            "automation_items": [{"kind": "new", "id": 2}],
            "automation_action": "add",
        },
    )
    assert response.status_code == 200, response.text
    item = response.json()["automation_results"][0]
    assert item["status"] == "applied"
    assert item["test_group_status"] == "pending_validation"
    assert item["validation_status"] == "failed"
    assert "缺少可判定" in item["validation_message"]
    assert _group_detail(client, target_group_id)["automation_test_cases"] == []

    with open_database() as connection:
        authorization = connection.execute(
            """SELECT application.target_test_group_id, application.test_group_added_at,
                      automation.manual_review_status, automation.validation_status
               FROM regression_automation_applications application
               JOIN automation_test_cases automation ON automation.id = application.automation_test_case_id
               WHERE application.automation_test_case_id = ?""",
            (item["automation_test_case_id"],),
        ).fetchone()
        assert authorization["target_test_group_id"] == target_group_id
        assert authorization["test_group_added_at"] is None
        assert authorization["manual_review_status"] == "confirmed"
        assert authorization["validation_status"] == "failed"

    monkeypatch.setattr(automation_test_cases, "validation_message", lambda case: "")
    validated = client.post(f"/api/product-versions/{target_version_id}/automation-test-cases/validate")
    assert validated.status_code == 200, validated.text
    assert validated.json()["valid"] is True
    detail = _group_detail(client, target_group_id)
    assert [case["id"] for case in detail["automation_test_cases"]] == [item["automation_test_case_id"]]

    with open_database() as connection:
        authorization = connection.execute(
            "SELECT target_test_group_id, test_group_added_at FROM regression_automation_applications "
            "WHERE automation_test_case_id = ?",
            (item["automation_test_case_id"],),
        ).fetchone()
        assert authorization["target_test_group_id"] == target_group_id
        assert authorization["test_group_added_at"]


def test_t20_rejects_missing_or_foreign_test_group_before_any_write(prepared, monkeypatch):
    client, project_id, _, _, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, _, foreign_group_id = t15._create_group(client, version="FOREIGN")

    missing = client.post(
        _apply_url(report),
        json={"test_group_id": 999999, "manual_items": [{"kind": "new", "id": 1}]},
    )
    assert missing.status_code == 404

    foreign = client.post(
        _apply_url(report),
        json={"test_group_id": foreign_group_id, "manual_items": [{"kind": "new", "id": 1}]},
    )
    assert foreign.status_code == 422
    assert "当前智能回归建议所在项目" in foreign.json()["detail"]

    with open_database() as connection:
        assert connection.execute("SELECT COUNT(*) FROM regression_manual_applications").fetchone()[0] == 0
        source_count = connection.execute(
            "SELECT COUNT(*) FROM source_test_cases WHERE case_number LIKE 'REG-%'"
        ).fetchone()[0]
        assert source_count == 0
