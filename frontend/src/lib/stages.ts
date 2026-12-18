import type { AgentStage, AgentStep } from "../api/types";

export interface StageMeta {
  key: AgentStage;
  code: string;
  label: string;
}

export const STAGES: readonly StageMeta[] = [
  { key: "prep", code: "PREP", label: "快照准备" },
  { key: "locate", code: "LOCATE", label: "定位函数" },
  { key: "reason", code: "REASON", label: "模型推理" },
  { key: "recall", code: "RECALL", label: "历史检索" },
  { key: "probe", code: "PROBE", label: "代码取证" },
  { key: "assess", code: "ASSESS", label: "条件判定" },
  { key: "verdict", code: "VERDICT", label: "裁决" },
];

const STAGE_MAP: Record<AgentStage, StageMeta> = {
  prep: STAGES[0],
  locate: STAGES[1],
  reason: STAGES[2],
  recall: STAGES[3],
  probe: STAGES[4],
  assess: STAGES[5],
  verdict: STAGES[6],
};

export function stageMeta(stage: AgentStage): StageMeta {
  return STAGE_MAP[stage];
}

function truncateText(text: string, maxLen: number): string {
  if (text.length <= maxLen) {
    return text;
  }
  return `${text.slice(0, maxLen)}…`;
}

function strArg(args: Record<string, unknown>, key: string): string | null {
  const val = args[key];
  return typeof val === "string" && val.trim().length > 0 ? val.trim() : null;
}

function numArg(args: Record<string, unknown>, key: string): number | null {
  const val = args[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

/** 将运行步骤格式化为飞行剖面读数窗的可读描述。 */
export function describeStep(step: AgentStep): string {
  const args = step.arguments ?? {};
  switch (step.tool) {
    case "read_file": {
      const path = strArg(args, "path");
      const start = numArg(args, "start_line");
      const end = numArg(args, "end_line");
      if (path && start !== null && end !== null) {
        return `read_file ${path}:${start}-${end}`;
      }
      return path ? `read_file ${path}` : "read_file";
    }
    case "search_code": {
      const query = strArg(args, "query");
      return query ? `search_code "${truncateText(query, 48)}"` : "search_code";
    }
    case "find_symbol": {
      const symbol = strArg(args, "symbol");
      return symbol ? `find_symbol ${symbol}` : "find_symbol";
    }
    case "search_cases": {
      const query = strArg(args, "query");
      return query ? `search_cases "${truncateText(query, 48)}"` : "search_cases";
    }
    case "locate_function":
      return "定位目标函数";
    case "update_conditions":
      return "更新漏洞条件";
    case "finish":
      return "提交裁决";
    default:
      break;
  }

  switch (step.stage) {
    case "prep":
      return "准备指定版本快照";
    case "locate":
      return "定位目标函数";
    case "reason":
      return step.max_model_calls > 0
        ? `第 ${step.model_call} / ${step.max_model_calls} 轮模型推理`
        : `第 ${step.model_call} 轮模型推理`;
    case "assess":
      return "更新漏洞条件";
    case "verdict":
      return "提交裁决";
    default:
      return step.tool ?? STAGE_MAP[step.stage].label;
  }
}

/** 格式化相对起点的 T+ 秒数或 mm:ss。 */
export function formatTPlus(startedAt: string | null, atMs: number): string {
  if (!startedAt) {
    return "T+00:00";
  }
  const startMs = Date.parse(startedAt);
  if (!Number.isFinite(startMs)) {
    return "T+00:00";
  }
  const totalSec = Math.max(0, Math.round((atMs - startMs) / 1000));
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `T+${String(min).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

export function formatShortTPlus(startedAt: string | null, stepTimestamp: string): string {
  if (!startedAt) {
    return "T+0s";
  }
  const startMs = Date.parse(startedAt);
  const stepMs = Date.parse(stepTimestamp);
  if (!Number.isFinite(startMs) || !Number.isFinite(stepMs)) {
    return "T+0s";
  }
  const sec = Math.max(0, Math.round((stepMs - startMs) / 1000));
  return `T+${sec}s`;
}
