import { Send, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { askAboutReport } from "../api/client";
import assistantAvatar from "../assets/report-assistant.jpg";

type Message = { role: "user" | "assistant"; content: string; sentAt?: string };
const clock = new Intl.DateTimeFormat("zh-CN", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function ChatRow({ message }: { message: Message }) {
  const user = message.role === "user";
  const time = message.sentAt && (
    <time dateTime={message.sentAt}>{clock.format(new Date(message.sentAt))}</time>
  );
  return (
    <div className={user ? "chat-row from-user" : "chat-row"}>
      {user ? (
        <span className="chat-avatar user-avatar" aria-hidden="true">
          <UserRound size={19} />
        </span>
      ) : (
        <img className="chat-avatar" src={assistantAvatar} alt="" />
      )}
      <div className="chat-entry">
        <div className="chat-meta">
          {user ? (
            <>
              {time}
              {time && " · "}User
            </>
          ) : (
            <>
              审查助手{time && " · "}
              {time}
            </>
          )}
        </div>
        <p className="chat-bubble">{message.content}</p>
      </div>
    </div>
  );
}

export function ReportDiscussion({ taskId, idx }: { taskId: string; idx: number | string }) {
  const key = "report-discussion/" + JSON.stringify([taskId, idx]);
  const [messages, setMessages] = useState<Message[]>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(key) ?? "[]");
    } catch {
      return [];
    }
  });
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState<Message | null>(null);
  const [error, setError] = useState("");
  const transcript = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [messages, pending]);

  async function submit() {
    const text = question.trim();
    if (!text || pending) return;
    const outgoing: Message = { role: "user", content: text, sentAt: new Date().toISOString() };
    setPending(outgoing);
    setQuestion("");
    setError("");
    try {
      const history = messages
        .slice(-12)
        .map(({ role, content }) => ({ role, content: content.slice(0, 8000) }));
      const { answer } = await askAboutReport(taskId, idx, text, history);
      const next: Message[] = [
        ...messages,
        outgoing,
        { role: "assistant", content: answer, sentAt: new Date().toISOString() },
      ];
      setMessages(next);
      try {
        sessionStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* The current conversation stays visible when storage is full. */
      }
    } catch (cause) {
      setQuestion(text);
      setError(cause instanceof Error ? cause.message : "问答请求失败");
    } finally {
      setPending(null);
    }
  }

  return (
    <section className="discussion" aria-label="报告问答">
      <h3>报告问答</h3>
      <div className="chat-transcript" role="log" aria-label="对话记录" ref={transcript}>
        {!messages.length && !pending && (
          <p className="chat-prompt">可就当前报告的判定和证据提问</p>
        )}
        {messages.map((m, i) => (
          <ChatRow key={i} message={m} />
        ))}
        {pending && (
          <>
            <ChatRow message={pending} />
            <div className="chat-thinking">
              <span aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              正在思考中
            </div>
          </>
        )}
      </div>
      <form
        className="chat-composer"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <textarea
          aria-label="关于此报告的问题"
          placeholder="输入消息…"
          value={question}
          rows={2}
          maxLength={8000}
          readOnly={!!pending}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing &&
              e.nativeEvent.keyCode !== 229
            ) {
              e.preventDefault();
              void submit();
            }
          }}
        />
        <button type="submit" className="chat-send" disabled={!!pending || !question.trim()}>
          <Send size={15} aria-hidden="true" />
          发送
        </button>
      </form>
      {error && (
        <p className="chat-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
