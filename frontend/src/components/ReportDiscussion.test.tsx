// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { askAboutReport } from "../api/client";
import { ReportDiscussion } from "./ReportDiscussion";

vi.mock("../api/client", () => ({ askAboutReport: vi.fn() }));
afterEach(() => {
  cleanup();
  sessionStorage.clear();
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
  expect(askAboutReport).toHaveBeenCalledWith("demo", 1, "当前依据是什么？", previous);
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
  expect(askAboutReport).toHaveBeenLastCalledWith("demo", 1, "再问一句", [
    ...previous,
    { role: "user", content: "当前依据是什么？" },
    { role: "assistant", content: "请查看 e3。" },
  ]);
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
