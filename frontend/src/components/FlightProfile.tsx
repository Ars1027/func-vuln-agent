import { ChevronDown, ChevronUp } from "lucide-react";
import { useEffect, useState } from "react";

import type { StepRecord } from "../api/types";
import { useChangeFlash } from "../hooks/useChangeFlash";
import {
  describeStep,
  formatShortTPlus,
  formatTPlus,
  STAGES,
  stageMeta,
} from "../lib/stages";
import { idxKey, idxLabel } from "../state/idx";
import type { SampleState } from "../state/store";

const COLLAPSED_KEY = "fva.flightProfile.collapsed";
const BUDGET_SEGMENTS = 12;

interface Props {
  hasTask: boolean;
  sample?: SampleState;
}

function loadCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function StageLamp({ count }: { count: number }) {
  // 计数也能捕获同一帧内已结束的步骤，不延迟下一步读数。
  const recent = useChangeFlash(count, 450);
  return <span className={recent ? "fp-lamp is-recent" : "fp-lamp"} aria-hidden="true" />;
}

function BudgetMeter({
  label,
  used,
  max,
}: {
  label: string;
  used: number;
  max: number;
}) {
  const ratio = max > 0 ? used / max : 0;
  const tone = ratio >= 0.9 ? "is-danger" : ratio >= 0.75 ? "is-warn" : "is-normal";
  const litCount =
    max > 0 ? Math.min(BUDGET_SEGMENTS, Math.round((used / max) * BUDGET_SEGMENTS)) : 0;

  return (
    <div className="fp-budget">
      <div className="fp-budget__meta mono tabular-nums">
        <span>{label}</span>
        <b>{max > 0 ? `${used}/${max}` : `${used}/—`}</b>
      </div>
      <div className={`fp-budget__bar ${tone}`} aria-hidden="true">
        {Array.from({ length: BUDGET_SEGMENTS }, (_, idx) => (
          <span
            key={idx}
            className={idx < litCount ? "fp-budget__seg is-lit" : "fp-budget__seg"}
          />
        ))}
      </div>
    </div>
  );
}

function buildTickerLabel(startedAt: string | null, step: StepRecord): string {
  const tPlus = formatShortTPlus(startedAt, step.timestamp);
  const code = stageMeta(step.stage).code;
  const detail = step.tool ?? stageMeta(step.stage).label;
  return `${tPlus} · ${code} · ${detail}`;
}

