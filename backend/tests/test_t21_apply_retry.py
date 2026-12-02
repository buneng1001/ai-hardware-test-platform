"""V030-T21: independent failures, durable retry targets and concurrent idempotency."""

from concurrent.futures import ThreadPoolExecutor

from app import automation_test_cases, intelligent_regression
from app.database import open_database
from tests import test_t15_intelligent_regression as t15
from tests import test_t19_apply_automation_regression as t19

prepared = t19.prepared


def _apply_url(report):
    return t15.endpoint(report) + "/apply-test-group"


def _counts(version_id, group_id):
    with open_database() as connection:
        return tuple(
            connection.execute(query, (parameter,)).fetchone()[0]
            for query, parameter in (
                ("SELECT COUNT(*) FROM source_test_cases WHERE product_version_id = ?", version_id),
                ("SELECT COUNT(*) FROM automation_test_cases WHERE product_version_id = ?", version_id),
                ("SELECT COUNT(*) FROM test_group_source_cases WHERE test_group_id = ?", group_id),
                ("SELECT COUNT(*) FROM test_group_automation_cases WHERE test_group_id = ?", group_id),
                ("SELECT COUNT(*) FROM regression_manual_applications WHERE target_product_version_id = ?", version_id),
                (
                    "SELECT COUNT(*) FROM regression_automation_applications WHERE target_product_version_id = ?",
                    version_id,
                ),
            )
        )


def _current_candidate(client, source_group_id, candidate_id):
    response = client.get(f"/api/test-groups/{source_group_id}/intelligent-regression/current")
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["result"]["candidates"] if item["id"] == candidate_id)


def test_t21_automation_membership_failure_keeps_assets_and_retries_only_relation(prepared, monkeypatch):
    client, project_id, _, source_group, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, version_id, group_id = t15._create_group(client, project_id=project_id, version="EVT2")
    with open_database() as connection:
        connection.execute("""
            CREATE TRIGGER fail_t21_automation_membership BEFORE INSERT ON test_group_automation_cases
            BEGIN SELECT RAISE(ABORT, 'fixture automation membership failure'); END
        """)
    command = {
        "test_group_id": group_id,
        "manual_items": [{"kind": "new", "id": 1}],
        "automation_items": [{"kind": "new", "id": 2}],
        "automation_action": "add",
    }
    response = client.post(_apply_url(report), json=command)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["manual_results"][0]["test_group_status"] == "added"
    failure = result["automation_results"][0]
    assert failure["status"] == "failed"
    assert failure["test_group_status"] == "failed"
    assert failure["failure_stage"] == "测试组关系写入"
    assert "fixture automation membership failure" in failure["message"]
    assert failure["source_record_created"] and failure["automation_record_created"]
    assert failure["source_test_case_id"] and failure["automation_test_case_id"]
    assert failure["target_test_group_id"] == group_id
    assert _counts(version_id, group_id) == (2, 1, 1, 0, 1, 1)
    current = _current_candidate(client, source_group, 2)
    assert current["application"]["test_group_status"] == "failed"
    assert current["application_failure"]["automation_test_case_id"] == failure["automation_test_case_id"]

    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_t21_automation_membership")
    retry_command = {
        "test_group_id": group_id,
        "automation_items": [{"kind": "new", "id": 2}],
        "automation_action": "add",
    }
    # Repeated concurrent submissions must reuse the same committed source and automation IDs.
    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(lambda _: client.post(_apply_url(report), json=retry_command), range(4)))
    for retry in responses:
        assert retry.status_code == 200, retry.text
        item = retry.json()["automation_results"][0]
        assert item["status"] == "already_applied"
        assert item["test_group_status"] == "added"
        assert item["source_test_case_id"] == failure["source_test_case_id"]
        assert item["automation_test_case_id"] == failure["automation_test_case_id"]
    assert _counts(version_id, group_id) == (2, 1, 1, 1, 1, 1)
    current = _current_candidate(client, source_group, 2)
    assert current["application"]["test_group_status"] == "added"
    assert current["application_failure"] is None


