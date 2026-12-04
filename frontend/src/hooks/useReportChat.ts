import { useMemo, useState } from "react";
import { askAboutReport } from "../api/client";

export type Message = { role: "user" | "assistant"; content: string; sentAt?: string };
interface Conversation {
  messages: Message[];
  question: string;
  pending: Message | null;
  error: string;
}

function restore(key: string): Conversation {
  let messages: Message[] = [];
  try {
    messages = JSON.parse(sessionStorage.getItem(key) ?? "[]");
  } catch {
    /* Session storage may be unavailable. */
  }
  return { messages, question: "", pending: null, error: "" };
}

// Owned by the workspace so switching the selected report cannot interrupt its conversation.
export function useReportChat(taskId: string | null, idx: string | number | undefined) {
  const key = "report-discussion/" + JSON.stringify([taskId, idx]);
  const initial = useMemo(() => restore(key), [key]);
  const [sessions, setSessions] = useState<Record<string, Conversation>>({});
  const session = sessions[key] ?? initial;
  function update(patch: Partial<Conversation>) {
    setSessions((all) => ({ ...all, [key]: { ...(all[key] ?? initial), ...patch } }));
  }
  async function submit() {
    const text = session.question.trim();
    if (!taskId || idx === undefined || !text || session.pending) return;
    const outgoing: Message = { role: "user", content: text, sentAt: new Date().toISOString() };
    update({ pending: outgoing, question: "", error: "" });
    try {
      const history = session.messages
        .slice(-12)
        .map(({ role, content }) => ({ role, content: content.slice(0, 8000) }));
      const { answer } = await askAboutReport(taskId, idx, text, history);
      const messages: Message[] = [
        ...session.messages,
        outgoing,
        { role: "assistant", content: answer, sentAt: new Date().toISOString() },
      ];
      update({ messages, pending: null });
      try {
        sessionStorage.setItem(key, JSON.stringify(messages));
      } catch {
        /* Keep the in-memory history. */
      }
    } catch (cause) {
      update({
        pending: null,
        question: text,
        error: cause instanceof Error ? cause.message : "消息发送失败",
      });
    }
  }
  return { ...session, setQuestion: (question: string) => update({ question }), submit };
}
