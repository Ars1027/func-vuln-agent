import { FileText } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Measurement, Mode } from "../api/types";
import type { SampleState } from "../state/store";
import { BayHead } from "./BayHead";
import { EvidenceList } from "./EvidenceList";
import { ReportDiscussion } from "./ReportDiscussion";
import { SampleDetail } from "./SampleDetail";
import { StandbyScope } from "./StandbyScope";
import { TraceList } from "./TraceList";

interface Props {
  taskId: string | null;
  sample?: SampleState;
  mode: Mode | null;
  measurement?: Measurement;
  failures: ReactNode;
}

export function SampleConsole({ taskId, sample, mode, measurement, failures }: Props) {
  const [view, setView] = useState<"evidence" | "trace">("evidence");
  const [inspection, setInspection] = useState<{
    openIds: Set<string>;
    active: string | null;
  } | null>(null);
  const [jump, setJump] = useState<{ id: string } | null>(null);
  const [origin, setOrigin] = useState<{ id: string; button: HTMLButtonElement } | null>(null);
  const monitor = useRef<HTMLDivElement>(null);
  const evidence = sample?.analysis.evidence ?? [];
  const initialId = evidence.find((item) => item.kind === "code")?.id ?? evidence[0]?.id ?? null;
  const openIds = inspection?.openIds ?? new Set(initialId ? [initialId] : []);
  const selected = inspection ? inspection.active : initialId;
  function changeEvidence(id: string, toggle: boolean) {
    setInspection((previous) => {
      const next = new Set(previous?.openIds ?? (initialId ? [initialId] : []));
      if (toggle && next.delete(id)) {
        const active = previous ? previous.active : initialId;
        return { openIds: next, active: active === id ? null : active };
      }
      next.add(id);
      return { openIds: next, active: id };
    });
  }
  function locate(id: string, trigger?: HTMLButtonElement) {
    setOrigin(trigger ? { id, button: trigger } : null);
    setView("evidence");
    changeEvidence(id, false);
    setJump({ id });
  }
  useLayoutEffect(() => {
    if (!jump) return;
    const target = Array.from(
      monitor.current?.querySelectorAll<HTMLElement>("[data-evidence-id]") ?? [],
    ).find((el) => el.dataset.evidenceId === jump.id);
    if (!target) return;
    target.querySelector("button")?.focus({ preventScroll: true });
    target.scrollIntoView?.({
      block: window.matchMedia?.("(max-width:950px)").matches ? "start" : "nearest",
    });
    setJump(null);
  }, [jump, evidence]);
  const hasTask = taskId !== null;
  const trace = sample?.analysis.trace ?? [];
  return (
    <>
      <section className="bay monitor">
        <BayHead n="02" title="证据监视器" label="EVIDENCE MONITOR" />
        <div className="screen-toolbar">
          <span>
            <i /> SOURCE FEED
          </span>
          <b>{String(evidence.length).padStart(2, "0")} 项证据</b>
        </div>
        <div
          className={hasTask ? "monitor-screen active-screen" : "monitor-screen standby"}
          ref={monitor}
        >
          {!hasTask ? (
            <div className="standby-center">
              <StandbyScope />
              <small>MONITOR &nbsp;/&nbsp; STANDBY</small>
              <h3>等待检测输入</h3>
              <p>提交函数或 JSONL 文件，查看源码证据。</p>
            </div>
          ) : view === "trace" ? (
            <TraceList
              trace={trace}
              selectedEvidenceId={selected}
              onSelectEvidence={(id) => locate(id)}
            />
          ) : (
            <EvidenceList
              evidence={evidence}
              referencedIds={new Set(sample?.analysis.conditions.flatMap((c) => c.evidence_ids))}
              selectedId={selected}
              openIds={openIds}
              returnId={origin?.id}
              onToggle={(id) => {
                changeEvidence(id, true);
                setJump(null);
              }}
              onReturn={
                origin
                  ? () => {
                      origin.button.focus({ preventScroll: true });
                      origin.button.scrollIntoView?.({ block: "center" });
                      setOrigin(null);
                    }
                  : undefined
              }
            />
          )}
        </div>
        <div className="screen-controls">
          <div className="view-switch" aria-label="监视器视图">
            <button
              aria-pressed={view === "evidence"}
              disabled={!hasTask}
              onClick={() => setView("evidence")}
            >
              源码证据
            </button>
            <button
              aria-pressed={view === "trace"}
              disabled={!hasTask}
              onClick={() => setView("trace")}
            >
              取证记录{trace.length > 0 && " · " + trace.length}
            </button>
          </div>
        </div>
      </section>
      <section className="bay report">
        <BayHead n="03" title="条件与判定" label="ASSESSMENT LOG" />
        <div className="report-body">
          {failures}
          {sample ? (
            <>
              <SampleDetail
                sample={sample}
                mode={mode}
                measurement={measurement}
                selectedEvidenceId={selected}
                onSelectEvidence={locate}
              />
              {sample.prediction != null && taskId && (
                <ReportDiscussion taskId={taskId} idx={sample.idx} />
              )}
            </>
          ) : (
            <div className="blank-log">
              <div className="log-label">
                <span>审计记录单</span>
                <b>FVA / 03</b>
              </div>
              <div className="log-mark">
                <FileText size={28} strokeWidth={1.2} />
              </div>
              <h3>{hasTask ? "等待样本事件" : "尚无判定记录"}</h3>
              <p>样本的成立条件、证据引用和最终判定将在此归档。</p>
              <div className="log-lines" aria-hidden="true" />
            </div>
          )}
        </div>
        <div className="bay-foot">
          REPORT REGISTER <span>{sample ? "当前样本" : "等待样本"}</span>
        </div>
      </section>
    </>
  );
}