/** 过程可视化飞行剖面：8 段工位轨、当前动作读数窗、预算仪表与最近步骤电报条。 */
export function FlightProfile({ hasTask, sample }: Props) {
  const [collapsed, setCollapsed] = useState<boolean>(loadCollapsed);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  const progress = sample?.progress;
  const isRunning = sample?.status === "running";
  const startedAt = progress?.started_at ?? null;
  const lastStep = progress?.last_step ?? null;

  useEffect(() => {
    if (!isRunning || !startedAt) {
      return;
    }
    setNowMs(Date.now());
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [isRunning, startedAt]);

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        // 忽略存储限制
      }
      return next;
    });
  };

  const terminalStatus = sample?.status === "failed" ? "fail" : "done";
  const terminalCode = terminalStatus === "fail" ? "FAIL" : "DONE";
  const terminalLabel = terminalStatus === "fail" ? "失败" : "完成";
  const isTerminal = sample?.status === "completed" || sample?.status === "failed";
  const currentStageKey = isTerminal ? terminalStatus : lastStep?.stage ?? null;

  const endMs =
    !isRunning && lastStep?.timestamp
      ? Date.parse(lastStep.timestamp) || nowMs
      : nowMs;
  const tPlusDisplay = formatTPlus(startedAt, endMs);

  let readoutCode = "STANDBY";
  let readoutLabel = "系统待命";
  let readoutDesc = "提交函数或 JSONL 任务后启动遥测。";

  if (hasTask) {
    if (!sample || (!lastStep && sample.status === "running")) {
      readoutCode = "WAIT";
      readoutLabel = "等待遥测";
      readoutDesc = "样本已调度，等待首个阶段信号…";
    } else if (sample.status === "completed") {
      readoutCode = "DONE";
      readoutLabel = "分析完成";
      readoutDesc =
        sample.prediction === 1 ? "判定结果：有漏洞 (1)" : "判定结果：无漏洞 (0)";
    } else if (sample.status === "failed") {
      readoutCode = "FAIL";
      readoutLabel = "运行失败";
      readoutDesc = sample.failure?.message ?? "分析未完成";
    } else if (lastStep) {
      const meta = stageMeta(lastStep.stage);
      readoutCode = meta.code;
      readoutLabel = meta.label;
      readoutDesc = describeStep(lastStep);
    }
  }

  const recentSteps = progress?.recent_steps ?? [];

  return (
    <section className="flight-profile" aria-label="飞行剖面">
      <header className="fp-head">
        <div className="fp-head__title">
          <span className="engraving">FLIGHT PROFILE</span>
          <h2>飞行剖面</h2>
          <span className="fp-sample-tag mono">
            {hasTask && sample ? `样本 ${idxLabel(sample.idx)}` : "STANDBY"}
          </span>
        </div>
        <button
          type="button"
          className="icon-btn fp-toggle"
          aria-expanded={!collapsed}
          onClick={toggleCollapsed}
        >
          {collapsed ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronUp size={14} aria-hidden="true" />}
          {collapsed ? "展开剖面" : "收起剖面"}
        </button>
      </header>

      {!collapsed && (
        <div className="fp-body">
          <div className="fp-grid">
            <ol className="fp-rail" aria-label="分析阶段">
              {STAGES.map((stage) => {
                const count = progress?.stage_counts[stage.key] ?? 0;
                const isCurrent = currentStageKey === stage.key;
                const isVisited = count > 0;
                const classes = [
                  "fp-station",
                  isCurrent ? "is-current" : "",
                  isVisited ? "is-visited" : "",
                ]
                  .filter(Boolean)
                  .join(" ");

                return (
                  <li
                    key={stage.key}
                    className={classes}
                    aria-current={isCurrent ? "step" : undefined}
                  >
                    <StageLamp key={sample ? idxKey(sample.idx) : "idle"} count={count} />
                    <span className="fp-code mono">{stage.code}</span>
                    <span className="fp-label">{stage.label}</span>
                    {count > 1 && <span className="fp-count mono">×{count}</span>}
                  </li>
                );
              })}

              <li
                className={[
                  "fp-station",
                  "fp-station--terminal",
                  terminalStatus === "fail" ? "is-fail" : "is-done",
                  isTerminal ? "is-current is-visited" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                aria-current={isTerminal ? "step" : undefined}
              >
                <span className="fp-lamp" aria-hidden="true" />
                <span className="fp-code mono">{terminalCode}</span>
                <span className="fp-label">{terminalLabel}</span>
              </li>
            </ol>

            <div className="fp-readout active-screen" aria-live="polite">
              <div className="fp-readout__top">
                <span className="fp-readout__code mono">{readoutCode}</span>
                <span className="fp-readout__label">{readoutLabel}</span>
                <span className="fp-readout__time mono tabular-nums">
                  {hasTask ? tPlusDisplay : "T+00:00"}
                </span>
              </div>
              <div className="fp-readout__desc mono">{readoutDesc}</div>
            </div>

            <div className="fp-budgets">
              <BudgetMeter
                label="MODEL"
                used={lastStep?.model_call ?? progress?.model_calls ?? 0}
                max={lastStep?.max_model_calls ?? 0}
              />
              <BudgetMeter
                label="TOOL"
                used={lastStep?.tool_calls ?? 0}
                max={lastStep?.max_tool_calls ?? 0}
              />
            </div>
          </div>

          <div className="fp-ticker mono" aria-label="最近步骤电报">
            <span className="fp-ticker__prefix">TELEMETRY LOG</span>
            {recentSteps.length > 0 ? (
              <div className="fp-ticker__items">
                {recentSteps.map((step, index) => (
                  <span key={`${step.timestamp}-${index}`} className="fp-ticker__item">
                    {index > 0 && <i aria-hidden="true"> // </i>}
                    {buildTickerLabel(startedAt, step)}
                  </span>
                ))}
              </div>
            ) : (
              <span className="fp-ticker__empty">
                {hasTask ? "等待采样节点…" : "STANDBY // NO ACTIVE TELEMETRY"}
              </span>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
