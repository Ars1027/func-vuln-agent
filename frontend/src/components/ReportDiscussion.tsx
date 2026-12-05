import { Send, Square, UserRound } from "lucide-react";
import { useEffect, useRef } from "react";

import type { Message, useReportChat } from "../hooks/useReportChat";
import { idxLabel } from "../state/idx";
import assistantAvatar from "../assets/report-assistant.jpg";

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

export function ReportDiscussion({
  chat,
  idx,
}: {
  chat: ReturnType<typeof useReportChat>;
  idx: string | number;
}) {
  const { messages, question, setQuestion, pending, error, submit, cancel } = chat;
  const transcript = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [messages, pending]);

  return (
    <section className="discussion" aria-label="chat">
      <header className="chat-heading">
        <h3>chat</h3>
        <span>idx {idxLabel(idx)}</span>
      </header>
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
          rows={1}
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
        {pending ? (
          <button type="button" className="chat-send chat-cancel" onClick={cancel}>
            <Square size={13} aria-hidden="true" />
            取消
          </button>
        ) : (
          <button type="submit" className="chat-send" disabled={!question.trim()}>
            <Send size={15} aria-hidden="true" />
            发送
          </button>
        )}
      </form>
      {error && (
        <p className="chat-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
