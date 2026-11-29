"""Final fact-report rendering follows the supplied EVT1 Word report structure."""

from types import SimpleNamespace

from app.fact_report_rendering import _cross_module_directions, _humanize_analysis_text, _module_names_for_direction
from app.fact_report_structure import build_report_sections, classify_report_domain
from tests import test_t05_report_ai_gate as t05

prepared = t05.prepared


def test_html_report_uses_reference_report_hierarchy_and_three_column_results(prepared, monkeypatch):
    client, project_id, _, _, report = prepared
    t05.enable_ai(client, monkeypatch)
    monkeypatch.setenv("REPORT_ANALYSIS_MODE", "mock")
    result = client.post(f"/api/fact-reports/{report['id']}/analysis")
    assert result.status_code == 201, result.text
    assert client.get(f"/api/fact-reports/{report['id']}").json()["project_id"] == project_id

    html = client.get(f"/api/fact-reports/{report['id']}.html").text
    assert "测试项目总览" in html
    for domain_title in (
        "一、软件功能测试",
        "二、通信与外设测试",
        "三、稳定性与异常场景测试",
        "四、固件与系统专项",
    ):
        assert domain_title in html
    assert "当前来源中没有归入该领域的测试项目" in html
    assert "编号" in html and "项目名称" in html and "是否通过" in html
    assert "a) 实际测试环境" in html
    assert "b) 技术条件及要求" in html
    assert "c) 试验起止时间" in html
    assert "d) 试验准备" in html
    assert "e) 测试结果" in html
    assert "f) 测试结论" in html
    assert "<th>试验条件</th><th>试验结果</th><th>备注</th>" in html
    assert "试验条件及预期" not in html
    assert "AI 测试分析" in html
    assert "项目与版本背景" in html
    assert "版本补充说明" in html
    assert "原始版本要求" in html
    assert "测试平台：纯硬件" in html
    assert "整体测试评价" in html
    assert "本轮测试结论" in html
    assert "本轮范围与执行情况" in html
    assert "ai-execution-summary-table" in html
    assert "记录来源" in html and "记录总数" in html
    assert "已验证成果" in html
    assert "多批次分析：综合各批次证据" not in html
    assert 'id="appendix"' not in html
    assert "<section class='report-appendix-block'" not in html
    assert "主要问题" in html
    assert "质量风险" in html
    assert "后续验证重点" in html
    assert "跨模块关联分析" in html
    assert "测试覆盖缺口" in html
    # AI 的内部证据键只用于程序追溯，不应出现在面向人的报告正文。
    assert "stage_progress" not in html
    assert "record:0:0" not in html
    assert "module:0" not in html


def test_plain_text_report_uses_the_same_reference_report_sequence(prepared):
    client, _, _, _, report = prepared
    response = client.get(f"/api/fact-reports/{report['id']}.txt")
    assert response.status_code == 200
    body = response.text
    assert "测试项目总览" in body
    for domain_title in (
        "一、软件功能测试",
        "二、通信与外设测试",
        "三、稳定性与异常场景测试",
        "四、固件与系统专项",
    ):
        assert domain_title in body
    assert "当前来源中没有归入该领域的测试项目" in body
    assert "1.1.1" in body
    assert "a) 实际测试环境：" in body
    assert "b) 技术条件及要求：" in body
    assert "c) 试验起止时间：" in body
    assert "d) 试验准备：" in body
    assert "e) 测试结果：" in body
    assert "试验条件 | 试验结果 | 备注" in body
    assert "f) 测试结论：" in body
    assert "AI 测试分析" in body
    assert "项目与版本背景" in body
    assert "原始版本要求" in body
    assert "附录" not in body
    assert "试验条件及预期" not in body


def test_internal_ai_evidence_keys_are_rendered_as_human_names(prepared):
    _, _, _, _, report = prepared
    snapshot = report["snapshot"]
    module_name = snapshot["modules"][0]["name"]
    record_title = snapshot["modules"][0]["records"][0]["title"]
    case_number = snapshot["modules"][0]["records"][0]["case_number"]
    rendered = _humanize_analysis_text(
        f"优先回归 module:0，重点复测 record:0:0（{case_number}），并参考 stage_progress。",
        snapshot,
    )
    assert module_name in rendered
    assert record_title in rendered
    assert "总体测试结论" in rendered
    assert "module:0" not in rendered
    assert "record:0:0" not in rendered
    assert case_number not in rendered
    assert "stage_progress" not in rendered


