import { Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { getMeasurements } from "../api/client";
import type { Measurement } from "../api/types";
import { describeError, type DisplayError } from "../lib/errors";
import { idxKey, idxLabel } from "../state/idx";
import { sampleList, type SampleState, type TaskState } from "../state/store";
import { FailureList } from "./FailureList";
import { useReportChat } from "../hooks/useReportChat";
import { ReportDiscussion } from "./ReportDiscussion";
import { SampleConsole } from "./SampleConsole";
import { BayHead } from "./BayHead";
import { SampleList } from "./SampleList";
import { TaskSummary } from "./TaskSummary";

type SampleFilter = "all" | "vuln" | "safe" | "running" | "failed";

const FILTER_OPTIONS: ReadonlyArray<{ key: SampleFilter; label: string }> = [
  { key: "all", label: "全部" },
  { key: "vuln", label: "有漏洞" },
  { key: "safe", label: "无漏洞" },
  { key: "running", label: "分析中" },
  { key: "failed", label: "失败" },
];

function matchesFilter(sample: SampleState, filter: SampleFilter, query: string): boolean {
  if (filter === "vuln" && sample.prediction !== 1) {
    return false;
  }
  if (filter === "safe" && sample.prediction !== 0) {
    return false;
  }
  if (filter === "running" && sample.status !== "running") {
    return false;
  }
  if (filter === "failed" && sample.status !== "failed") {
    return false;
  }
  const trimmed = query.trim().toLowerCase();
  if (trimmed.length > 0) {
    return (
      String(sample.idx).toLowerCase().includes(trimmed) ||
      idxLabel(sample.idx).toLowerCase().includes(trimmed)
    );
  }
  return true;
}

interface Props {
  state: TaskState;
  loading: boolean;
  loadError: DisplayError | null;
  downloadError: DisplayError | null;
  onReload: () => void;
  onDownload: () => void;
  onClearDownloadError: () => void;
  input: ReactNode;
  wide: boolean;
}

export function ResultPanel({
  state,
  loading,
  loadError,
  downloadError,
  onReload,
  onDownload,
  onClearDownloadError,
  input,
  wide,
}: Props) {
  const samples = sampleList(state);
  const firstKey = state.order[0] ?? null;
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [filter, setFilter] = useState<SampleFilter>("all");
  const [query, setQuery] = useState("");

  // 按需请求实验测量，避免未授权的自动请求干扰基础事件流
  const [telemetryOpen, setTelemetryOpen] = useState(false);
  const [measurements, setMeasurements] = useState<Measurement[] | null>(null);
  const [measurementsLoading, setMeasurementsLoading] = useState(false);
  const [measurementsError, setMeasurementsError] = useState<DisplayError | null>(null);
  const telemetryReqId = useRef(0);

  useEffect(() => {
    if (selectedKey === null || state.samples[selectedKey] === undefined) {
      setSelectedKey(firstKey);
    }
  }, [firstKey, selectedKey, state.samples]);

  // 切换任务时重置筛选与遥测面板状态
  useEffect(() => {
    telemetryReqId.current += 1;
    setSelectedKey(null);
    setFilter("all");
    setQuery("");
    setTelemetryOpen(false);
    setMeasurements(null);
    setMeasurementsError(null);
    setMeasurementsLoading(false);
  }, [state.taskId]);

  const loadTelemetry = useCallback(async (taskId: string) => {
    telemetryReqId.current += 1;
    const reqId = telemetryReqId.current;
    setMeasurementsLoading(true);
    setMeasurementsError(null);
    try {
      const items = await getMeasurements(taskId);
      if (telemetryReqId.current === reqId) {
        setMeasurements(items);
      }
    } catch (err) {
      if (telemetryReqId.current === reqId) {
        setMeasurementsError(describeError(err));
      }
    } finally {
      if (telemetryReqId.current === reqId) {
        setMeasurementsLoading(false);
      }
    }
  }, []);

  const toggleTelemetry = useCallback(() => {
    setTelemetryOpen((prev) => {
      const next = !prev;
      if (next && measurements === null && state.taskId !== null) {
        void loadTelemetry(state.taskId);
      }
      return next;
    });
  }, [loadTelemetry, measurements, state.taskId]);

  const refreshTelemetry = useCallback(() => {
    if (state.taskId !== null) {
      void loadTelemetry(state.taskId);
    }
  }, [loadTelemetry, state.taskId]);

  const measurementsByKey = useMemo(() => {
    const map = new Map<string, Measurement>();
    for (const item of measurements ?? []) {
      map.set(idxKey(item.idx), item);
    }
    return map;
  }, [measurements]);

  const filteredSamples = useMemo(
    () => samples.filter((s) => matchesFilter(s, filter, query)),
    [samples, filter, query],
  );

  const selected = selectedKey === null ? undefined : state.samples[selectedKey];
  const chat = useReportChat(state.taskId, selected?.idx);
  return (
    <main className="console-main">
      {wide && samples.length > 0 && (
        <label className="compact-selector">
          当前样本
          <select value={selectedKey ?? ""} onChange={(e) => setSelectedKey(e.target.value)}>
            {samples.map((s) => (
              <option key={idxKey(s.idx)} value={idxKey(s.idx)}>
                {idxLabel(s.idx)}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className={wide ? "bays bays--wide" : "bays"}>
        <section className="bay input-bay" hidden={wide}>
          <BayHead n="01" title="检测输入" label="INPUT CONSOLE" />
          <div className="input-scroll">
            {samples.length > 0 && (
              <div className="directory">
                {samples.length > 1 && (
                  <div className="sample-filter">
                    <div className="relative">
                      <Search
                        size={13}
                        className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 muted"
                        aria-hidden="true"
                      />
                      <input
                        type="search"
                        value={query}
                        onChange={(event) => setQuery(event.target.value)}
                        placeholder="按 idx 搜索样本…"
                        aria-label="按 idx 搜索样本"
                        style={{ paddingLeft: "28px", minHeight: "32px", fontSize: "12px" }}
                      />
                    </div>
                    <div className="sample-filter__pills">
                      {FILTER_OPTIONS.map((item) => (
                        <button
                          key={item.key}
                          type="button"
                          className={`filter-pill ${filter === item.key ? "is-active" : ""}`}
                          aria-pressed={filter === item.key}
                          onClick={() => setFilter(item.key)}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                <SampleList
                  state={state}
                  samplesOverride={samples.length > 1 ? filteredSamples : undefined}
                  selectedKey={selectedKey}
                  onSelect={setSelectedKey}
                />
              </div>
            )}
            {input}
          </div>
        </section>
        <SampleConsole
          key={JSON.stringify([state.taskId, selectedKey])}
          taskId={state.taskId}
          mode={state.mode}
          sample={selected}
          discussion={
            selected?.prediction != null && <ReportDiscussion chat={chat} idx={selected.idx} />
          }
          measurement={selectedKey ? measurementsByKey.get(selectedKey) : undefined}
          failures={
            <FailureList
              failures={state.failures}
              taskError={state.taskError}
              onSelect={(f) => setSelectedKey(idxKey(f.idx))}
            />
          }
        />
      </div>
      {state.taskId !== null && (
        <section className="service-panel">
          <TaskSummary
            state={state}
            loading={loading}
            loadError={loadError}
            downloadError={downloadError}
            onReload={onReload}
            onDownload={onDownload}
            onClearDownloadError={onClearDownloadError}
            telemetryOpen={telemetryOpen}
            measurements={measurements}
            measurementsLoading={measurementsLoading}
            measurementsError={measurementsError}
            onToggleTelemetry={toggleTelemetry}
            onRefreshTelemetry={refreshTelemetry}
          />
        </section>
      )}
    </main>
  );
}
