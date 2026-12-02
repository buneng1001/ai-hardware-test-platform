"""T04 diagnosis admission and late-response cancellation, real SQLite + stub adapter."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import diagnosis as diagnosis_module
from app import settings as settings_module
from app.main import app


def prepare(client, monkeypatch):
    client.post(
        "/api/settings/ai/config",
        json={"provider": "deepseek", "model": "deepseek-flash", "key_source": "environment", "network_mode": "auto"},
    )

    class Verified:
        def check_connection(self, **kwargs):
            return None

    monkeypatch.setattr(settings_module, "get_provider_adapter", lambda _: Verified())
    verification = client.post(
        "/api/settings/ai/test",
        json={"provider": "deepseek", "model": "deepseek-flash", "key_source": "environment"},
    )
    assert verification.status_code == 200, verification.text
    assert client.put("/api/settings/ai/state", json={"enabled": True}).status_code == 200
    task = client.post(
        "/api/collection-tasks",
        json={"name": "T04 诊断", "mode": "quick", "scenario": "normal"},
    ).json()
    run_id = client.post(f"/api/collection-tasks/{task['id']}/runs").json()["id"]
    for _ in range(1500):
        if client.get(f"/api/runs/{run_id}").json()["status"] == "completed":
            return run_id
        time.sleep(0.01)
    raise AssertionError("run did not finish")


def payload():
    return {"mode": "deepseek", "provider": "deepseek", "model": "deepseek-flash"}


def test_disabled_and_occupied_reject_without_model_request(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        run_id = prepare(client, monkeypatch)
        assert client.put("/api/settings/ai/state", json={"enabled": False}).status_code == 200
        denied = client.post(f"/api/runs/{run_id}/diagnoses", json=payload())
        assert denied.status_code == 409 and "已关闭" in denied.json()["detail"]
        assert client.get(f"/api/runs/{run_id}/diagnoses").json() == []
        client.put("/api/settings/ai/state", json={"enabled": True})

        started, release = threading.Event(), threading.Event()

        class Adapter:
            def generate(self, **kwargs):
                started.set()
                assert release.wait(timeout=10)
                return {
                    "diagnosis_status": "completed",
                    "phenomena": [],
                    "possible_causes": [],
                    "impact_scope": [],
                    "retest_recommendations": [],
                    "missing_evidence": [],
                    "uncertainties": [],
                    "limitations": [],
                }

        monkeypatch.setattr(diagnosis_module, "get_provider_adapter", lambda _: Adapter())
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(client.post, f"/api/runs/{run_id}/diagnoses", json=payload())
            try:
                assert started.wait(timeout=10)
                second = client.post(f"/api/runs/{run_id}/diagnoses", json=payload())
                assert second.status_code == 409
                assert "占用 AI" in second.json()["detail"]
            finally:
                release.set()
            assert future.result(timeout=10).status_code == 201
        assert len(client.get(f"/api/runs/{run_id}/diagnoses").json()) == 1


def test_cancel_keeps_lease_until_return_and_discards_late_output(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        run_id = prepare(client, monkeypatch)
        prior = client.post(f"/api/runs/{run_id}/diagnoses", json={"mode": "mock"})
        assert prior.status_code == 201
        started, release = threading.Event(), threading.Event()

        class Adapter:
            def generate(self, **kwargs):
                started.set()
                assert release.wait(timeout=10)
                return {
                    "diagnosis_status": "completed",
                    "phenomena": [],
                    "possible_causes": [],
                    "impact_scope": [],
                    "retest_recommendations": [],
                    "missing_evidence": [],
                    "uncertainties": [],
                    "limitations": [],
                }

        monkeypatch.setattr(diagnosis_module, "get_provider_adapter", lambda _: Adapter())
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(client.post, f"/api/runs/{run_id}/diagnoses", json=payload())
            try:
                assert started.wait(timeout=10)
                active = client.get("/api/settings/ai/active-invocation").json()["active"]
                assert active["resource_id"] == run_id and active["operation_type"] == "diagnosis"
                stop = client.post(f"/api/settings/ai/invocations/{active['invocation_id']}/cancel")
                assert stop.status_code == 200 and stop.json()["stopping"]
                assert client.get("/api/settings/ai/active-invocation").json()["active"]["stopping"]
                busy = client.post(f"/api/runs/{run_id}/diagnoses", json=payload())
                assert busy.status_code == 409
            finally:
                release.set()
            finished = future.result(timeout=10)
        assert finished.status_code == 201, finished.text
        assert finished.json()["status"] == "cancelled"
        assert finished.json()["output"] is None
        history = client.get(f"/api/runs/{run_id}/diagnoses").json()
        assert len(history) == 2
        assert history[0]["id"] == prior.json()["id"]
        assert history[0]["output"] == prior.json()["output"]
        assert history[1]["output"] is None
        report = client.get(f"/api/runs/{run_id}/report").json()
        assert report["diagnosis"]["id"] == prior.json()["id"]
        assert report["diagnosis"]["output"] == prior.json()["output"]
        assert client.get("/api/settings/ai/active-invocation").json()["active"] is None
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "completed"


def test_unbound_collection_run_does_not_borrow_another_versions_context(tmp_path, monkeypatch):
    """Collection runs currently have no explicit product-version foreign key."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        project = client.post(
            "/api/projects",
            json={"name": "T04 独立项目", "product_name": "Device", "description": ""},
        ).json()
        version = client.post(
            f"/api/projects/{project['id']}/product-versions",
            json={"version": "EVT1"},
        ).json()
        saved = client.patch(
            f"/api/product-versions/{version['id']}",
            json={"ai_context": "DO_NOT_BORROW_OTHER_VERSION_CONTEXT"},
        )
        assert saved.status_code == 200, saved.text
        run_id = prepare(client, monkeypatch)
        captured: list[str] = []

        class Adapter:
            def generate(self, **kwargs):
                captured.append(kwargs["evidence_json"])
                return {
                    "diagnosis_status": "completed",
                    "phenomena": [],
                    "possible_causes": [],
                    "impact_scope": [],
                    "retest_recommendations": [],
                    "missing_evidence": [],
                    "uncertainties": [],
                    "limitations": [],
                }

        monkeypatch.setattr(diagnosis_module, "get_provider_adapter", lambda _: Adapter())
        result = client.post(f"/api/runs/{run_id}/diagnoses", json=payload())
        assert result.status_code == 201, result.text
        assert result.json()["status"] == "completed"
        assert len(captured) == 1
        assert "DO_NOT_BORROW_OTHER_VERSION_CONTEXT" not in captured[0]
        assert "ai_context" not in result.json()["config_snapshot"]