def test_t21_manual_membership_failure_does_not_stop_automation_and_preserves_original_target(prepared, monkeypatch):
    client, project_id, _, source_group, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, version_id, group_id = t15._create_group(client, project_id=project_id, version="EVT2")
    with open_database() as connection:
        connection.execute("""
            CREATE TRIGGER fail_t21_manual_membership BEFORE INSERT ON test_group_source_cases
            BEGIN SELECT RAISE(ABORT, 'fixture manual membership failure'); END
        """)
    command = {
        "test_group_id": group_id,
        "manual_items": [{"kind": "new", "id": 1}],
        "automation_items": [{"kind": "new", "id": 2}],
        "automation_action": "add",
    }
    response = client.post(_apply_url(report), json=command)
    assert response.status_code == 200, response.text
    item = response.json()["manual_results"][0]
    assert item["status"] == "failed"
    assert item["source_record_created"]
    assert item["source_test_case_id"]
    assert item["target_test_group_id"] == group_id
    assert response.json()["automation_results"][0]["test_group_status"] == "added"
    assert _counts(version_id, group_id) == (2, 1, 0, 1, 1, 1)
    current = _current_candidate(client, source_group, 1)
    assert current["application_failure"]["target_test_group_id"] == group_id
    assert current["application_failure"]["source_test_case_id"] == item["source_test_case_id"]
    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_t21_manual_membership")
    _, _, other_group = t15._create_group(client, project_id=project_id, version="EVT3")
    wrong = client.post(
        _apply_url(report),
        json={"test_group_id": other_group, "manual_items": [{"kind": "new", "id": 1}]},
    )
    assert wrong.status_code == 409, wrong.text
    for _ in range(2):
        retried = client.post(
            _apply_url(report),
            json={"test_group_id": group_id, "manual_items": [{"kind": "new", "id": 1}]},
        )
        assert retried.status_code == 200, retried.text
        row = retried.json()["manual_results"][0]
        assert row["status"] == "already_applied"
        assert row["source_test_case_id"] == item["source_test_case_id"]
        assert row["test_group_status"] in ("added", "already_in_group")
    assert _counts(version_id, group_id) == (2, 1, 1, 1, 1, 1)
    assert _current_candidate(client, source_group, 1)["application_failure"] is None


def test_t21_asset_mapping_failure_rolls_back_one_row_then_retries(prepared, monkeypatch):
    client, project_id, _, source_group, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, version_id, group_id = t15._create_group(client, project_id=project_id, version="EVT2")
    with open_database() as connection:
        connection.execute("""
            CREATE TRIGGER fail_t21_asset_mapping BEFORE INSERT ON regression_automation_applications
            BEGIN SELECT RAISE(ABORT, 'fixture asset mapping failure'); END
        """)
    response = client.post(
        _apply_url(report),
        json={
            "test_group_id": group_id,
            "manual_items": [{"kind": "new", "id": 1}],
            "automation_items": [{"kind": "new", "id": 2}],
            "automation_action": "add",
        },
    )
    assert response.status_code == 200, response.text
    row = response.json()["automation_results"][0]
    assert row["status"] == "failed"
    assert row["failure_stage"] == "建议来源映射写入"
    assert not row["source_record_created"] and not row["automation_record_created"]
    assert row["target_test_group_id"] == group_id
    assert _counts(version_id, group_id) == (1, 0, 1, 0, 1, 0)
    assert _current_candidate(client, source_group, 2)["application_failure"]["target_test_group_id"] == group_id
    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_t21_asset_mapping")
    retry = client.post(
        _apply_url(report),
        json={
            "test_group_id": group_id,
            "automation_items": [{"kind": "new", "id": 2}],
            "automation_action": "add",
        },
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["automation_results"][0]["status"] == "applied"
    assert _counts(version_id, group_id) == (2, 1, 1, 1, 1, 1)


def test_t21_pending_validation_is_distinct_from_relationship_failure(prepared, monkeypatch):
    client, project_id, _, source_group, report, _ = t19._seed_automation_recommendations(prepared, monkeypatch)
    _, version_id, group_id = t15._create_group(client, project_id=project_id, version="EVT2")
    monkeypatch.setattr(intelligent_regression, "validation_message", lambda case: "缺少可判定的信号")
    response = client.post(
        _apply_url(report),
        json={
            "test_group_id": group_id,
            "automation_items": [{"kind": "new", "id": 2}],
            "automation_action": "add",
        },
    )
    assert response.status_code == 200, response.text
    row = response.json()["automation_results"][0]
    assert row["test_group_status"] == "pending_validation"
    current = _current_candidate(client, source_group, 2)
    assert current["application"]["test_group_status"] == "pending_validation"
    assert current["application_failure"] is None
    monkeypatch.setattr(automation_test_cases, "validation_message", lambda case: "")
    with open_database() as connection:
        connection.execute("""
            CREATE TRIGGER fail_t21_after_validation BEFORE INSERT ON test_group_automation_cases
            BEGIN SELECT RAISE(ABORT, 'fixture deferred membership failure'); END
        """)
    validated = client.post(f"/api/product-versions/{version_id}/automation-test-cases/validate")
    assert validated.status_code == 200, validated.text
    assert validated.json()["valid"] is True
    current = _current_candidate(client, source_group, 2)
    assert current["application"]["validation_status"] == "passed"
    assert current["application"]["test_group_status"] == "failed"
    assert "fixture deferred membership failure" in current["application_failure"]["message"]
    assert _counts(version_id, group_id) == (1, 1, 0, 0, 0, 1)
    with open_database() as connection:
        connection.execute("DROP TRIGGER fail_t21_after_validation")
    validated = client.post(f"/api/product-versions/{version_id}/automation-test-cases/validate")
    assert validated.status_code == 200, validated.text
    assert _counts(version_id, group_id) == (1, 1, 0, 1, 0, 1)
    current = _current_candidate(client, source_group, 2)
    assert current["application"]["test_group_status"] == "added"
    assert current["application_failure"] is None
