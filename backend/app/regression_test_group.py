"""T20 helpers for deferred, explicitly authorized automation group membership."""

import sqlite3
from datetime import UTC, datetime


def _now() -> str:
    return datetime.now(UTC).isoformat()


def add_authorized_automation_to_group(
    connection: sqlite3.Connection,
    *,
    application_id: int,
    test_group_id: int,
    automation_test_case_id: int,
) -> bool:
    """Add one explicitly authorized, technically valid automation asset exactly once."""
    authorization = connection.execute(
        """
        SELECT application.id, application.target_product_version_id,
               application.target_test_group_id, application.test_group_added_at,
               automation.product_version_id, automation.validation_status
        FROM regression_automation_applications application
        JOIN automation_test_cases automation
          ON automation.id = application.automation_test_case_id
        WHERE application.id = ? AND application.automation_test_case_id = ?
        """,
        (application_id, automation_test_case_id),
    ).fetchone()
    if authorization is None:
        raise ValueError("自动化回归应用记录不存在，无法确认测试组授权")
    if authorization["target_test_group_id"] != test_group_id:
        raise ValueError("自动化建议未获得加入当前测试组的授权")
    if authorization["target_product_version_id"] != authorization["product_version_id"]:
        raise ValueError("自动化资产与目标产品版本不一致")
    group = connection.execute(
        "SELECT product_version_id FROM test_groups WHERE id = ?", (test_group_id,)
    ).fetchone()
    if group is None or group["product_version_id"] != authorization["product_version_id"]:
        raise ValueError("目标测试组不存在或与自动化资产产品版本不一致")
    if authorization["validation_status"] != "passed":
        return False
    if authorization["test_group_added_at"]:
        return True

    position = connection.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 FROM test_group_automation_cases WHERE test_group_id = ?",
        (test_group_id,),
    ).fetchone()[0]
    timestamp = _now()
    inserted = connection.execute(
        "INSERT OR IGNORE INTO test_group_automation_cases "
        "(test_group_id, automation_test_case_id, position) VALUES (?, ?, ?)",
        (test_group_id, automation_test_case_id, position),
    ).rowcount
    connection.execute(
        "UPDATE regression_automation_applications SET test_group_added_at = ? WHERE id = ?",
        (timestamp, application_id),
    )
    if inserted:
        connection.execute("UPDATE test_groups SET updated_at = ? WHERE id = ?", (timestamp, test_group_id))
        connection.execute(
            "UPDATE projects SET updated_at = ? WHERE id = "
            "(SELECT project_id FROM product_versions WHERE id = ?)",
            (timestamp, authorization["product_version_id"]),
        )
    return True


def add_pending_authorized_automation_to_group(connection: sqlite3.Connection, product_version_id: int) -> int:
    """After validation, fulfill stored user authorizations without asking for a second review."""
    rows = connection.execute(
        """
        SELECT application.id AS application_id,
               application.target_test_group_id AS test_group_id,
               application.automation_test_case_id
        FROM regression_automation_applications application
        JOIN automation_test_cases automation
          ON automation.id = application.automation_test_case_id
        WHERE application.target_product_version_id = ?
          AND application.target_test_group_id IS NOT NULL
          AND application.test_group_added_at IS NULL
          AND automation.validation_status = 'passed'
        ORDER BY application.id
        """,
        (product_version_id,),
    ).fetchall()
    added = 0
    for row in rows:
        if add_authorized_automation_to_group(
            connection,
            application_id=row["application_id"],
            test_group_id=row["test_group_id"],
            automation_test_case_id=row["automation_test_case_id"],
        ):
            added += 1
    return added
