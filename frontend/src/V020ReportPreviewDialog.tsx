import { Fragment, useEffect } from "react";

import { Status } from "./V020PrototypeShared";
import { V020ReportAnalysisSection } from "./V020ReportAnalysisSection";
import "./V020ReportPreviewDialog.css";
import type {
  FactReport,
  FactReportDomainSection,
  FactReportSnapshotRecord,
  FactReportTestItem,
} from "./factReportsApi";

const statusLabels: Record<string, string> = {
  passed: "通过",
  failed: "不通过",
  blocked: "阻塞",
  not_executed: "未执行",
};

const lifecycleLabels: Record<string, string> = {
  current: "已生成",
  stale: "已过期",
  superseded: "已覆盖",
};

function formatDateTime(value: string | null | undefined) {
  return value ? value.slice(0, 16).replace("T", " ") : "未记录";
}

function statusTone(status: string): "good" | "warn" | "normal" {
  if (status === "passed" || status === "通过") return "good";
  if (status === "failed" || status === "不通过") return "warn";
  return "normal";
}

function actualResult(record: FactReportSnapshotRecord) {
  if (
    record.status === "not_executed" &&
    (!record.message || record.message === "未填写补充说明")
  ) {
    return "本次未执行";
  }
  return record.message || "未记录实际结果";
}

function recordNotes(record: FactReportSnapshotRecord) {
  return [record.notes, record.result_consistency]
    .map((item) => item?.trim())
    .filter(Boolean)
    .join("；");
}

function itemAnchor(number: string) {
  return "rpt-item-" + number.replace(/[^0-9a-zA-Z-]/g, "-");
}

function moduleAnchor(domain: FactReportDomainSection, number: string) {
  return (
    "rpt-module-" + domain.key + "-" + number.replace(/[^0-9a-zA-Z-]/g, "-")
  );
}

function ReportResultRow({ record }: { record: FactReportSnapshotRecord }) {
  const conditions = [
    ["前置条件", record.preconditions],
    ["输入数据", record.input],
    ["测试步骤", record.steps],
    ["预期结果", record.expected_result],
  ].filter((item): item is [string, string] => Boolean(item[1]?.trim()));
  const notes = recordNotes(record);

  return (
    <tr>
      <td>
        <strong>{record.title || "未命名测试项目"}</strong>
        <small>
          {record.source || "执行方式未记录"}
          {record.case_number ? " · 用例编号 " + record.case_number : ""}
        </small>
        {conditions.length ? (
          <dl className="prototype-report-condition-list">
            {conditions.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="prototype-report-empty">未提供详细试验条件。</p>
        )}
      </td>
      <td>
        <Status tone={statusTone(record.status)}>
          {statusLabels[record.status] ?? record.status}
        </Status>
        <p>{actualResult(record)}</p>
      </td>
      <td>{notes || "—"}</td>
    </tr>
  );
}

function ReportItem({ item }: { item: FactReportTestItem }) {
  return (
    <section
      className="prototype-report-test-item"
      id={itemAnchor(item.number)}
    >
      <h4>
        {item.number} {item.name}
      </h4>
      <dl className="prototype-report-item-meta">
        <div>
          <dt>a) 实际测试环境</dt>
          <dd>{item.environment || "未记录"}</dd>
        </div>
        <div>
          <dt>b) 技术条件及要求</dt>
          <dd>{item.technical_requirements || "未记录"}</dd>
        </div>
        <div>
          <dt>c) 试验起止时间</dt>
          <dd>{item.trial_period || "未记录"}</dd>
        </div>
        <div>
          <dt>d) 试验准备</dt>
          <dd>{item.preparation || "未记录"}</dd>
        </div>
      </dl>
      <h5>e) 测试结果</h5>
      <div className="prototype-report-detail-table-wrap">
        <table className="prototype-table prototype-report-result-table">
          <thead>
            <tr>
              <th>试验条件</th>
              <th>试验结果</th>
              <th>备注</th>
            </tr>
          </thead>
          <tbody>
            {item.records.length ? (
              item.records.map((record, index) => (
                <ReportResultRow
                  key={
                    (record.case_number || "case") +
                    "-" +
                    record.source +
                    "-" +
                    index
                  }
                  record={record}
                />
              ))
            ) : (
              <tr>
                <td>未记录</td>
                <td>未记录实际结果</td>
                <td>—</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="prototype-report-item-conclusion">
        f) 测试结论：
        <Status tone={statusTone(item.conclusion)}>{item.conclusion}</Status>
      </p>
      {item.consistency_note && (
        <p className="prototype-report-consistency-note">
          {item.consistency_note}
        </p>
      )}
    </section>
  );
}

