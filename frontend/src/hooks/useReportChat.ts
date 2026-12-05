import { useEffect, useMemo, useRef, useState } from "react";
import { askAboutReport } from "../api/client";

export type Message = { role: "user" | "assistant"; content: string; sentAt?: string };
interface Conversation {
  messages: Message[];
  question: string;
  pending: Message | null;
  error: string;
}

interface InFlightRequest {
  controller: AbortController;
  reason: "timeout" | "cancel" | null;
  timer: ReturnType<typeof setTimeout>;
}

const STORAGE_PREFIX = "report-discussion/";
const STORAGE_INDEX_KEY = "report-discussion-index";

export const CHAT_TIMEOUT_MS = 95_000;
export const MAX_SESSION_MESSAGES = 40;
export const MAX_MESSAGE_CHARS = 16_000;
export const MAX_CACHED_SESSIONS = 16;
export const MAX_STORED_SESSIONS = 24;

function trimMessages(raw: unknown): Message[] {
  if (!Array.isArray(raw)) return [];
  const valid: Message[] = [];
  for (const item of raw) {
    if (
      typeof item === "object" &&
      item !== null &&
      ((item as Message).role === "user" || (item as Message).role === "assistant") &&
      typeof (item as Message).content === "string"
    ) {
      const msg = item as Message;
      const trimmed: Message = {
        role: msg.role,
        content: msg.content.slice(0, MAX_MESSAGE_CHARS),
      };
      if (typeof msg.sentAt === "string") {
        trimmed.sentAt = msg.sentAt;
      }
      valid.push(trimmed);
    }
  }
  return valid.slice(-MAX_SESSION_MESSAGES);
}

function restore(key: string): Conversation {
  let messages: Message[] = [];
  try {
    messages = trimMessages(JSON.parse(sessionStorage.getItem(key) ?? "[]"));
  } catch {
    /* Session storage may be unavailable. */
  }
  return { messages, question: "", pending: null, error: "" };
}

function readStoredOrder(): string[] {
  const seen = new Set<string>();
  const order: string[] = [];
  try {
    const saved: unknown = JSON.parse(sessionStorage.getItem(STORAGE_INDEX_KEY) ?? "[]");
    if (Array.isArray(saved)) {
      for (const item of saved) {
        if (
          typeof item === "string" &&
          item.startsWith(STORAGE_PREFIX) &&
          !seen.has(item) &&
          sessionStorage.getItem(item) !== null
        ) {
          seen.add(item);
          order.push(item);
        }
      }
    }
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const k = sessionStorage.key(i);
      if (k && k.startsWith(STORAGE_PREFIX) && !seen.has(k)) {
        seen.add(k);
        order.push(k);
      }
    }
  } catch {
    /* Session storage may be unavailable. */
  }
  return order;
}

function persistMessages(key: string, messages: Message[]): void {
  let payload = trimMessages(messages);
  const order = readStoredOrder().filter((k) => k !== key);
  try {
    while (order.length >= MAX_STORED_SESSIONS) {
      const oldest = order.shift();
      if (oldest) sessionStorage.removeItem(oldest);
    }
  } catch {
    return;
  }
  const nextOrder = [...order, key];
  while (true) {
    try {
      sessionStorage.setItem(key, JSON.stringify(payload));
      sessionStorage.setItem(STORAGE_INDEX_KEY, JSON.stringify(nextOrder));
      return;
    } catch {
      if (nextOrder.length > 1) {
        const oldest = nextOrder.shift()!;
        try {
          sessionStorage.removeItem(oldest);
        } catch {
          return;
        }
        continue;
      }
      if (payload.length > 2) {
        payload = payload.slice(-Math.max(2, Math.floor(payload.length / 2)));
        continue;
      }
      return;
    }
  }
}

function pruneSessions(
  sessions: Record<string, Conversation>,
  activeKey: string,
): Record<string, Conversation> {
  const keys = Object.keys(sessions);
  if (keys.length <= MAX_CACHED_SESSIONS) {
    return sessions;
  }
  const next = { ...sessions };
  let remaining = keys.length;
  for (const k of keys) {
    if (remaining <= MAX_CACHED_SESSIONS) break;
    const item = next[k];
    if (k !== activeKey && !item.pending && !item.question && !item.error) {
      delete next[k];
      remaining -= 1;
    }
  }
  if (remaining > MAX_CACHED_SESSIONS) {
    for (const k of Object.keys(next)) {
      if (remaining <= MAX_CACHED_SESSIONS) break;
      const item = next[k];
      if (k !== activeKey && !item.pending) {
        delete next[k];
        remaining -= 1;
      }
    }
  }
  return next;
}

