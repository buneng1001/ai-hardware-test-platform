import {
  Fragment,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { REGRESSION_OVERVIEW_EXPAND_EVENT } from "./V020PrototypeShared";
import { getFactReport, type RegressionResult } from "./factReportsApi";
import "./V030RegressionResult.css";

type RegressionObjectType = "existing" | "new";
type ExecutionType = "manual" | "automation";
type RegressionRow = {
  key: string;
  id: number;
  objectType: RegressionObjectType;
  caseNumber: string;
  title: string;
  module: string;
  riskLevel: "high" | "medium" | "low" | null;
  recommendationLevel: "high" | "medium" | "low";
  caseType: ExecutionType;
  testType: string;
  testItem: string;
  reason: string;
  preconditions: string;
  input: string;
  steps: string;
  expectedResult: string;
  sourceFindings: RegressionResult["candidates"][number]["source_findings"];
};

const PAGE_SIZE = 20;
const priorityLabels: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};
const riskLabels: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};
const executionLabels: Record<string, string> = {
  manual: "人工",
  automation: "自动化",
};
const objectLabels: Record<RegressionObjectType, string> = {
  existing: "复测",
  new: "新增",
};

function renderSummaryInline(text: string) {
  return text
    .split(/(\*\*[^*]+\*\*)/g)
    .map((part, index) =>
      part.startsWith("**") && part.endsWith("**") ? (
        <strong key={index}>{part.slice(2, -2)}</strong>
      ) : (
        part
      ),
    );
}

/** Render existing Markdown-like presentation markers without changing source wording. */
function renderSummaryContent(summary: string) {
  const lines = summary.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index].trim();
    if (!line) {
      index += 1;
      continue;
    }

    const key = blocks.length;
    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      const content = renderSummaryInline(heading[2]);
      if (heading[1].length === 1) {
        blocks.push(<h3 key={key}>{content}</h3>);
      } else if (heading[1].length === 2) {
        blocks.push(<h4 key={key}>{content}</h4>);
      } else {
        blocks.push(<h5 key={key}>{content}</h5>);
      }
      index += 1;
      continue;
    }

    if (/^-{3,}$/.test(line)) {
      blocks.push(<hr key={key} />);
      index += 1;
      continue;
    }

    if (line.startsWith(">")) {
      blocks.push(
        <blockquote key={key}>
          {renderSummaryInline(line.replace(/^>\s?/, ""))}
        </blockquote>,
      );
      index += 1;
      continue;
    }

    const unordered = line.match(/^[-*•]\s+(.+)$/);
    const ordered = line.match(/^\d+[.、．)）]\s+(.+)$/);
    if (unordered || ordered) {
      const items: string[] = [];
      const pattern = ordered ? /^\d+[.、．)）]\s+(.+)$/ : /^[-*•]\s+(.+)$/;
      let cursor = index;
      while (cursor < lines.length) {
        const current = lines[cursor].trim();
        const match = current.match(pattern);
        if (match) {
          items.push(match[1]);
          cursor += 1;
          continue;
        }
        if (!current && lines[cursor + 1]?.trim().match(pattern)) {
          cursor += 1;
          continue;
        }
        break;
      }
      const children = items.map((item, itemIndex) => (
        <li key={itemIndex}>{renderSummaryInline(item)}</li>
      ));
      blocks.push(
        ordered ? <ol key={key}>{children}</ol> : <ul key={key}>{children}</ul>,
      );
      index = cursor;
      continue;
    }

    if (line.length <= 48 && line.endsWith("：")) {
      blocks.push(<h5 key={key}>{renderSummaryInline(line)}</h5>);
    } else {
      blocks.push(<p key={key}>{renderSummaryInline(line)}</p>);
    }
    index += 1;
  }

  return blocks;
}

