// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { askAboutReport } from "../api/client";
import {
  CHAT_TIMEOUT_MS,
  MAX_SESSION_MESSAGES,
  MAX_STORED_SESSIONS,
  useReportChat,
} from "../hooks/useReportChat";
import { ReportDiscussion as ChatPanel } from "./ReportDiscussion";

function ReportDiscussion({ taskId, idx }: { taskId: string; idx: string | number }) {
  const chat = useReportChat(taskId, idx);
  return <ChatPanel key={JSON.stringify([taskId, idx])} chat={chat} idx={idx} />;
}

vi.mock("../api/client", () => ({ askAboutReport: vi.fn() }));
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

it("立即展示 User 消息和思考状态，回复后保存对话并仅发送角色和内容作为历史", async () => {
  const key = 'report-discussion/["demo",1]';
  const previous = [
    { role: "user", content: "旧问题" },
    { role: "assistant", content: "旧回答" },
  ];
  sessionStorage.setItem(key, JSON.stringify(previous));
  let respond!: (value: { answer: string }) => void;
  vi.mocked(askAboutReport).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        respond = resolve;
      }),
  );
  render(<ReportDiscussion taskId="demo" idx={1} />);
  const field = screen.getByRole("textbox");
  fireEvent.change(field, { target: { value: "当前依据是什么？" } });
  fireEvent.keyDown(field, { key: "Enter", isComposing: true });
  fireEvent.keyDown(field, { key: "Enter", shiftKey: true });
  expect(askAboutReport).not.toHaveBeenCalled();
  fireEvent.keyDown(field, { key: "Enter" });
  expect(screen.getByText("当前依据是什么？")).toBeTruthy();
  expect(screen.getByText("正在思考中")).toBeTruthy();
  expect(askAboutReport).toHaveBeenCalledWith(
    "demo",
    1,
    "当前依据是什么？",
    previous,
    expect.any(AbortSignal),
  );
  respond({ answer: "请查看 e3。" });
  await screen.findByText("请查看 e3。");
  expect(screen.queryByText("正在思考中")).toBeNull();
  const saved = JSON.parse(sessionStorage.getItem(key)!);
  expect(saved).toHaveLength(4);
  expect(saved[2].sentAt).toBeTruthy();
  vi.mocked(askAboutReport).mockResolvedValueOnce({ answer: "可以。" });
  fireEvent.change(field, { target: { value: "再问一句" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("可以。");
  expect(askAboutReport).toHaveBeenLastCalledWith(
    "demo",
    1,
    "再问一句",
    [
      ...previous,
      { role: "user", content: "当前依据是什么？" },
      { role: "assistant", content: "请查看 e3。" },
    ],
    expect.any(AbortSignal),
  );
});

it("发送失败后恢复草稿，可用同一个发送按钮重试", async () => {
  vi.mocked(askAboutReport)
    .mockRejectedValueOnce(new Error("暂时无法回答"))
    .mockResolvedValueOnce({ answer: "已恢复" });
  render(<ReportDiscussion taskId="demo" idx="1" />);
  const field = screen.getByRole("textbox") as HTMLTextAreaElement;
  fireEvent.change(field, { target: { value: "我的问题" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByRole("alert");
  expect(field.value).toBe("我的问题");
  expect(screen.queryByText("正在思考中")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("已恢复");
  expect(screen.getAllByText("我的问题")).toHaveLength(1);
});

it("隔离任务和样本，在切换期间保留草稿、请求和后续上下文", async () => {
  let reply!: (v: { answer: string }) => void;
  vi.mocked(askAboutReport).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        reply = resolve;
      }),
  );
  const { rerender } = render(<ReportDiscussion taskId="A" idx={1} />);
  const draft = (value: string) =>
    fireEvent.change(screen.getByRole("textbox"), { target: { value } });
  const send = () => fireEvent.click(screen.getByRole("button", { name: "发送" }));
  draft("整数样本的问题");
  send();
  rerender(<ReportDiscussion taskId="A" idx="1" />);
  expect(screen.queryByText("正在思考中")).toBeNull();
  draft("字符串样本的草稿");
  rerender(<ReportDiscussion taskId="A" idx={1} />);
  expect(screen.getByText("正在思考中")).toBeTruthy();
  rerender(<ReportDiscussion taskId="B" idx={1} />);
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("");
  vi.mocked(askAboutReport).mockResolvedValueOnce({ answer: "B 的回答" });
  draft("B 的问题");
  send();
  await screen.findByText("B 的回答");
  expect(askAboutReport).toHaveBeenLastCalledWith("B", 1, "B 的问题", [], expect.any(AbortSignal));
  await act(async () => reply({ answer: "A 的回答" }));
  expect(screen.queryByText("A 的回答")).toBeNull();
  rerender(<ReportDiscussion taskId="A" idx="1" />);
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("字符串样本的草稿");
  expect(screen.queryByText("A 的回答")).toBeNull();
  rerender(<ReportDiscussion taskId="A" idx={1} />);
  expect(screen.getByText("A 的回答")).toBeTruthy();
  expect(screen.queryByText("B 的回答")).toBeNull();
  vi.mocked(askAboutReport).mockResolvedValueOnce({ answer: "继续回答" });
  draft("继续");
  send();
  await screen.findByText("继续回答");
  expect(askAboutReport).toHaveBeenLastCalledWith(
    "A",
    1,
    "继续",
    [
      { role: "user", content: "整数样本的问题" },
      { role: "assistant", content: "A 的回答" },
    ],
    expect.any(AbortSignal),
  );
});

it("网络停滞超时或手动取消时解除等待、恢复草稿并忽略迟到响应", async () => {
  vi.useFakeTimers();
  let capturedSignal: AbortSignal | undefined;
  let lateResolve!: (value: { answer: string }) => void;
  vi.mocked(askAboutReport).mockImplementationOnce((_taskId, _idx, _q, _h, signal) => {
    capturedSignal = signal;
    return new Promise((resolve) => {
      lateResolve = resolve;
    });
  });

  render(<ReportDiscussion taskId="demo" idx={1} />);
  const field = screen.getByRole("textbox") as HTMLTextAreaElement;
  fireEvent.change(field, { target: { value: "停滞请求的问题" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(screen.getByText("正在思考中")).toBeTruthy();

  await act(async () => {
    vi.advanceTimersByTime(CHAT_TIMEOUT_MS);
  });

  expect(capturedSignal?.aborted).toBe(true);
  expect(screen.queryByText("正在思考中")).toBeNull();
  expect(field.value).toBe("停滞请求的问题");
  expect(screen.getByRole("alert").textContent).toContain("超时");

  await act(async () => {
    lateResolve({ answer: "迟到的回答" });
  });
  expect(screen.queryByText("迟到的回答")).toBeNull();

  vi.useRealTimers();
  let cancelSignal: AbortSignal | undefined;
  vi.mocked(askAboutReport).mockImplementationOnce((_taskId, _idx, _q, _h, signal) => {
    cancelSignal = signal;
    return new Promise(() => {});
  });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(screen.getByText("正在思考中")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));

  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(cancelSignal?.aborted).toBe(true);
  expect(screen.queryByText("正在思考中")).toBeNull();
  expect(field.value).toBe("停滞请求的问题");

  vi.mocked(askAboutReport).mockResolvedValueOnce({ answer: "重试成功" });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("重试成功");
});

it("裁剪单会话历史上限，并在多结果累积或存储配额不足时淘汰最旧会话", async () => {
  const firstKey = 'report-discussion/["demo",0]';
  const oversized = Array.from({ length: MAX_SESSION_MESSAGES + 6 }, (_, i) => ({
    role: (i % 2 === 0 ? "user" : "assistant") as "user" | "assistant",
    content: `历史消息-${i}`,
  }));
  sessionStorage.setItem(firstKey, JSON.stringify(oversized));

  const { rerender } = render(<ReportDiscussion taskId="demo" idx={0} />);
  expect(screen.queryByText("历史消息-0")).toBeNull();
  expect(screen.getByText(`历史消息-${MAX_SESSION_MESSAGES + 5}`)).toBeTruthy();

  for (let i = 1; i <= MAX_STORED_SESSIONS + 2; i += 1) {
    rerender(<ReportDiscussion taskId="demo" idx={i} />);
    vi.mocked(askAboutReport).mockResolvedValueOnce({ answer: `回答-${i}` });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: `问题-${i}` } });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await screen.findByText(`回答-${i}`);
  }

  expect(sessionStorage.getItem(firstKey)).toBeNull();
  expect(sessionStorage.getItem('report-discussion/["demo",1]')).toBeNull();
  expect(
    sessionStorage.getItem(`report-discussion/["demo",${MAX_STORED_SESSIONS + 2}]`),
  ).toBeTruthy();

  // 模拟 sessionStorage 配额满：必须删除至少一个旧会话后才能写入新会话
  const realSetItem = Storage.prototype.setItem;
  let blockedOnce = true;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (
    this: Storage,
    k: string,
    v: string,
  ) {
    if (blockedOnce && k.startsWith("report-discussion/")) {
      blockedOnce = false;
      throw new DOMException("QuotaExceededError", "QuotaExceededError");
    }
    realSetItem.call(this, k, v);
  });

  const quotaIdx = MAX_STORED_SESSIONS + 3;
  rerender(<ReportDiscussion taskId="demo" idx={quotaIdx} />);
  vi.mocked(askAboutReport).mockResolvedValueOnce({ answer: "配额回收后的回答" });
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "配额受限提问" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("配额回收后的回答");

  expect(sessionStorage.getItem(`report-discussion/["demo",${quotaIdx}]`)).toContain(
    "配额回收后的回答",
  );
});
