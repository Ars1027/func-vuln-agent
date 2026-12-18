import { useEffect, useState } from "react";

const TICK_MS = 200;

/**
 * 任务运行计时。
 *
 * 运行中定时刷新，结束后优先使用服务端记录的终点，
 * 因此已完成任务的耗时文本是稳定的（不会因为重新渲染而跳动）。
 */
export function useElapsed(
  startedAtMs: number | null,
  active: boolean,
  finishedAtMs: number | null = null,
): number | null {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    // 状态切换时对齐一次读数，保证结束时拿到准确的终点。
    setNow(Date.now());
    if (!active || finishedAtMs !== null) {
      return;
    }
    const id = window.setInterval(() => setNow(Date.now()), TICK_MS);
    return () => window.clearInterval(id);
  }, [active, finishedAtMs]);

  if (startedAtMs === null) {
    return null;
  }
  return Math.max(0, (finishedAtMs ?? now) - startedAtMs);
}

/** 把毫秒格式化成便于扫读的耗时文本。 */
export function formatDuration(ms: number): string {
  if (ms < 1000) {
    return `${ms} 毫秒`;
  }
  const seconds = ms / 1000;
  if (seconds < 60) {
    return `${seconds.toFixed(1)} 秒`;
  }
  const roundedSeconds = Math.round(seconds);
  const minutes = Math.floor(roundedSeconds / 60);
  const rest = roundedSeconds % 60;
  return `${minutes} 分 ${rest} 秒`;
}
