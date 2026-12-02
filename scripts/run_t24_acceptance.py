"""Build a conservative T24 evidence matrix from actual JUnit results.

Only explicitly mapped tests count; missing, skipped or partial evidence never passes.
The generated report excludes test output, credentials, paths and fixture data.
"""
import argparse
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "scripts/t24_acceptance_matrix.json"


def read_results(path):
    results = defaultdict(list)
    if not path.is_file():
        return results
    for case in ET.parse(path).iter("testcase"):
        name = case.get("name", "")
        classname = case.get("classname", "")
        if classname == "scripts/t24_browser_smoke.mjs":
            key = f"{classname}::{name}"
        elif classname.startswith("src/"):
            key = f"frontend/{classname}::{name}"
        else:
            module = classname.replace(".", "/")
            if not module.startswith("backend/"):
                module = "backend/" + module
            key = f"{module}.py::{name.split('[', 1)[0]}"
        status = (
            "FAIL" if case.find("failure") is not None or case.find("error") is not None
            else "SKIP" if case.find("skipped") is not None
            else "PASS"
        )
        results[key].append(status)
    return results


def resolve_status(statuses):
    if "FAIL" in statuses:
        return "FAIL"
    if not statuses or "SKIP" in statuses:
        return "SKIP"
    return "PASS"


def build_report(matrix, results):
    rows = []
    for item in matrix:
        evidence = [
            {"test": test, "status": resolve_status(results.get(test, []))}
            for test in item["tests"]
        ]
        status = resolve_status([entry["status"] for entry in evidence])
        if item.get("gap") and status != "FAIL":
            status = "SKIP"
        rows.append({**item, "status": status, "evidence": evidence})
    unresolved = [row for row in rows if row["status"] != "PASS"]
    t24_open = [row["id"] for row in unresolved if row.get("owner") != "T25" or row["status"] == "FAIL"]
    t25_deferred = [row["id"] for row in unresolved if row.get("owner") == "T25" and row["status"] == "SKIP"]
    return {
        "counts": dict(Counter(row["status"] for row in rows)),
        "t24_open": t24_open,
        "t25_deferred": t25_deferred,
        "t24_ready": not t24_open,
        "items": rows,
    }


def validate_matrix(matrix):
    expected = {}
    for spec in {row["spec"] for row in matrix}:
        text = (ROOT / spec).read_text(encoding="utf-8")
        for ident in re.findall(r"^\| ((?:A|P|R0[3-8]-|R10-|I11-)\d{2}) \|", text, re.M):
            expected[ident] = spec
    actual = {row["id"]: row["spec"] for row in matrix if not row["id"].startswith("LEGACY-")}
    if len({row["id"] for row in matrix}) != len(matrix) or actual != expected:
        raise ValueError("Matrix identifiers do not match specification")
    if any(not row["tests"] and not row.get("gap") for row in matrix):
        raise ValueError("Missing evidence and explicit gap")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, required=True)
    parser.add_argument("--frontend", type=Path, required=True)
    parser.add_argument("--browser", type=Path, help="JUnit evidence from isolated Chromium smoke")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--require-t24-complete", action="store_true", help="Reject unresolved T24 acceptance rows.")
    args = parser.parse_args()
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    validate_matrix(matrix)
    results = read_results(args.backend)
    for key, statuses in read_results(args.frontend).items():
        results[key].extend(statuses)
    if args.browser is not None:
        for key, statuses in read_results(args.browser).items():
            results[key].extend(statuses)
    report = build_report(matrix, results)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "matrix.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = ["# T24 Mock acceptance", "", "PASS: mapped evidence passed; SKIP: gap/missing/skipped evidence.", "",
             f"T24 ready: {report['t24_ready']}; open T24: {len(report['t24_open'])}; deferred T25: {len(report['t25_deferred'])}.", "",
             "| ID | Status | Requirement | Gap |", "| --- | --- | --- | --- |"]
    for row in report["items"]:
        gap = row.get("gap", "")
        missing = [entry["test"] for entry in row["evidence"] if entry["status"] == "SKIP"]
        if missing:
            gap += " Missing/skipped evidence: " + ", ".join(missing)
        lines.append(f"| {row['id']} | {row['status']} | {row['title']} | {gap} |")
    (args.output / "matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(report["counts"])
    # Fail on actual failed evidence or absent input; explicit manual gaps stay visible.
    return int(
        not args.backend.is_file()
        or not args.frontend.is_file()
        or report["counts"].get("FAIL", 0) > 0
        or (args.require_t24_complete and not report["t24_ready"])
    )


if __name__ == "__main__":
    raise SystemExit(main())