export function V030RegressionResult({ result }: { result: RegressionResult }) {
  const [module, setModule] = useState("");
  const [riskLevel, setRiskLevel] = useState("");
  const [recommendationLevel, setRecommendationLevel] = useState("");
  const [caseType, setCaseType] = useState("");
  const [objectType, setObjectType] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [summaryExpanded, setSummaryExpanded] = useState(true);
  const allBox = useRef<HTMLInputElement>(null);

  const existingRecommendations = result.existing_case_recommendations ?? [];
  const rows = useMemo<RegressionRow[]>(() => {
    const existingRows: RegressionRow[] = existingRecommendations.map(
      (item) => ({
        key:
          "existing:" +
          (item.record_ref || item.case_number || "unlinked") +
          ":" +
          item.id,
        id: item.id,
        objectType: "existing",
        caseNumber: item.case_number,
        title: item.title,
        module: item.module,
        riskLevel: item.risk_level ?? null,
        recommendationLevel: item.priority,
        caseType: item.case_type ?? "manual",
        testType: item.test_type ?? "",
        testItem: item.test_item ?? "",
        reason: item.reason,
        preconditions: item.preconditions ?? "",
        input: item.input ?? "",
        steps: item.steps ?? "",
        expectedResult: item.expected_result ?? "",
        sourceFindings: item.source_findings,
      }),
    );
    const newRows: RegressionRow[] = result.candidates.map((item) => ({
      key: "new:" + item.id,
      id: item.id,
      objectType: "new",
      caseNumber: "",
      title: item.title,
      module: item.module,
      riskLevel: item.risk_level ?? null,
      recommendationLevel: item.priority,
      caseType: item.case_type,
      testType: item.test_type,
      testItem: item.test_item,
      reason: item.reason,
      preconditions: item.preconditions,
      input: item.input,
      steps: item.steps,
      expectedResult: item.expected_result,
      sourceFindings: item.source_findings,
    }));
    return [...existingRows, ...newRows];
  }, [existingRecommendations, result.candidates]);

  const modules = useMemo(
    () => [...new Set(rows.map((item) => item.module))].sort(),
    [rows],
  );
  const matched = useMemo(
    () =>
      rows.filter(
        (item) =>
          (!module || item.module === module) &&
          (!riskLevel ||
            (riskLevel === "unassessed"
              ? item.riskLevel === null
              : item.riskLevel === riskLevel)) &&
          (!recommendationLevel ||
            item.recommendationLevel === recommendationLevel) &&
          (!caseType || item.caseType === caseType) &&
          (!objectType || item.objectType === objectType),
      ),
    [rows, module, riskLevel, recommendationLevel, caseType, objectType],
  );
  const pageCount = Math.max(1, Math.ceil(matched.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const visibleRows = matched.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE,
  );
  const allMatched =
    matched.length > 0 && matched.every((item) => selected.has(item.key));
  const someMatched = matched.some((item) => selected.has(item.key));

  useEffect(() => {
    if (allBox.current)
      allBox.current.indeterminate = someMatched && !allMatched;
  }, [someMatched, allMatched]);

  useEffect(() => {
    setSelected(new Set());
    setExpanded(new Set());
    setPage(1);
    setModule("");
    setRiskLevel("");
    setRecommendationLevel("");
    setCaseType("");
    setObjectType("");
  }, [result.invocation_id]);
  useEffect(() => {
    setSummaryExpanded(true);
  }, [result.invocation_id]);

  useEffect(() => {
    const expandOverview = () => setSummaryExpanded(true);
    window.addEventListener(REGRESSION_OVERVIEW_EXPAND_EVENT, expandOverview);
    return () =>
      window.removeEventListener(
        REGRESSION_OVERVIEW_EXPAND_EVENT,
        expandOverview,
      );
  }, []);

  const resetPageAnd = (setter: (value: string) => void, value: string) => {
    setter(value);
    setPage(1);
  };
  const selectMatched = (checked: boolean) =>
    setSelected((previous) => {
      const next = new Set(previous);
      for (const item of matched)
        checked ? next.add(item.key) : next.delete(item.key);
      return next;
    });
  const invert = () =>
    setSelected((previous) => {
      const next = new Set(previous);
      for (const item of matched)
        next.has(item.key) ? next.delete(item.key) : next.add(item.key);
      return next;
    });
  const toggle = (key: string, checked: boolean) =>
    setSelected((previous) => {
      const next = new Set(previous);
      checked ? next.add(key) : next.delete(key);
      return next;
    });
  const toggleExpanded = (key: string) =>
    setExpanded((previous) => {
      const next = new Set(previous);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });

  const [sourceBusy, setSourceBusy] = useState<number | null>(null);
  const [sourceError, setSourceError] = useState<{
    id: number;
    message: string;
  } | null>(null);
  const [preview, setPreview] = useState<number | null>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const sourceButton = useRef<HTMLButtonElement | null>(null);
  const sourceSequence = useRef(0);
  useEffect(
    () => () => {
      ++sourceSequence.current;
    },
    [],
  );
  const openSource = async (id: number, button: HTMLButtonElement) => {
    const sequence = ++sourceSequence.current;
    sourceButton.current = button;
    setSourceBusy(id);
    setSourceError(null);
    try {
      const report = await getFactReport(id);
      if (!report || report.id !== id || !report.snapshot)
        throw new Error("invalid report");
      if (sequence === sourceSequence.current) setPreview(id);
    } catch {
      if (sequence === sourceSequence.current) {
        setSourceError({
          id,
          message:
            "报告 #" + id + " 不存在、不可访问或加载失败；原关联发现仍保留。",
        });
      }
    } finally {
      if (sequence === sourceSequence.current) setSourceBusy(null);
    }
  };
  const closePreview = () => {
    setPreview(null);
    sourceButton.current?.focus();
  };
  useEffect(() => {
    if (preview !== null) closeButton.current?.focus();
  }, [preview]);

  if (
    result.generation_status === "legacy_incomplete" ||
    !result.analysis_sections
  ) {
    return (
      <section
        aria-label="旧版智能回归结果"
        className="v030-regression-current"
      >
        <header className="v030-regression-heading">
          <h4>历史建议需要重新生成</h4>
          <p role="alert">
            这份建议由旧版流程生成，尚未完成当前版本的回归分析，暂不可应用。请重新生成智能回归建议。
          </p>
        </header>
      </section>
    );
  }

  const sourceDetails = (item: RegressionRow) => (
    <div className="v030-regression-evidence">
      {item.sourceFindings.map((source, index) => (
        <article
          key={source.report_id + ":" + source.evidence_ref + ":" + index}
        >
          <div>
            <span className="prototype-muted">来源报告</span>
            <button
              type="button"
              className="v030-regression-link"
              disabled={sourceBusy !== null}
              onClick={(event) =>
                void openSource(source.report_id, event.currentTarget)
              }
            >
              报告 #{source.report_id} · {source.product_version}
              {sourceBusy === source.report_id ? "（加载中）" : ""}
            </button>
          </div>
          <div>
            <span className="prototype-muted">关联发现</span>
            <p>{source.finding}</p>
          </div>
          {sourceError?.id === source.report_id && (
            <p role="alert" className="v030-regression-source-error">
              {sourceError.message}
            </p>
          )}
        </article>
      ))}
    </div>
  );

  return (
    <section aria-label="智能回归生成结果" className="v030-regression-current">
      <header className="v030-regression-heading">
        <div>
          <h4>智能回归方案</h4>
          <p className="prototype-muted">
            当前有效建议 · 主报告 #{result.main_report_id}
            {result.generated_at
              ? " · " + result.generated_at.slice(0, 19).replace("T", " ")
              : ""}
            {result.is_mock
              ? " · Mock"
              : result.analysis_mode === "incremental_ai"
                ? " · 增量 AI 核验"
                : " · 报告建议继承"}
          </p>
        </div>
        <p className="prototype-muted">
          G05 仅整理与选择回归项，不写入正式用例或测试组
        </p>
      </header>

      <section
        id="v030-regression-overview"
        className="v030-regression-summary"
        aria-label="本轮测试覆盖与回归判断"
      >
        <div className="v030-regression-summary-heading">
          <div className="v030-regression-section-copy">
            <h4>本轮测试覆盖与回归判断</h4>
            <p className="v030-regression-section-caption">
              已验证成果、未闭环验证与跨模块共性
            </p>
          </div>
          <button
            type="button"
            className="v030-regression-summary-toggle"
            aria-expanded={summaryExpanded}
            aria-controls="v030-regression-summary-content"
            aria-label={summaryExpanded ? "收起回归总览" : "展开回归总览"}
            onClick={() => setSummaryExpanded((value) => !value)}
          >
            <span>{summaryExpanded ? "收起" : "展开"}</span>
            <span aria-hidden="true">{summaryExpanded ? "⌃" : "⌄"}</span>
          </button>
        </div>
        <div
          id="v030-regression-summary-content"
          className="v030-regression-summary-body"
          data-testid="v030-regression-summary-body"
          hidden={!summaryExpanded}
        >
          {renderSummaryContent(result.summary)}
        </div>
      </section>

      <section
        id="v030-regression-cases"
        className="v030-regression-cases"
        aria-label="回归用例"
      >
        <div className="v030-regression-table-heading">
          <div className="v030-regression-section-copy">
            <h4>回归用例清单</h4>
            <p className="v030-regression-section-caption">
              具体执行项：在此筛选并勾选需要回归的用例
            </p>
          </div>
          <p className="prototype-muted" aria-live="polite">
            筛选命中 {matched.length} 条 · 已选 {selected.size} 条
          </p>
        </div>

        <div
          className="v030-regression-case-controls"
          aria-label="回归用例筛选和批量选择"
        >
          <label>
            模块
            <select
              aria-label="回归用例模块筛选"
              value={module}
              onChange={(event) => resetPageAnd(setModule, event.target.value)}
            >
              <option value="">全部模块</option>
              {modules.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label>
            风险等级
            <select
              aria-label="回归用例风险等级筛选"
              value={riskLevel}
              onChange={(event) =>
                resetPageAnd(setRiskLevel, event.target.value)
              }
            >
              <option value="">全部风险等级</option>
              <option value="high">高</option>
              <option value="medium">中</option>
              <option value="low">低</option>
              <option value="unassessed">未评估</option>
            </select>
          </label>
          <label>
            回归建议等级
            <select
              aria-label="回归用例建议等级筛选"
              value={recommendationLevel}
              onChange={(event) =>
                resetPageAnd(setRecommendationLevel, event.target.value)
              }
            >
              <option value="">全部建议等级</option>
              <option value="high">高</option>
              <option value="medium">中</option>
              <option value="low">低</option>
            </select>
          </label>
          <label>
            执行方式
            <select
              aria-label="回归用例执行方式筛选"
              value={caseType}
              onChange={(event) =>
                resetPageAnd(setCaseType, event.target.value)
              }
            >
              <option value="">全部方式</option>
              <option value="manual">人工</option>
              <option value="automation">自动化</option>
            </select>
          </label>
          <label>
            类型
            <select
              aria-label="类型筛选"
              value={objectType}
              onChange={(event) =>
                resetPageAnd(setObjectType, event.target.value)
              }
            >
              <option value="">全部</option>
              <option value="existing">复测</option>
              <option value="new">新增</option>
            </select>
          </label>
          <div className="v030-regression-bulk-actions">
            <button
              type="button"
              className="prototype-secondary"
              disabled={!matched.length}
              onClick={() => selectMatched(true)}
            >
              全选当前筛选结果
            </button>
            <button
              type="button"
              className="prototype-secondary"
              disabled={!matched.length}
              onClick={invert}
            >
              反选当前筛选结果
            </button>
            <button
              type="button"
              className="prototype-secondary"
              disabled={!selected.size}
              onClick={() => setSelected(new Set())}
            >
              清空选择
            </button>
          </div>
        </div>

        <div
          className="v030-regression-table-scroll"
          role="region"
          aria-label="回归用例表格滚动区域"
          tabIndex={0}
        >
          <table
            className="v030-regression-table"
            aria-label="统一回归用例清单"
          >
            <colgroup>
              <col className="v030-regression-col-check" />
              <col className="v030-regression-col-object" />
              <col className="v030-regression-col-title" />
              <col className="v030-regression-col-module" />
              <col className="v030-regression-col-risk" />
              <col className="v030-regression-col-priority" />
              <col className="v030-regression-col-type" />
              <col className="v030-regression-col-reason" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">
                  <input
                    ref={allBox}
                    type="checkbox"
                    aria-label="全选当前筛选结果"
                    checked={allMatched}
                    disabled={!matched.length}
                    onChange={(event) => selectMatched(event.target.checked)}
                  />
                </th>
                <th scope="col">类型</th>
                <th scope="col">用例编号 / 标题</th>
                <th scope="col">所属模块</th>
                <th scope="col">风险等级</th>
                <th scope="col">回归建议等级</th>
                <th scope="col">执行方式</th>
                <th scope="col">回归原因 / 建议</th>
              </tr>
            </thead>
            <tbody>
              {matched.length === 0 ? (
                <tr>
                  <td colSpan={8} className="v030-regression-empty">
                    没有符合当前筛选条件的回归用例。
                  </td>
                </tr>
              ) : (
                visibleRows.map((item) => {
                  const open = expanded.has(item.key);
                  const isSelected = selected.has(item.key);
                  const rowName = item.caseNumber
                    ? item.caseNumber + " " + item.title
                    : item.title;
                  return (
                    <Fragment key={item.key}>
                      <tr
                        className={
                          isSelected
                            ? "v030-regression-row-selected"
                            : undefined
                        }
                      >
                        <td>
                          <input
                            type="checkbox"
                            aria-label={"选择 " + rowName}
                            checked={isSelected}
                            onChange={(event) =>
                              toggle(item.key, event.target.checked)
                            }
                          />
                        </td>
                        <td>
                          <span
                            className={
                              "v030-regression-object v030-regression-object-" +
                              item.objectType
                            }
                          >
                            {objectLabels[item.objectType]}
                          </span>
                        </td>
                        <td>
                          {item.caseNumber && (
                            <small className="v030-regression-case-number">
                              {item.caseNumber}
                            </small>
                          )}
                          <button
                            type="button"
                            className="v030-regression-link v030-regression-title-link"
                            aria-expanded={open}
                            onClick={() => toggleExpanded(item.key)}
                          >
                            {item.title}
                            <span
                              aria-hidden="true"
                              className="v030-regression-chevron"
                            >
                              {open ? "▾" : "▸"}
                            </span>
                          </button>
                        </td>
                        <td>{item.module}</td>
                        <td>
                          <span
                            className={
                              "v030-regression-level " +
                              (item.riskLevel
                                ? "level-" + item.riskLevel
                                : "level-unassessed")
                            }
                          >
                            {item.riskLevel
                              ? riskLabels[item.riskLevel]
                              : "未评估"}
                          </span>
                        </td>
                        <td>
                          <span
                            className={
                              "v030-regression-level level-" +
                              item.recommendationLevel
                            }
                          >
                            {priorityLabels[item.recommendationLevel]}
                          </span>
                        </td>
                        <td>{executionLabels[item.caseType]}</td>
                        <td className="v030-regression-reason">
                          <div>{item.reason}</div>
                        </td>
                      </tr>
                      {open && (
                        <tr className="v030-regression-detail-row">
                          <td colSpan={8}>
                            <section
                              className="v030-regression-detail"
                              aria-label={item.title + " 详情"}
                            >
                              <div className="v030-regression-detail-meta">
                                <span>
                                  类型：{objectLabels[item.objectType]}
                                </span>
                                {item.caseNumber && (
                                  <span>原用例编号：{item.caseNumber}</span>
                                )}
                                <span>
                                  测试类型：{item.testType || "报告快照未提供"}
                                </span>
                                <span>
                                  执行方式：
                                  {executionLabels[item.caseType]}
                                </span>
                              </div>
                              <div className="v030-regression-detail-grid">
                                {(
                                  [
                                    ["测试项", item.testItem],
                                    ["前置条件", item.preconditions],
                                    ["测试输入", item.input],
                                    ["测试步骤", item.steps],
                                    ["预期结果", item.expectedResult],
                                    ["回归原因 / 建议", item.reason],
                                  ] as const
                                ).map(([label, value]) => (
                                  <div key={label}>
                                    <h5>{label}</h5>
                                    <p>{value || "报告快照未提供"}</p>
                                  </div>
                                ))}
                              </div>
                              <h5>来源依据</h5>
                              {item.sourceFindings.length ? (
                                sourceDetails(item)
                              ) : (
                                <p className="prototype-muted">
                                  当前结果未提供可展示的来源说明。
                                </p>
                              )}
                            </section>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="v030-regression-pagination" aria-label="回归用例分页">
          <span>
            每页 {PAGE_SIZE} 条 · 共 {matched.length} 条
          </span>
          <div>
            <button
              type="button"
              className="prototype-secondary"
              aria-label="上一页"
              disabled={currentPage <= 1}
              onClick={() => setPage((value) => Math.max(1, value - 1))}
            >
              上一页
            </button>
            <span aria-live="polite">
              第 {currentPage} / {pageCount} 页
            </span>
            <button
              type="button"
              className="prototype-secondary"
              aria-label="下一页"
              disabled={currentPage >= pageCount}
              onClick={() => setPage((value) => Math.min(pageCount, value + 1))}
            >
              下一页
            </button>
          </div>
        </div>
      </section>

      {preview !== null && (
        <div
          className="v030-regression-preview-overlay"
          onKeyDown={(event) => {
            if (event.key === "Escape") closePreview();
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label={"来源报告 #" + preview + " 预览"}
            className="v030-regression-preview"
          >
            <header>
              <strong>来源报告 #{preview} · 只读预览</strong>
              <button
                ref={closeButton}
                className="prototype-secondary"
                type="button"
                onClick={closePreview}
              >
                关闭报告预览
              </button>
            </header>
            <iframe
              title={"报告 #" + preview + " HTML"}
              src={"/api/fact-reports/" + preview + ".html"}
              sandbox=""
            />
          </section>
        </div>
      )}
    </section>
  );
}