// Owned by the workspace so switching the selected report cannot interrupt its conversation.
export function useReportChat(taskId: string | null, idx: string | number | undefined) {
  const key = STORAGE_PREFIX + JSON.stringify([taskId, idx]);
  const activeKeyRef = useRef(key);
  activeKeyRef.current = key;

  const inFlightRef = useRef<Map<string, InFlightRequest>>(new Map());
  useEffect(() => {
    const active = inFlightRef.current;
    return () => {
      for (const entry of active.values()) {
        clearTimeout(entry.timer);
        entry.controller.abort();
      }
      active.clear();
    };
  }, []);

  const initial = useMemo(() => restore(key), [key]);
  const [sessions, setSessions] = useState<Record<string, Conversation>>({});
  const session = sessions[key] ?? initial;

  function updateSession(targetKey: string, recipe: (prev: Conversation) => Conversation) {
    setSessions((all) => {
      const base = all[targetKey] ?? (targetKey === key ? initial : restore(targetKey));
      const updated = recipe(base);
      const next = { ...all };
      delete next[targetKey];
      if (
        updated.messages.length > 0 ||
        updated.question.length > 0 ||
        updated.pending !== null ||
        updated.error.length > 0
      ) {
        next[targetKey] = updated;
      }
      return pruneSessions(next, activeKeyRef.current);
    });
  }

  async function submit() {
    const text = session.question.trim();
    if (!taskId || idx === undefined || !text || session.pending || inFlightRef.current.has(key)) {
      return;
    }
    const targetKey = key;
    const baseMessages = session.messages;
    const outgoing: Message = { role: "user", content: text, sentAt: new Date().toISOString() };
    const controller = new AbortController();
    const abortPromise = new Promise<never>((_, reject) => {
      controller.signal.addEventListener(
        "abort",
        () => reject(controller.signal.reason ?? new DOMException("Aborted", "AbortError")),
        { once: true },
      );
    });
    const entry: InFlightRequest = {
      controller,
      reason: null,
      timer: setTimeout(() => {
        entry.reason = "timeout";
        controller.abort(new DOMException("问答请求超时", "TimeoutError"));
      }, CHAT_TIMEOUT_MS),
    };
    inFlightRef.current.set(targetKey, entry);
    updateSession(targetKey, (prev) => ({ ...prev, pending: outgoing, question: "", error: "" }));

    try {
      const history = baseMessages
        .slice(-12)
        .map(({ role, content }) => ({ role, content: content.slice(0, 8000) }));
      const { answer } = await Promise.race([
        askAboutReport(taskId, idx, text, history, controller.signal),
        abortPromise,
      ]);
      if (inFlightRef.current.get(targetKey) !== entry) return;
      clearTimeout(entry.timer);
      inFlightRef.current.delete(targetKey);
      const messages = trimMessages([
        ...baseMessages,
        outgoing,
        { role: "assistant", content: answer, sentAt: new Date().toISOString() },
      ]);
      persistMessages(targetKey, messages);
      updateSession(targetKey, (prev) => ({ ...prev, messages, pending: null }));
    } catch (cause) {
      if (inFlightRef.current.get(targetKey) !== entry) return;
      clearTimeout(entry.timer);
      inFlightRef.current.delete(targetKey);
      const error =
        entry.reason === "timeout"
          ? "等待回答超时，请重试"
          : entry.reason === "cancel"
            ? "已取消本次提问，草稿已恢复"
            : cause instanceof Error
              ? cause.message
              : "消息发送失败";
      updateSession(targetKey, (prev) => ({
        ...prev,
        pending: null,
        question: prev.question || text,
        error,
      }));
    }
  }

  function cancel() {
    const entry = inFlightRef.current.get(key);
    if (!entry) return;
    entry.reason = "cancel";
    clearTimeout(entry.timer);
    entry.controller.abort(new DOMException("已取消", "AbortError"));
  }

  return {
    ...session,
    setQuestion: (question: string) => updateSession(key, (prev) => ({ ...prev, question })),
    submit,
    cancel,
  };
}
