// Optional real Chromium smoke for T24, using isolated profile + synthetic APIs.
// Run after frontend build: node scripts/t24_browser_smoke.mjs <Chrome/Edge executable> [JUnit path]
// No real model calls, project database, or existing browser profile are used.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { mkdtemp, readFile, rm, writeFile, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  projectSummary,
  productVersion,
} from "../frontend/src/test/casesFixtures.ts";
import {
  factReport,
  completedAnalysis,
  reportHistoryItem,
} from "../frontend/src/test/reportFixtures.ts";
import {
  testGroupDetail,
  groupSummary,
} from "../frontend/src/test/testGroupFixtures.ts";

const browser = process.argv[2];
const junit = process.argv[3];
assert(browser, "Pass the Chromium executable path");
const root = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../frontend/dist",
);
const profile = await mkdtemp(join(tmpdir(), "t24-browser-"));
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(read, label, ms = 12000) {
  const end = Date.now() + ms;
  let value, last;
  while (Date.now() < end) {
    try {
      value = await read();
      if (value) return value;
    } catch (error) {
      last = error;
    }
    await delay(100);
  }
  throw new Error("Timeout: " + label + (last ? ": " + last.message : ""));
}
const projects = [projectSummary, { ...projectSummary, id: 2, name: "T24-B" }];
const reports = [5, 6].map((id, i) =>
  factReport({
    id,
    project_id: i + 1,
    product_version_id: i + 11,
    test_group_id: i + 21,
    analysis: completedAnalysis(),
  }),
);
const groups = [21, 22].map((id, i) =>
  testGroupDetail({ id, product_version_id: i + 11 }),
);
const active = {
  invocation_id: "t24-browser-active",
  operation_type: "intelligent_regression",
  display_name: "智能回归建议生成",
  project_id: 1,
  project_name: projectSummary.name,
  resource_id: 5,
  status: "running",
  stopping: false,
  started_at: "2026-12-02T00:00:00Z",
  execution_mode: "checkpointed_batch",
  cancel_requested_at: null,
  config_fingerprint: "fixture",
  input_fingerprint: "fixture",
};
const writes = [];
const server = createServer(async (req, res) => {
  try {
    const path = new URL(req.url, "http://localhost").pathname;
    const json = (value, status = 200) => {
      res.writeHead(status, {
        "content-type": "application/json; charset=utf-8",
        "cache-control": "no-store",
      });
      res.end(JSON.stringify(value));
    };
    if (path.startsWith("/api/")) {
      if (req.method !== "GET") writes.push(path);
      if (path === "/api/settings/ai/state")
        return json({
          enabled: true,
          can_enable: true,
          reason: null,
          provider: "deepseek",
          model: "deepseek-flash",
        });
      if (path === "/api/settings/ai/active-invocation")
        return json({ active });
      if (path === "/api/settings/ai/invocations/t24-browser-active/cancel") {
        active.stopping = true;
        return json({ stopping: true });
      }
      if (path === "/api/projects") return json(projects);
      let m = path.match(/^\/api\/projects\/([12])$/);
      if (m) {
        const i = Number(m[1]) - 1;
        return json({
          ...projects[i],
          product_versions: [
            { ...productVersion, id: 11 + i, project_id: i + 1 },
          ],
        });
      }
      m = path.match(/^\/api\/projects\/([12])\/trends$/);
      if (m)
        return json({
          project_id: Number(m[1]),
          status: "empty",
          message: "暂无趋势",
          points: [],
        });
      m = path.match(/^\/api\/product-versions\/(11|12)\/test-groups$/);
      if (m)
        return json({
          items: [groupSummary(groups[Number(m[1]) - 11])],
          page: 1,
          page_size: 20,
          total: 1,
        });
      m = path.match(/^\/api\/test-groups\/(21|22)(.*)$/);
      if (m) {
        const i = Number(m[1]) - 21,
          tail = m[2];
        if (!tail) return json(groups[i]);
        if (tail === "/manual-test-result-batches")
          return json({
            test_group_id: 21 + i,
            product_version_id: 11 + i,
            cases: [],
            batches: [],
          });
        if (tail === "/report-history")
          return json({ items: [reportHistoryItem(5 + i)] });
        if (tail === "/intelligent-regression/current")
          return json({ project_id: i + 1, result: null });
        return json({ items: [] });
      }
      m = path.match(/^\/api\/fact-reports\/([56])(.*)$/);
      if (m) {
        const i = Number(m[1]) - 5;
        if (!m[2]) return json(reports[i]);
        if (m[2].endsWith("/current"))
          return json({ project_id: i + 1, result: null });
        if (m[2].endsWith("/progress"))
          return json({
            invocation_id: active.invocation_id,
            status: "running",
            stopping: active.stopping,
            phase: "incremental_review",
            completed_batches: 0,
            total_batches: 2,
          });
        return json({ items: [] });
      }
      return json({ detail: "Mock fixture route not defined" }, 404);
    }
    const file =
      path === "/" ? join(root, "index.html") : resolve(root, "." + path);
    if (!file.startsWith(root + "\\") && !file.startsWith(root + "/")) {
      res.writeHead(404);
      res.end();
      return;
    }
    const types = {
      ".html": "text/html; charset=utf-8",
      ".js": "text/javascript",
      ".css": "text/css",
      ".svg": "image/svg+xml",
      ".png": "image/png",
    };
    res.writeHead(200, {
      "content-type": types[extname(file)] || "application/octet-stream",
    });
    res.end(await readFile(file));
  } catch {
    if (!res.headersSent) res.writeHead(404);
    res.end();
  }
});
let child, ws;
let passed = false;
try {
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const url = "http://127.0.0.1:" + server.address().port;
  child = spawn(
    browser,
    [
      "--headless=new",
      "--disable-gpu",
      "--disable-dev-shm-usage",
      "--no-first-run",
      "--no-default-browser-check",
      "--remote-debugging-port=0",
      "--user-data-dir=" + profile,
      "about:blank",
    ],
    { stdio: "ignore" },
  );
  const port = (
    await until(
      async () => await readFile(join(profile, "DevToolsActivePort"), "utf8"),
      "browser startup",
    )
  ).split(/\r?\n/)[0];
  const page = await until(
    async () =>
      (
        await (await fetch("http://127.0.0.1:" + port + "/json/list")).json()
      ).find((x) => x.type === "page"),
    "page",
  );
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => {
    ws.addEventListener("open", r, { once: true });
    ws.addEventListener("error", j, { once: true });
  });
  let id = 0;
  const waiting = new Map();
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (waiting.has(msg.id)) {
      waiting.get(msg.id)(msg);
      waiting.delete(msg.id);
    }
  });
  const send = async (method, params = {}) =>
    new Promise((r, j) => {
      const n = ++id;
      const timer = setTimeout(() => {
        waiting.delete(n);
        j(new Error(method + " timed out"));
      }, 10000);
      waiting.set(n, (msg) => {
        clearTimeout(timer);
        msg.error ? j(new Error(msg.error.message)) : r(msg.result);
      });
      ws.send(JSON.stringify({ id: n, method, params }));
    });
  const evaluate = async (expression) => {
    const result = await send("Runtime.evaluate", {
      expression,
      returnByValue: true,
    });
    if (result.exceptionDetails) throw new Error("Browser evaluation failed");
    return result.result.value;
  };
  const button = (name, click = false) =>
    evaluate(
      "(()=>{const b=[...document.querySelectorAll('button')].find(b=>(b.getAttribute('aria-label')||b.textContent.replace('→','').trim())===" +
        JSON.stringify(name) +
        ");if(!b||b.disabled||!b.getClientRects().length)return false;" +
        (click ? "b.click();" : "") +
        "return true;})()",
    );
  const click = (name) => until(() => button(name, true), "click " + name);
  const hasText = (value) =>
    evaluate("document.body.innerText.includes(" + JSON.stringify(value) + ")");
  const projectClick = (name) =>
    until(
      () =>
        evaluate(
          "(()=>{const b=[...document.querySelectorAll('[role=button]')].find(b=>b.getAttribute('aria-label')?.includes(" +
            JSON.stringify(name) +
            ")&&b.getClientRects().length);if(!b)return false;b.click();return true;})()",
        ),
      "project " + name,
    );
  await send("Page.navigate", { url });
  await click("开启平台");
  await projectClick("IRIS 头环");
  await click("执行与结果");
  await until(() => button("停止执行"), "own active invocation");
  await send("Page.reload", { ignoreCache: true });
  await until(
    () => button("停止执行"),
    "own active invocation after real browser reload",
  );
  await click("切换项目");
  await projectClick("T24-B");
  await click("执行与结果");
  await until(
    () => hasText("当前有功能正在运行，请稍后再试。"),
    "foreign project occupied",
  );
  assert.equal(await button("停止执行"), false);
  await click("切换项目");
  await projectClick("IRIS 头环");
  await click("执行与结果");
  await click("停止执行");
  await until(() => active.stopping, "cancel exact invocation");
  assert.deepEqual(writes, [
    "/api/settings/ai/invocations/t24-browser-active/cancel",
  ]);
  passed = true;
  console.log(
    "PASS: real Chromium reload, cross-project occupancy, exact cancellation, no additional generation",
  );
} finally {
  ws?.close();
  if (child) {
    child.kill();
    await delay(600);
  }
  server.closeAllConnections();
  server.close();
  await rm(profile, {
    recursive: true,
    force: true,
    maxRetries: 5,
    retryDelay: 300,
  }).catch(() => {});
  if (junit) {
    await mkdir(dirname(resolve(junit)), { recursive: true });
    await writeFile(
      junit,
      '<testsuite tests="1" failures="' +
        (passed ? 0 : 1) +
        '"><testcase classname="scripts/t24_browser_smoke.mjs" name="reload_switch_and_cancel">' +
        (passed ? "" : '<failure message="browser smoke failed"/>') +
        "</testcase></testsuite>\n",
      "utf8",
    );
  }
}