def test_reference_domain_classification_keeps_adb_export_and_wifi_pressure_in_expected_domains():
    assert classify_report_domain("基础功能") == "software"
    assert classify_report_domain("采集功能") == "software"
    assert classify_report_domain("储存功能") == "software"
    assert classify_report_domain("ADB 数据导出功能") == "software"
    assert classify_report_domain("WiFi 测试") == "communication"
    assert classify_report_domain("蓝牙测试") == "communication"
    assert classify_report_domain("ADB 功能测试") == "communication"
    assert classify_report_domain("WiFi 压力测试") == "communication"
    assert classify_report_domain("长时间运行稳定性") == "stability"
    assert classify_report_domain("模拟异常状态测试") == "stability"
    assert classify_report_domain("储存功能异常测试") == "stability"
    assert classify_report_domain("低电量保护") == "stability"
    assert classify_report_domain("系统异常恢复") == "stability"
    assert classify_report_domain("固件升级测试") == "firmware"
    assert classify_report_domain("命令行工具可用性") == "firmware"
    assert classify_report_domain("清晰度与解析力", "长时间录制稳定性") == "stability"
    assert classify_report_domain("丢帧检测", "异常断电完整性") == "stability"


def test_report_sections_have_four_domains_continuous_numbering_and_source_metadata():
    snapshot = {
        "basic_information": {"product_profile": {"test_environment": "办公室常温，温度：26℃~28℃"}},
        "modules": [
            {
                "name": "基础功能",
                "records": [
                    {
                        "case_number": "HeadCam-PWR-FUNC-001",
                        "title": "关机状态下开机",
                        "module": "基础功能",
                        "test_item": "Power 按键",
                        "status": "failed",
                        "source": "人工",
                        "source_filename": "数采头环 EVT1 测试用例 V1.0.xlsx",
                        "test_type": "manual",
                        "pre_test_notes": "样机：头环-17、头环-21",
                        "planned_execution_time": "2026-06-22T11:00:00+08:00",
                        "executed_at": "2026-06-22T10:00:00+08:00",
                    }
                ],
            },
            {
                "name": "WiFi 测试",
                "records": [
                    {
                        "case_number": "HeadCam-WIFI-001",
                        "title": "连接 2.4G / 5G WiFi",
                        "module": "WiFi 测试",
                        "test_item": "WiFi 搜索与连接功能",
                        "status": "passed",
                        "source": "自动化",
                        "source_filename": "数采头环 EVT1 测试用例 V1.0.xlsx",
                        "test_type": "automation",
                        "execution_started_at": "2026-06-22T09:00:00+08:00",
                        "execution_completed_at": "2026-06-22T09:30:00+08:00",
                    }
                ],
            },
            {
                "name": "长时间运行稳定性",
                "records": [
                    {
                        "case_number": "HeadCam-STB-001",
                        "title": "工作续航测试",
                        "module": "长时间运行稳定性",
                        "test_item": "工作续航",
                        "status": "blocked",
                        "source": "人工",
                    }
                ],
            },
            {
                "name": "固件升级测试",
                "records": [
                    {
                        "case_number": "X5-UPG-001",
                        "title": "正常刷机流程",
                        "module": "固件升级测试",
                        "test_item": "正常刷机流程",
                        "status": "passed",
                        "source": "人工",
                    }
                ],
            },
        ],
    }

    sections = build_report_sections(snapshot)
    assert [section["name"] for section in sections] == [
        "软件功能测试",
        "通信与外设测试",
        "稳定性与异常场景测试",
        "固件与系统专项",
    ]
    assert [section["modules"][0]["number"] for section in sections] == ["1.1", "2.1", "3.1", "4.1"]
    assert [section["modules"][0]["items"][0]["number"] for section in sections] == ["1.1.1", "2.1.1", "3.1.1", "4.1.1"]

    power = sections[0]["modules"][0]["items"][0]
    assert power["environment"] == "办公室常温，温度：26℃~28℃"
    assert "《数采头环 EVT1 测试用例 V1.0》" in power["technical_requirements"]
    assert "HeadCam-PWR-FUNC-001" in power["technical_requirements"]
    assert "未记录正式起止时间" in power["trial_period"]
    assert "2026-06-22 10:00" in power["trial_period"]
    assert "头环-17" in power["preparation"]
    assert "2026-06-22T11:00:00" not in power["preparation"]
    assert power["conclusion"] == "不通过"

    wifi = sections[1]["modules"][0]["items"][0]
    assert "2026-06-22 09:00 ~ 2026-06-22 09:30" in wifi["trial_period"]
    assert wifi["conclusion"] == "通过"


