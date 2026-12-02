"""T24 evidence must never turn a missing or skipped test into a pass."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("t24_evidence", ROOT / "scripts/run_t24_acceptance.py")
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_matrix_matches_frozen_spec():
    matrix = json.loads(module.MATRIX.read_text(encoding="utf-8"))
    module.validate_matrix(matrix)
    assert len(matrix) == 134


def test_evidence_status_and_partial_coverage(tmp_path):
    path = tmp_path / "report.xml"
    path.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.test_fixture" name="test_ok"/>'
        '<testcase classname="tests.test_fixture" name="test_skip"><skipped/></testcase>'
        '<testcase classname="tests.test_fixture" name="test_fail"><failure>private</failure></testcase>'
        '<testcase classname="src/Foo.test.tsx" name="ui test"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    results = module.read_results(path)
    prefix = "backend/tests/test_fixture.py::"
    matrix = [
        {"id": "ok", "tests": [prefix + "test_ok", "frontend/src/Foo.test.tsx::ui test"]},
        {"id": "skip", "tests": [prefix + "test_skip"]},
        {"id": "missing", "tests": [prefix + "missing"]},
        {"id": "partial", "tests": [prefix + "test_ok"], "gap": "manual check"},
        {"id": "fail", "tests": [prefix + "test_fail"], "gap": "manual check"},
    ]
    report = module.build_report(matrix, results)
    assert report["counts"] == {"PASS": 1, "SKIP": 3, "FAIL": 1}
    assert "private" not in json.dumps(report)


def test_t24_readiness_distinguishes_device_deferral_from_missing_mock_evidence():
    matrix = [
        {"id": "A01", "tests": ["missing"]},
        {"id": "R08-19", "tests": [], "gap": "device", "owner": "T25"},
    ]
    report = module.build_report(matrix, {})
    assert report["t24_open"] == ["A01"]
    assert report["t25_deferred"] == ["R08-19"]
    assert report["t24_ready"] is False
    report = module.build_report(matrix, {"missing": ["PASS"]})
    assert report["t24_ready"] is True
    assert report["counts"] == {"PASS": 1, "SKIP": 1}


def test_t24_browser_evidence_requires_actual_success(tmp_path):
    path = tmp_path / "browser.xml"
    ident = "scripts/t24_browser_smoke.mjs::reload_switch_and_cancel"
    matrix = [{"id": "A23", "tests": [ident]}]
    assert not module.build_report(matrix, module.read_results(path))["t24_ready"]
    path.write_text(
        '<testsuite><testcase classname="scripts/t24_browser_smoke.mjs" name="reload_switch_and_cancel">'
        "<failure/></testcase></testsuite>",
        encoding="utf-8",
    )
    assert module.build_report(matrix, module.read_results(path))["counts"] == {"FAIL": 1}
    path.write_text(
        '<testsuite><testcase classname="scripts/t24_browser_smoke.mjs" name="reload_switch_and_cancel"/></testsuite>',
        encoding="utf-8",
    )
    assert module.build_report(matrix, module.read_results(path))["t24_ready"]
