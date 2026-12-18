import { Database } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import type { Idx } from "../api/types";
import { useChangeFlash } from "../hooks/useChangeFlash";
import {
  formatCompact,
  formatFull,
  hitRate,
  totalTokens,
  uncachedTokens,
} from "../lib/tokens";
import { idxLabel } from "../state/idx";
import type { SampleState, UsageSummary } from "../state/store";

interface Props {
  usage: UsageSummary;
  selectedSample?: SampleState;
}

const SEGMENTS = 20;

function formatTokValue(value: number | null, missingText: string): string {
  return value === null ? missingText : `${formatFull(value)} tok`;
}

function UsageRows({
  input,
  output,
  cache,
  modelCalls,
}: {
  input: number | null;
  output: number | null;
  cache: number | null;
  modelCalls: number;
}) {
  const rate = hitRate(input, cache);
  const uncached = uncachedTokens(input, cache);
  const hasCalls = modelCalls > 0;
  const cacheMissingText = hasCalls ? "缓存未上报" : "0 tok";
  const inputMissingText = hasCalls ? "缺失" : "0 tok";

  return (
    <dl className="token-panel__rows">
      <div>
        <dt>缓存命中</dt>
        <dd className="mono tabular-nums">
          {!hasCalls ? "—" : rate === null ? "缓存未上报" : `${rate}%`}
        </dd>
      </div>
      <div>
        <dt>未缓存输入</dt>
        <dd className="mono tabular-nums">
          {!hasCalls
            ? "0 tok"
            : uncached !== null
              ? `${formatFull(uncached)} tok`
              : input !== null && cache === null
                ? `${formatFull(input)} tok`
                : inputMissingText}
        </dd>
      </div>
      <div>
        <dt>缓存读取</dt>
        <dd className="mono tabular-nums">{formatTokValue(cache, cacheMissingText)}</dd>
      </div>
      <div>
        <dt>输出</dt>
        <dd className="mono tabular-nums">{formatTokValue(output, inputMissingText)}</dd>
      </div>
      <div>
        <dt>模型调用</dt>
        <dd className="mono tabular-nums">{modelCalls} 次</dd>
      </div>
    </dl>
  );
}

function formatSummaryLabel(usage: UsageSummary): string {
  if (usage.model_calls === 0) {
    return "0 TOK";
  }
  const total = totalTokens(usage.input_tokens, usage.output_tokens);
  if (total === null) {
    return "用量缺失";
  }
  const rate = hitRate(usage.input_tokens, usage.cache_read_tokens);
  if (rate === null) {
    return `${formatCompact(total)} TOK · 缓存未上报`;
  }
  return `${formatCompact(total)} TOK · 缓存命中 ${rate}%`;
}

function sampleTagText(idx: Idx): string {
  return idxLabel(idx);
}

/** 顶部任务条的实时 Token 消耗徽章与铆接明细面板。 */
export function TokenGauge({ usage, selectedSample }: Props) {
  const panelId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const leaveTimer = useRef<number | null>(null);

  const [hoverOpen, setHoverOpen] = useState(false);
  const [focusOpen, setFocusOpen] = useState(false);
  const [pinned, setPinned] = useState(false);

  const isOpen = pinned || hoverOpen || focusOpen;
  const flashKey = `${usage.model_calls}:${usage.input_tokens}:${usage.output_tokens}:${usage.cache_read_tokens}`;
  const flashing = useChangeFlash(flashKey);

  const clearLeaveTimer = () => {
    if (leaveTimer.current !== null) {
      window.clearTimeout(leaveTimer.current);
      leaveTimer.current = null;
    }
  };

  useEffect(() => () => clearLeaveTimer(), []);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const handlePointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setPinned(false);
        setHoverOpen(false);
        setFocusOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setPinned(false);
        setHoverOpen(false);
        setFocusOpen(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen]);

  const total = totalTokens(usage.input_tokens, usage.output_tokens);
  const rate = hitRate(usage.input_tokens, usage.cache_read_tokens);
  const hitSegments = rate === null ? 0 : Math.round((rate / 100) * SEGMENTS);

  return (
    <div
      ref={containerRef}
      className="token-gauge-wrap"
      onMouseEnter={() => {
        clearLeaveTimer();
        setHoverOpen(true);
      }}
      onMouseLeave={() => {
        clearLeaveTimer();
        leaveTimer.current = window.setTimeout(() => {
          setHoverOpen(false);
        }, 150);
      }}
      onFocus={() => setFocusOpen(true)}
      onBlur={(event) => {
        if (!containerRef.current?.contains(event.relatedTarget as Node | null)) {
          setFocusOpen(false);
        }
      }}
    >
      <button
        type="button"
        className={`token-gauge ${flashing ? "is-flashing" : ""} ${pinned ? "is-pinned" : ""}`}
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={() => {
          if (pinned) {
            setPinned(false);
            setHoverOpen(false);
            setFocusOpen(false);
          } else {
            setPinned(true);
          }
        }}
      >
        <Database size={12} aria-hidden="true" />
        <span className="mono tabular-nums">{formatSummaryLabel(usage)}</span>
      </button>

      {isOpen && (
        <div
          id={panelId}
          className="token-panel"
          role="region"
          aria-label="Token 用量详情"
        >
          <div className="token-panel__head">
            <span className="engraving">FUEL LOG / TOKEN 用量</span>
            <strong className="mono tabular-nums">
              {usage.model_calls === 0
                ? "0 tok"
                : total === null
                  ? "用量缺失"
                  : `${formatFull(total)} tok`}
            </strong>
          </div>

          <div
            className="token-bar"
            aria-label={rate === null ? "缓存命中率未上报" : `缓存命中率 ${rate}%`}
          >
            {Array.from({ length: SEGMENTS }, (_, index) => {
              const cls =
                rate === null
                  ? "is-unknown"
                  : index < hitSegments
                    ? "is-hit"
                    : "is-miss";
              return <span key={index} className={`token-bar__seg ${cls}`} />;
            })}
          </div>

          <UsageRows
            input={usage.input_tokens}
            output={usage.output_tokens}
            cache={usage.cache_read_tokens}
            modelCalls={usage.model_calls}
          />

          {selectedSample !== undefined && (
            <div className="token-panel__sample">
              <div className="token-panel__divider">
                <span>当前样本 #{sampleTagText(selectedSample.idx)}</span>
              </div>
              <UsageRows
                input={selectedSample.progress.input_tokens}
                output={selectedSample.progress.output_tokens}
                cache={selectedSample.progress.cache_read_tokens}
                modelCalls={selectedSample.progress.model_calls}
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