def test_one_source_module_can_be_split_by_test_item_and_empty_reference_domains_remain():
    snapshot = {
        "basic_information": {},
        "modules": [
            {
                "name": "清晰度与解析力",
                "records": [
                    {
                        "title": "中心清晰度",
                        "test_item": "中心清晰度",
                        "status": "passed",
                    },
                    {
                        "title": "长时间录制稳定性",
                        "test_item": "长时间录制稳定性",
                        "status": "failed",
                    },
                ],
            }
        ],
    }

    sections = build_report_sections(snapshot)
    assert [section["name"] for section in sections] == [
        "软件功能测试",
        "通信与外设测试",
        "稳定性与异常场景测试",
        "固件与系统专项",
    ]
    software = sections[0]
    stability = sections[2]
    assert software["modules"][0]["name"] == "清晰度与解析力"
    assert software["modules"][0]["items"][0]["name"] == "中心清晰度"
    assert stability["modules"][0]["name"] == "清晰度与解析力"
    assert stability["modules"][0]["items"][0]["name"] == "长时间录制稳定性"
    assert sections[1]["modules"] == []
    assert sections[3]["modules"] == []


def test_web_app_and_hybrid_reports_preserve_source_modules_and_three_level_hierarchy():
    for platform in ("web", "app", "hardware_software"):
        snapshot = {
            "basic_information": {
                "product_profile": {
                    "platform": platform,
                    "test_environment": "测试环境 A",
                }
            },
            "modules": [
                {
                    "name": "账号与权限",
                    "records": [
                        {
                            "case_number": "APP-AUTH-001",
                            "title": "用户登录",
                            "module": "账号与权限",
                            "test_item": "登录流程",
                            "status": "passed",
                            "source": "人工",
                        }
                    ],
                },
                {
                    "name": "设备联动",
                    "records": [
                        {
                            "case_number": "SYS-LINK-001",
                            "title": "设备状态同步",
                            "module": "设备联动",
                            "test_item": "状态同步",
                            "status": "passed",
                            "source": "人工",
                        }
                    ],
                },
            ],
        }

        sections = build_report_sections(snapshot)

        assert len(sections) == 1
        assert sections[0]["name"] == "测试项目"
        assert [module["name"] for module in sections[0]["modules"]] == [
            "账号与权限",
            "设备联动",
        ]
        assert [item["number"] for module in sections[0]["modules"] for item in module["items"]] == ["1.1.1", "1.2.1"]
        assert all(item["environment"] == "测试环境 A" for module in sections[0]["modules"] for item in module["items"])


def test_ai_cross_module_evidence_requires_two_distinct_modules():
    directions = [
        {
            "title": "采集与通信链路协同",
            "evidence_refs": ["module:0", "record:1:2"],
        },
        {
            "title": "单模块录制边界",
            "evidence_refs": ["module:0", "record:0:3"],
        },
    ]
    snapshot = {
        "modules": [
            {"name": "采集功能", "records": []},
            {"name": "通信功能", "records": []},
        ]
    }

    cross_module = _cross_module_directions(directions)
    assert [item["title"] for item in cross_module] == ["采集与通信链路协同"]
    assert _module_names_for_direction(cross_module[0], snapshot) == ["采集功能", "通信功能"]

    # Pydantic analysis directions are attribute objects rather than dictionaries.
    model_direction = SimpleNamespace(
        evidence_refs=["module:0", "record:1:2"],
        title="跨模块证据",
        risk="上下游状态可能相互影响。",
        direction="补充联合验证。",
    )
    assert _cross_module_directions([model_direction]) == [model_direction]
    assert _module_names_for_direction(model_direction, snapshot) == ["采集功能", "通信功能"]
