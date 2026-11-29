import { Fragment, useState, type ReactNode } from "react";

import { AiGlobalSwitch } from "./AiGlobalSwitch";
import { PROTOTYPE_BRAND } from "./V020PrototypeBrand";
import { PrototypeBrandGlyph } from "./V020PrototypeBrandGlyph";
import {
  REGRESSION_OVERVIEW_EXPAND_EVENT,
  sections,
  type SectionKey,
} from "./V020PrototypeShared";

const SIDEBAR_STORAGE_KEY = "iris-test-sidebar-collapsed";

function readStoredSidebarState() {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeSidebarState(collapsed: boolean) {
  try {
    window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(collapsed));
    return true;
  } catch {
    return false;
  }
}

function initialSidebarState() {
  const saved = readStoredSidebarState();
  if (saved !== null) return saved === "true";
  return window.matchMedia?.("(max-width: 1180px)").matches ?? false;
}

const resultNavigation = [
  {
    key: "execution",
    label: "执行结果",
    target: "v030-execution-results",
  },
  {
    key: "report",
    label: "最终报告生成",
    target: "v030-final-report-generation",
  },
  {
    key: "regression-overview",
    label: "回归总览",
    target: "v030-regression-overview",
  },
  {
    key: "regression-cases",
    label: "回归用例",
    target: "v030-regression-cases",
  },
] as const;

type ResultNavigationKey = (typeof resultNavigation)[number]["key"];

function NavigationIcon({ section }: { section: SectionKey }) {
  const paths: Record<SectionKey, ReactNode> = {
    overview: (
      <>
        <rect x="3" y="3" width="7" height="7" rx="1" />
        <rect x="14" y="3" width="7" height="7" rx="1" />
        <rect x="3" y="14" width="7" height="7" rx="1" />
        <rect x="14" y="14" width="7" height="7" rx="1" />
      </>
    ),
    cases: (
      <>
        <path d="M7 5h14M7 12h14M7 19h14" />
        <path d="M3 5h.01M3 12h.01M3 19h.01" />
      </>
    ),
    data: (
      <>
        <ellipse cx="12" cy="5" rx="8" ry="3" />
        <path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5" />
        <path d="M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7" />
      </>
    ),
    groups: (
      <>
        <circle cx="9" cy="8" r="3" />
        <circle cx="17" cy="9" r="2" />
        <path d="M3 20c.5-4 2.5-6 6-6s5.5 2 6 6M15 15c3 0 5 1.7 6 5" />
      </>
    ),
    results: (
      <>
        <path d="m5 3 14 9-14 9Z" />
        <path d="M9 9v6l5-3Z" />
      </>
    ),
  };

  return (
    <svg className="prototype-nav-icon" aria-hidden="true" viewBox="0 0 24 24">
      {paths[section]}
    </svg>
  );
}

