// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createEmptyProgress, type SampleState } from "../state/store";
import { FlightProfile } from "./FlightProfile";

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function runningSample(): SampleState {
  return {
    idx: "s1",
    status: "running",
    analysis: { hypotheses: [], conditions: [], evidence: [], trace: [] },
    prediction: null,
    reason: null,
    failure: null,
    progress: {
      ...createEmptyProgress("s1"),
      started_at: "2026-01-01T00:00:00Z",
      stage_counts: { locate: 1, reason: 2, probe: 1 },
      last_step: {
        stage: "probe",
        tool: "read_file",
        arguments: { path: "src/a.c", start_line: 10, end_line: 30 },
        model_call: 2,
        max_model_calls: 16,
        tool_calls: 2,
        max_tool_calls: 32,
        timestamp: "2026-01-01T00:00:05Z",
      },
      recent_steps: [
        {
          stage: "locate",
          tool: "locate_function",
          arguments: {},
          model_call: 0,
          max_model_calls: 16,
          tool_calls: 1,
          max_tool_calls: 32,
          timestamp: "2026-01-01T00:00:01Z",
        },
        {
          stage: "probe",
          tool: "read_file",
          arguments: { path: "src/a.c", start_line: 10, end_line: 30 },
          model_call: 2,
          max_model_calls: 16,
          tool_calls: 2,
          max_tool_calls: 32,
          timestamp: "2026-01-01T00:00:05Z",
        },
      ],
    },
  };
}

describe("FlightProfile", () => {
  it("标出当前工位 aria-current、循环角标与读数窗", () => {
    render(<FlightProfile hasTask={true} sample={runningSample()} />);

    const rail = screen.getByRole("list", { name: "分析阶段" });
    const currentItem = rail.querySelector('[aria-current="step"]');
    expect(currentItem?.textContent).toContain("PROBE");
    expect(rail.textContent).toContain("×2");
    expect(screen.getByText("read_file src/a.c:10-30")).toBeTruthy();
    expect(screen.getByText("2/16")).toBeTruthy();
    expect(screen.getByText("2/32")).toBeTruthy();
  });

  it("同一帧跳过短阶段时保留提示，读数立即跟进，切换样本不重放", () => {
    vi.useFakeTimers();
    const sample = runningSample();
    const { container, rerender } = render(<FlightProfile hasTask sample={sample} />);
    const lamp = () => container.querySelector(".fp-lamp.is-recent");
    expect(lamp()).toBeNull();
    const next = {
      ...sample,
      progress: { ...sample.progress, stage_counts: { ...sample.progress.stage_counts, assess: 1 } },
    };
    rerender(<FlightProfile hasTask sample={next} />);
    expect(lamp()?.parentElement?.textContent).toContain("ASSESS");
    expect(container.querySelector('[aria-current="step"]')?.textContent).toContain("PROBE");
    act(() => vi.advanceTimersByTime(400));
    expect(lamp()).toBeTruthy();
    act(() => vi.advanceTimersByTime(60));
    expect(lamp()).toBeNull();
    rerender(<FlightProfile hasTask sample={{ ...sample, idx: "s2" }} />);
    expect(lamp()).toBeNull();
  });

  it("样本完成后高亮 DONE 终点工位", () => {
    const completed: SampleState = {
      ...runningSample(),
      status: "completed",
      prediction: 1,
    };
    completed.progress.last_step!.timestamp = "2026-01-01T00:04:37.850Z";
    render(<FlightProfile hasTask={true} sample={completed} />);
    expect(screen.getByText("T+04:38")).toBeTruthy();

    const rail = screen.getByRole("list", { name: "分析阶段" });
    const currentItem = rail.querySelector('[aria-current="step"]');
    expect(currentItem?.textContent).toContain("DONE");
    expect(screen.getByText("判定结果：有漏洞 (1)")).toBeTruthy();
  });
});
