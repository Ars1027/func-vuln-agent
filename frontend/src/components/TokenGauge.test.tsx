// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { createEmptyProgress, type SampleState } from "../state/store";
import { TokenGauge } from "./TokenGauge";

afterEach(cleanup);

function makeSample(): SampleState {
  return {
    idx: "1",
    status: "running",
    analysis: { hypotheses: [], conditions: [], evidence: [], trace: [] },
    prediction: null,
    reason: null,
    failure: null,
    progress: {
      ...createEmptyProgress("1"),
      input_tokens: 20_000,
      output_tokens: 3_100,
      cache_read_tokens: 18_000,
      model_calls: 4,
    },
  };
}

describe("TokenGauge", () => {
  it("展示紧凑总量与缓存命中率，点击展开明细并支持 Esc 关闭", () => {
    const sample = makeSample();
    render(
      <TokenGauge
        usage={{
          input_tokens: 20_000,
          output_tokens: 3_100,
          cache_read_tokens: 18_000,
          model_calls: 4,
        }}
        selectedSample={sample}
      />,
    );

    const btn = screen.getByRole("button", { name: /23\.1K TOK · 缓存命中 90%/ });
    expect(btn.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(btn);
    expect(btn.getAttribute("aria-expanded")).toBe("true");

    const panel = screen.getByRole("region", { name: "Token 用量详情" });
    expect(within(panel).getAllByText("缓存命中").length).toBeGreaterThan(0);
    expect(within(panel).getAllByText("未缓存输入").length).toBeGreaterThan(0);
    expect(within(panel).getAllByText("缓存读取").length).toBeGreaterThan(0);
    expect(within(panel).getAllByText("输出").length).toBeGreaterThan(0);
    expect(within(panel).getAllByText("2,000 tok").length).toBeGreaterThan(0);
    expect(within(panel).getAllByText("18,000 tok").length).toBeGreaterThan(0);
    expect(within(panel).getAllByText("3,100 tok").length).toBeGreaterThan(0);
    expect(within(panel).getByText(/当前样本 #/)).toBeTruthy();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("region", { name: "Token 用量详情" })).toBeNull();

    // 模拟真实点击先触发 focus 再触发 click：第一次固定展开，第二次点击应彻底关闭
    fireEvent.focus(btn);
    expect(btn.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(btn);
    expect(btn.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(btn);
    expect(btn.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("region", { name: "Token 用量详情" })).toBeNull();
  });

  it("缓存读取为 null 时显示“缓存未上报”而非 0%", () => {
    render(
      <TokenGauge
        usage={{
          input_tokens: 5_000,
          output_tokens: 400,
          cache_read_tokens: null,
          model_calls: 2,
        }}
      />,
    );

    const btn = screen.getByRole("button", { name: /5\.4K TOK · 缓存未上报/ });
    fireEvent.click(btn);
    const panel = screen.getByRole("region", { name: "Token 用量详情" });
    expect(within(panel).getAllByText("缓存未上报").length).toBeGreaterThanOrEqual(2);
  });
});