export function PrototypeWorkspaceShell({
  section,
  onSectionChange,
  onOpenProjects,
  onOpenHome,
  projectName,
  versionLabel,
  children,
}: {
  section: SectionKey;
  onSectionChange: (section: SectionKey) => void;
  onOpenProjects: () => void;
  onOpenHome: () => void;
  projectName?: string;
  versionLabel?: string;
  children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(initialSidebarState);
  const [activeResultNavigation, setActiveResultNavigation] =
    useState<ResultNavigationKey>("execution");
  const toggleSidebar = () => {
    setCollapsed((current) => {
      const next = !current;
      storeSidebarState(next);
      return next;
    });
  };
  const navigateResultSection = (item: (typeof resultNavigation)[number]) => {
    setActiveResultNavigation(item.key);
    if (item.key === "regression-overview") {
      window.dispatchEvent(new Event(REGRESSION_OVERVIEW_EXPAND_EVENT));
    }
    const target =
      document.getElementById(item.target) ??
      (item.key.startsWith("regression-")
        ? document.getElementById("v030-regression-area")
        : null);
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  // 侧边栏和顶栏显示当前真正打开的项目与版本，未打开时给出明确占位。
  const currentProject = projectName ?? "未打开项目";
  const currentVersion = versionLabel ?? "未选择版本";
  const projectInitials = currentProject.slice(0, 2).toUpperCase();

  return (
    <div
      className={`prototype-shell prototype-shell--sidebar${
        collapsed ? " prototype-shell--collapsed" : ""
      }`}
      data-testid="prototype-workspace-shell"
    >
      <aside aria-label="项目导航">
        <div
          className="prototype-sidebar-brand"
          aria-label={PROTOTYPE_BRAND.name}
        >
          <PrototypeBrandGlyph
            className="prototype-sidebar-brand-glyph"
            testId="prototype-sidebar-brand-glyph"
          />
          <span className="prototype-sidebar-brand-copy">
            <strong>{PROTOTYPE_BRAND.shortName}</strong>
            <small>HARDWARE TEST WORKSPACE</small>
          </span>
        </div>
        <button
          className="prototype-sidebar-toggle"
          type="button"
          aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"}
          title={collapsed ? "展开侧边栏" : "收起侧边栏"}
          onClick={toggleSidebar}
        >
          <span aria-hidden="true">{collapsed ? "›" : "‹"}</span>
        </button>
        <div className="prototype-sidebar-project">
          <span className="prototype-project-avatar">{projectInitials}</span>
          <span className="prototype-sidebar-project-copy">
            <strong>{currentProject}</strong>
            <small>{currentVersion}</small>
          </span>
        </div>
        <nav className="prototype-sidebar-navigation" aria-label="工作区导航">
          <span className="prototype-sidebar-label">项目导航</span>
          {sections.map((item) => (
            <Fragment key={item.key}>
              <button
                aria-label={item.label}
                className={section === item.key ? "prototype-nav-active" : ""}
                title={collapsed ? item.label : undefined}
                onClick={() => onSectionChange(item.key)}
              >
                <NavigationIcon section={item.key} />
                <span className="prototype-nav-text">{item.label}</span>
              </button>
              {item.key === "results" && section === "results" && (
                <div
                  className="prototype-sidebar-results-navigation"
                  role="group"
                  aria-label="执行与结果导航"
                  hidden={collapsed}
                >
                  {resultNavigation.map((subItem) => (
                    <button
                      key={subItem.key}
                      type="button"
                      aria-label={subItem.label}
                      aria-current={
                        activeResultNavigation === subItem.key
                          ? "location"
                          : undefined
                      }
                      title={collapsed ? subItem.label : undefined}
                      onClick={() => navigateResultSection(subItem)}
                    >
                      <span className="prototype-sidebar-subnav-label">
                        {subItem.label}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </Fragment>
          ))}
          <div className="prototype-sidebar-exit">
            <button
              aria-label="切换项目"
              className="prototype-back"
              title={collapsed ? "切换项目" : undefined}
              onClick={onOpenProjects}
            >
              <span className="prototype-nav-symbol" aria-hidden="true">
                ↔
              </span>
              <span className="prototype-nav-text">切换项目</span>
            </button>
            <button
              aria-label="返回首页"
              className="prototype-back"
              title={collapsed ? "返回首页" : undefined}
              onClick={onOpenHome}
            >
              <span className="prototype-nav-symbol" aria-hidden="true">
                ⌂
              </span>
              <span className="prototype-nav-text">返回首页</span>
            </button>
          </div>
        </nav>
      </aside>
      <main>
        <div className="prototype-topline">
          <span>
            工作空间&nbsp;&nbsp;/&nbsp;&nbsp;{currentProject}
            &nbsp;&nbsp;/&nbsp;&nbsp;{currentVersion}
          </span>
          <AiGlobalSwitch />
          <span className="prototype-workspace-status">本地工作区</span>
        </div>
        {children}
      </main>
    </div>
  );
}