function ReportOverview({ sections }: { sections: FactReportDomainSection[] }) {
  return (
    <section
      aria-labelledby="rpt-overview"
      className="prototype-report-overview"
    >
      <h2 id="rpt-overview">测试项目总览</h2>
      <p className="prototype-report-overview-hint">
        按项目原有测试领域浏览。展开目录后，可点击模块或测试项目直接跳转到报告正文。
      </p>
      <div className="prototype-report-overview-domains">
        {sections.map((domain) => {
          const items = domain.modules.flatMap((module) => module.items);
          const passed = items.filter(
            (item) => item.conclusion === "通过",
          ).length;
          const failed = items.filter(
            (item) => item.conclusion === "不通过",
          ).length;
          const pending = items.length - passed - failed;
          const summary = [
            passed > 0 ? `通过 ${passed}` : "",
            failed > 0 ? `不通过 ${failed}` : "",
            pending > 0 ? `待处理 ${pending}` : "",
          ]
            .filter(Boolean)
            .join(" · ");

          return (
            <details
              className="prototype-report-overview-domain"
              key={domain.key}
            >
              <summary>
                <span className="prototype-report-overview-domain-name">
                  {domain.numeral}、{domain.name}
                </span>
                <span className="prototype-report-overview-count">
                  {items.length} 项
                </span>
                <span className="prototype-report-overview-stats">
                  {summary || "暂无测试项目"}
                </span>
              </summary>
              <div className="prototype-report-overview-content">
                {domain.modules.map((module) => (
                  <section
                    className="prototype-report-overview-module"
                    key={module.number}
                  >
                    <h3>
                      <a href={`#${moduleAnchor(domain, module.number)}`}>
                        {module.number} {module.name}
                      </a>
                    </h3>
                    <ul>
                      {module.items.map((item) => (
                        <li key={item.number}>
                          <a href={`#${itemAnchor(item.number)}`}>
                            <span>
                              {item.number} {item.name}
                            </span>
                          </a>
                          <Status tone={statusTone(item.conclusion)}>
                            {item.conclusion}
                          </Status>
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}{" "}
              </div>
            </details>
          );
        })}
      </div>
    </section>
  );
}
function ReportDomains({ sections }: { sections: FactReportDomainSection[] }) {
  return (
    <>
      {sections.map((domain) => (
        <section
          aria-labelledby={"rpt-domain-heading-" + domain.key}
          className="prototype-report-domain"
          id={"rpt-domain-" + domain.key}
          key={domain.key}
        >
          <h2 id={"rpt-domain-heading-" + domain.key}>
            {domain.numeral}、{domain.name}
          </h2>
          {domain.modules.length === 0 && (
            <p className="prototype-report-domain-empty">
              当前来源中没有归入该领域的测试项目。
            </p>
          )}
          {domain.modules.map((module) => (
            <section
              className="prototype-report-module-section"
              id={moduleAnchor(domain, module.number)}
              key={module.number}
            >
              <h3>
                {module.number} {module.name}
              </h3>
              {module.items.map((item) => (
                <ReportItem key={item.number} item={item} />
              ))}
            </section>
          ))}
        </section>
      ))}
    </>
  );
}

function formatPercent(rate: number | null | undefined) {
  if (rate === null || rate === undefined) return "未记录";
  return `${Number.isInteger(rate) ? rate : rate.toFixed(1)}%`;
}

function ReportHistoryComparison({
  reports,
}: {
  reports: NonNullable<FactReport["snapshot"]["historical_reports"]>;
}) {
  if (reports.length === 0) return null;

  return (
    <section
      aria-labelledby="rpt-history"
      className="prototype-report-history-comparison"
    >
      <h2 id="rpt-history">历史最终报告对照（不计入当前版本统计）</h2>
      <div className="prototype-report-history-cards">
        {reports.map((item) => {
          const scope = item.statistics_snapshot.scope_overview;
          const overall = item.statistics_snapshot.pass_rate.overall;
          return (
            <article key={item.report_id}>
              <header>
                <div>
                  <h3>
                    <span>{item.product_version}</span> ·{" "}
                    <span>{item.test_group}</span>
                  </h3>
                  <small>历史报告 #{item.report_id}</small>
                </div>
                <strong>{formatPercent(overall.rate)}</strong>
              </header>
              <div className="prototype-report-history-stats">
                <div>
                  <span>纳入用例</span>
                  <strong>{scope.original_case_count}</strong>
                </div>
                <div>
                  <span>测试模块</span>
                  <strong>{scope.module_count}</strong>
                </div>
                <div>
                  <span>通过 / 失败</span>
                  <strong>
                    {overall.passed} / {overall.failed}
                  </strong>
                </div>
              </div>
              <p>
                阶段结论：
                {item.statistics_snapshot.stage_progress.conclusion || "未记录"}
              </p>
              <small>生成时间：{formatDateTime(item.generated_at)}</small>
            </article>
          );
        })}
      </div>
    </section>
  );
}

/** 最终报告以原始项目结构为基准：四大领域、三级目录、逐项 a-f 结构和独立 AI 分析。 */
export function V020ReportPreviewDialog({
  report,
  groupName,
  busy,
  onBack,
  onClose,
  onRetryAnalysis,
  onRerunAnalysis,
  onCheckRepeat,
  onRefreshAnalysis,
  onCancelAnalysis,
  focusAiSection = false,
}: {
  report: FactReport;
  groupName: string;
  busy: boolean;
  onBack: () => void;
  onClose: () => void;
  onRetryAnalysis: (resumeChoice?: "continue" | "restart") => void;
  onRerunAnalysis: (
    overwrite: boolean,
    resumeChoice?: "continue" | "restart",
  ) => void;
  onCheckRepeat: () => Promise<{
    resume_available?: boolean;
    same_input: boolean;
    has_previous: boolean;
    running_same_operation: boolean;
    occupied_other: boolean;
  }>;
  onRefreshAnalysis: () => Promise<void>;
  onCancelAnalysis: () => Promise<string>;
  focusAiSection?: boolean;
}) {
  const snapshot = report.snapshot;
  const basic = snapshot.basic_information;
  const reportSections = snapshot.report_sections ?? [];

  useEffect(() => {
    if (!focusAiSection) return;
    let timer: number | undefined;
    const frame = window.requestAnimationFrame(() => {
      const heading = document.getElementById("rpt-ai");
      const section = heading?.closest(".prototype-report-ai-section");
      if (!heading || !section) return;
      section.classList.add("v030-report-ai-focus");
      heading.scrollIntoView({ behavior: "smooth", block: "start" });
      timer = window.setTimeout(
        () => section.classList.remove("v030-report-ai-focus"),
        2400,
      );
    });
    return () => {
      window.cancelAnimationFrame(frame);
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [focusAiSection, report.id]);
  return (
    <div className="prototype-report-overlay prototype-report-overlay--preview">
      <section
        className="prototype-report-html"
        role="dialog"
        aria-modal="true"
        aria-label={"报告 #" + report.id + " HTML 预览"}
      >
        <div className="prototype-report-preview-toolbar">
          <button
            className="prototype-secondary"
            type="button"
            aria-label="返回报告列表"
            onClick={onBack}
          >
            ← 返回报告列表
          </button>
          <span>
            最终测试报告 · {groupName} ·{" "}
            {lifecycleLabels[report.lifecycle_status]}
          </span>
          <button
            className="prototype-report-close"
            type="button"
            aria-label="关闭报告预览"
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <details className="prototype-report-toc">
          <summary>报告目录</summary>
          <ol>
            <li>
              <a href="#rpt-overview">测试项目总览</a>
            </li>
            {reportSections.map((domain) => (
              <li key={domain.key}>
                <a href={"#rpt-domain-" + domain.key}>
                  {domain.numeral}、{domain.name}
                </a>
              </li>
            ))}
            {snapshot.historical_reports?.length ? (
              <li>
                <a href="#rpt-history">历史最终报告对照</a>
              </li>
            ) : null}
            <li>
              <a href="#rpt-ai">AI 测试分析</a>
            </li>
          </ol>
        </details>

        <article className="prototype-report-document prototype-report-document--classic">
          <header>
            <div>
              <span className="prototype-kicker">
                ORIGIN FOUNDRY · TEST REPORT
              </span>
              <h1>
                <span>{basic.project_name || groupName}</span>
                <span>最终测试报告</span>
              </h1>
              <p>
                {basic.product_name} · {basic.product_version} · {groupName}
              </p>
              <p className="prototype-report-generated-at">
                数据来源：{basic.contains || "未记录"}
              </p>
              <p className="prototype-report-generated-at">
                报告生成时间：{formatDateTime(basic.generated_at)}
              </p>
            </div>
          </header>

          {snapshot.warnings.map((warning) => (
            <p className="prototype-inline-note" key={warning} role="status">
              {warning}
            </p>
          ))}
          {report.lifecycle_status !== "current" && (
            <p className="prototype-inline-note" role="status">
              该在线报告
              {report.lifecycle_status === "stale" ? "已过期" : "已被覆盖"}
              ，仍可查看和下载；系统不会自动改写已生成的事实内容。
            </p>
          )}

          <ReportOverview sections={reportSections} />
          <ReportDomains sections={reportSections} />
          <ReportHistoryComparison
            reports={snapshot.historical_reports ?? []}
          />

          <V020ReportAnalysisSection
            busy={busy}
            onRefresh={onRefreshAnalysis}
            onCancel={onCancelAnalysis}
            onRerun={onRerunAnalysis}
            onCheckRepeat={onCheckRepeat}
            onRetry={onRetryAnalysis}
            report={report}
          />

          <div className="prototype-report-downloads">
            <a href={"/api/fact-reports/" + report.id + ".html"} download>
              下载 HTML 报告
            </a>
            <a href={"/api/fact-reports/" + report.id + ".txt"} download>
              下载纯文字报告
            </a>
          </div>
        </article>
      </section>
    </div>
  );
}