def test_t07_diagnosis_repeat_confirmation_and_atomic_overwrite(tmp_path, monkeypatch):
    from app.database import open_database

    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-t07-key")
    with TestClient(app) as client:
        run_id = prepare(client, monkeypatch)
        calls = 0

        class Adapter:
            request_logs = []

            def generate(self, **_kwargs):
                nonlocal calls
                calls += 1
                if calls == 3:
                    raise RuntimeError("model failure")
                return {
                    "diagnosis_status": "completed",
                    "phenomena": [],
                    "possible_causes": [],
                    "impact_scope": [],
                    "retest_recommendations": [],
                    "missing_evidence": [],
                    "uncertainties": [],
                    "limitations": [],
                }

        monkeypatch.setattr(diagnosis_module, "get_provider_adapter", lambda _: Adapter())
        path = f"/api/runs/{run_id}/diagnoses"
        first = client.post(path, json=payload())
        assert first.status_code == 201, first.text
        repeated = client.post(path, json=payload())
        assert repeated.status_code == 409 and "完全一致" in repeated.json()["detail"]
        assert calls == 1
        independent = client.post(path, json={**payload(), "repeat_confirmed": True})
        assert independent.status_code == 201, independent.text
        assert len(client.get(path).json()) == 2
        with pytest.raises(RuntimeError, match="model failure"):
            client.post(path, json={**payload(), "repeat_confirmed": True, "overwrite_previous": True})
        assert len(client.get(path).json()) == 2
        replaced = client.post(path, json={**payload(), "repeat_confirmed": True, "overwrite_previous": True})
        assert replaced.status_code == 201, replaced.text
        assert [row["id"] for row in client.get(path).json()] == [replaced.json()["id"]]
        with open_database() as connection:
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM diagnosis_runs WHERE run_id = ? AND is_visible = 0", (run_id,)
                ).fetchone()[0]
                == 2
            )


def test_t24_interrupted_single_request_and_failed_retry_start_fresh(tmp_path, monkeypatch):
    from app.ai_invocation import begin_invocation, recover_interrupted_invocations
    from app.database import open_database
    from app.siliconflow import ModelErrorKind, SiliconFlowError

    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    with TestClient(app) as client:
        run_id = prepare(client, monkeypatch)
        old = begin_invocation(operation_type="diagnosis", resource_id=run_id, execution_mode="single_request")
        assert recover_interrupted_invocations() == 1
        assert client.get("/api/settings/ai/active-invocation").json()["active"] is None
        path = f"/api/runs/{run_id}/diagnoses"
        calls = []

        class Adapter:
            request_logs = []

            def generate(self, **_kwargs):
                active = client.get("/api/settings/ai/active-invocation").json()["active"]
                assert active["execution_mode"] == "single_request"
                calls.append(active["invocation_id"])
                if len(calls) == 1:
                    raise SiliconFlowError(ModelErrorKind.TIMEOUT, "mock timeout", False)
                return {
                    "diagnosis_status": "completed",
                    "phenomena": [],
                    "possible_causes": [],
                    "impact_scope": [],
                    "retest_recommendations": [],
                    "missing_evidence": [],
                    "uncertainties": [],
                    "limitations": [],
                }

        monkeypatch.setattr(diagnosis_module, "get_provider_adapter", lambda _: Adapter())
        failed = client.post(path, json=payload())
        assert failed.status_code == 201 and failed.json()["status"] == "failed", failed.text
        success = client.post(path, json=payload())
        assert success.status_code == 201 and success.json()["status"] == "completed", success.text
        assert len(set([old.invocation_id, *calls])) == 3
        with open_database() as connection:
            assert connection.execute("SELECT COUNT(*) FROM ai_batch_runs").fetchone()[0] == 0
