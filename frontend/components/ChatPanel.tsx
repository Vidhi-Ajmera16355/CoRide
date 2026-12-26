"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  Bell,
  Check,
  CheckCheck,
  Clock,
  History,
  MessageSquare,
  Plane,
  RotateCcw,
  Send,
  UserPlus,
  Wifi,
  WifiOff,
} from "lucide-react";
import { api, getWsTicket, WS_URL } from "@/lib/api";
import { Avatar, formatTimeShort } from "./ui";

type ChatMsg = {
  type: "message" | "system";
  id?: string;
  client_id?: string | null;
  event?: string;
  sender_id?: string;
  sender_name?: string;
  body: string;
  created_at?: string;
  localStatus?: "sending" | "sent" | "failed";
};

type OnlineUser = { user_id: string; full_name: string };
type ReadMap = Record<string, { last_message_id?: string | null; read_at?: string | null }>;

const QUICK_REPLIES = [
  "On my way!",
  "Reached pickup point",
  "Running 5 min late",
  "What's the cab no.?",
];

function makeClientId() {
  return typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `c-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function ChatPanel({
  poolId,
  meId,
  onPoolEvent,
}: {
  poolId: string;
  meId: string;
  onPoolEvent?: (event: string, data?: any) => void;
}) {
  const [msgs, setMsgs] = useState<ChatMsg[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [text, setText] = useState("");
  const [state, setState] = useState<"connecting" | "open" | "closed" | "denied">("connecting");
  const [denyReason, setDenyReason] = useState("");
  const [online, setOnline] = useState<OnlineUser[]>([]);
  const [typingUsers, setTypingUsers] = useState<Record<string, { name: string; timer: any }>>({});
  const [reads, setReads] = useState<ReadMap>({});
  const [atBottom, setAtBottom] = useState(true);
  const [unreadBelow, setUnreadBelow] = useState(0);

  const ws = useRef<WebSocket | null>(null);
  const scrollEl = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const onPoolEventRef = useRef(onPoolEvent);
  onPoolEventRef.current = onPoolEvent;

  const isTypingSentRef = useRef(false);
  const typingStopTimerRef = useRef<any>(null);
  const retryTimerRef = useRef<any>(null);
  const pingTimerRef = useRef<any>(null);
  const attemptRef = useRef(0);
  const atBottomRef = useRef(true);
  atBottomRef.current = atBottom;

  const sendFrame = useCallback((obj: Record<string, any>) => {
    if (ws.current?.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify(obj));
      return true;
    }
    return false;
  }, []);

  const markRead = useCallback(
    (lastId?: string) => {
      if (!lastId) return;
      sendFrame({ type: "read", last_message_id: lastId });
    },
    [sendFrame]
  );

  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    bottomRef.current?.scrollIntoView({ behavior });
    setUnreadBelow(0);
    setAtBottom(true);
  }, []);

  // Track scroll position for smart auto-scroll
  const handleScroll = () => {
    const el = scrollEl.current;
    if (!el) return;
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = dist < 56;
    setAtBottom(nearBottom);
    if (nearBottom) setUnreadBelow(0);
  };

  // Connect & maintain WebSocket with heartbeat + exponential backoff
  useEffect(() => {
    let disposed = false;
    setMsgs([]);
    setOnline([]);
    setTypingUsers({});
    setReads({});
    setHasMore(false);
    setUnreadBelow(0);
    setDenyReason("");
    attemptRef.current = 0;

    const clearTimers = () => {
      if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
    };

    const connect = async () => {
      if (disposed) return;
      setState("connecting");
      let ticket = "";
      try {
        ticket = await getWsTicket();
      } catch {
        if (!disposed) {
          setState("denied");
          setDenyReason("Sign in required for chat");
        }
        return;
      }
      if (disposed) return;
      const sock = new WebSocket(`${WS_URL}/ws/pools/${poolId}/chat?ticket=${encodeURIComponent(ticket)}`);
      ws.current = sock;

      sock.onopen = () => {
        if (disposed) return;
        attemptRef.current = 0;
        setState("open");
        pingTimerRef.current = setInterval(() => {
          if (sock.readyState === WebSocket.OPEN) {
            sock.send(JSON.stringify({ type: "ping" }));
          }
        }, 20_000);
      };

      sock.onclose = (ev) => {
        if (pingTimerRef.current) clearInterval(pingTimerRef.current);
        if (disposed) return;
        if (ev.code === 4401 || ev.code === 4403) {
          setState("denied");
          setDenyReason(ev.reason || (ev.code === 4401 ? "Session expired" : "Join pool to chat"));
          return;
        }
        setState("closed");
        const delay = Math.min(15_000, 1000 * 2 ** attemptRef.current);
        attemptRef.current += 1;
        retryTimerRef.current = setTimeout(connect, delay);
      };

      sock.onmessage = (e) => {
        let data: any;
        try {
          data = JSON.parse(e.data);
        } catch {
          return;
        }

        if (data.type === "pong") return;

        if (data.type === "history") {
          const hist: ChatMsg[] = (data.messages || []).map((m: any) => ({
            ...m,
            type: m.type || "message",
            localStatus: m.type === "system" ? undefined : "sent",
          }));
          setMsgs(hist);
          setHasMore(Boolean(data.has_more));
          if (data.read_receipts) setReads(data.read_receipts);
          if (data.online) setOnline(data.online);
          const lastReal = [...hist].reverse().find((m) => m.type === "message" && m.id);
          if (lastReal?.id) markRead(lastReal.id);
          setTimeout(() => scrollToBottom("auto"), 40);
          return;
        }

        if (data.type === "presence") {
          setOnline(data.online || []);
          return;
        }

        if (data.type === "typing") {
          if (data.user_id === meId) return;
          setTypingUsers((prev) => {
            const next = { ...prev };
            if (next[data.user_id]?.timer) clearTimeout(next[data.user_id].timer);
            if (!data.is_typing) {
              delete next[data.user_id];
            } else {
              const timer = setTimeout(() => {
                setTypingUsers((cur) => {
                  const copy = { ...cur };
                  delete copy[data.user_id];
                  return copy;
                });
              }, 4000);
              next[data.user_id] = { name: data.user_name || "Co-rider", timer };
            }
            return next;
          });
          return;
        }

        if (data.type === "read") {
          setReads((prev) => ({
            ...prev,
            [data.user_id]: { last_message_id: data.last_message_id, read_at: data.read_at },
          }));
          return;
        }

        if (data.type === "pool_event") {
          onPoolEventRef.current?.(data.event, data.data);
          return;
        }

        if (data.type === "error") {
          if (data.client_id) {
            setMsgs((prev) =>
              prev.map((m) =>
                m.client_id === data.client_id ? { ...m, localStatus: "failed" } : m
              )
            );
          }
          return;
        }

        if (data.type === "system") {
          setMsgs((prev) => {
            if (data.id && prev.some((m) => m.id === data.id)) return prev;
            return [...prev, { ...data, type: "system" }];
          });
          if (atBottomRef.current) setTimeout(() => scrollToBottom("smooth"), 30);
          else setUnreadBelow((n) => n + 1);
          return;
        }

        if (data.type === "message" || data.body) {
          // Clear typing state from sender immediately
          if (data.sender_id) {
            setTypingUsers((prev) => {
              if (!prev[data.sender_id]) return prev;
              clearTimeout(prev[data.sender_id].timer);
              const copy = { ...prev };
              delete copy[data.sender_id];
              return copy;
            });
          }

          setMsgs((prev) => {
            // Reconcile optimistic message by client_id
            if (data.client_id) {
              const idx = prev.findIndex((m) => m.client_id === data.client_id);
              if (idx !== -1) {
                const copy = [...prev];
                copy[idx] = { ...data, type: "message", localStatus: "sent" };
                return copy;
              }
            }
            // Deduplicate by server message id
            if (data.id && prev.some((m) => m.id === data.id)) return prev;
            return [...prev, { ...data, type: "message", localStatus: "sent" }];
          });

          const isMine = data.sender_id === meId;
          if (!isMine && data.id) markRead(data.id);
          if (isMine || atBottomRef.current) setTimeout(() => scrollToBottom("smooth"), 30);
          else setUnreadBelow((n) => n + 1);
        }
      };
    };

    connect();

    const onOnline = () => {
      if (!disposed && (!ws.current || ws.current.readyState === WebSocket.CLOSED)) {
        attemptRef.current = 0;
        clearTimers();
        connect();
      }
    };
    window.addEventListener("online", onOnline);

    return () => {
      disposed = true;
      window.removeEventListener("online", onOnline);
      clearTimers();
      if (typingStopTimerRef.current) clearTimeout(typingStopTimerRef.current);
      ws.current?.close();
    };
  }, [poolId, meId, markRead, scrollToBottom]);

  // Typing emitter (throttled)
  const emitTyping = (typing: boolean) => {
    if (isTypingSentRef.current === typing) return;
    isTypingSentRef.current = typing;
    sendFrame({ type: "typing", is_typing: typing });
  };

  const handleInputChange = (val: string) => {
    setText(val);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 96)}px`;
    }
    if (val.trim()) {
      emitTyping(true);
      if (typingStopTimerRef.current) clearTimeout(typingStopTimerRef.current);
      typingStopTimerRef.current = setTimeout(() => emitTyping(false), 1800);
    } else {
      emitTyping(false);
    }
  };

  // Send message optimistically for zero-lag instant messaging UX
  const sendBody = (rawText: string, existingClientId?: string) => {
    const body = rawText.trim();
    if (!body) return;
    const clientId = existingClientId || makeClientId();
    const optimistic: ChatMsg = {
      type: "message",
      client_id: clientId,
      sender_id: meId,
      body,
      created_at: new Date().toISOString(),
      localStatus: "sending",
    };

    if (existingClientId) {
      setMsgs((prev) => prev.map((m) => (m.client_id === existingClientId ? optimistic : m)));
    } else {
      setMsgs((prev) => [...prev, optimistic]);
      setText("");
      if (textareaRef.current) textareaRef.current.style.height = "auto";
    }

    emitTyping(false);
    if (typingStopTimerRef.current) clearTimeout(typingStopTimerRef.current);

    const ok = sendFrame({ type: "message", body, client_id: clientId });
    if (!ok) {
      setMsgs((prev) =>
        prev.map((m) => (m.client_id === clientId ? { ...m, localStatus: "failed" } : m))
      );
    }
    setTimeout(() => scrollToBottom("smooth"), 20);
  };

  const loadOlder = async () => {
    const oldest = msgs.find((m) => m.created_at);
    if (!oldest?.created_at || loadingOlder) return;
    setLoadingOlder(true);
    const prevHeight = scrollEl.current?.scrollHeight || 0;
    try {
      const res = await api(
        `/pools/${poolId}/messages?before=${encodeURIComponent(oldest.created_at)}&limit=40`
      );
      const older: ChatMsg[] = (res.messages || []).map((m: any) => ({
        ...m,
        type: m.type || "message",
        localStatus: m.type === "system" ? undefined : "sent",
      }));
      setMsgs((prev) => {
        const existingIds = new Set(prev.map((m) => m.id).filter(Boolean));
        return [...older.filter((m) => !m.id || !existingIds.has(m.id)), ...prev];
      });
      setHasMore(Boolean(res.has_more));
      requestAnimationFrame(() => {
        if (scrollEl.current) {
          scrollEl.current.scrollTop = scrollEl.current.scrollHeight - prevHeight;
        }
      });
    } catch {
    } finally {
      setLoadingOlder(false);
    }
  };

  // Compute which message IDs have been read by at least one other rider
  const readByOther = useMemo(() => {
    const otherLastIds = Object.entries(reads)
      .filter(([uid]) => uid !== meId)
      .map(([, v]) => v.last_message_id)
      .filter(Boolean) as string[];
    const readSet = new Set<string>();
    if (!otherLastIds.length) return readSet;

    let maxReadIdx = -1;
    msgs.forEach((m, i) => {
      if (m.id && otherLastIds.includes(m.id)) maxReadIdx = Math.max(maxReadIdx, i);
    });
    for (let i = 0; i <= maxReadIdx; i++) {
      if (msgs[i].id) readSet.add(msgs[i].id!);
    }
    return readSet;
  }, [reads, msgs, meId]);

  const typingNames = Object.values(typingUsers).map((t) => t.name.split(" ")[0]);

  const sysMeta = (event?: string) => {
    switch (event) {
      case "sos":
        return { cls: "bg-red-50 text-red-800 border-red-200", Icon: AlertTriangle };
      case "flight":
        return { cls: "bg-sky-50 text-sky-800 border-sky-200", Icon: Plane };
      case "member":
      case "request":
        return { cls: "bg-emerald-50 text-emerald-800 border-emerald-200", Icon: UserPlus };
      default:
        return { cls: "bg-amber-50 text-amber-800 border-amber-200", Icon: Bell };
    }
  };

  return (
    <div className="overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-sm">
      {/* Header with Live Presence */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/90 px-4 py-2.5">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-xs font-extrabold text-ink-900">
            <MessageSquare size={14} className="text-brand-600" />
            Live Pool Chat
          </div>
          {online.length > 0 && (
            <div className="flex items-center gap-1.5 border-l border-slate-200 pl-2.5">
              <div className="flex -space-x-1.5">
                {online.slice(0, 4).map((u) => (
                  <div key={u.user_id} className="relative" title={`${u.full_name} is online`}>
                    <Avatar name={u.full_name} size="sm" className="h-5 w-5 text-[9px] ring-2 ring-white" />
                    <span className="absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-1 ring-white" />
                  </div>
                ))}
              </div>
              <span className="text-[10px] font-semibold text-slate-500 tabular-nums">
                {online.length} online
              </span>
            </div>
          )}
        </div>

        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
            state === "open"
              ? "bg-emerald-50 text-emerald-700"
              : state === "connecting"
              ? "bg-amber-50 text-amber-700"
              : "bg-red-50 text-red-700"
          }`}
        >
          {state === "open" ? (
            <>
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
              <Wifi size={10} /> Connected
            </>
          ) : state === "connecting" ? (
            <>
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-amber-500" />
              Connecting
            </>
          ) : state === "denied" ? (
            <>
              <AlertCircle size={10} /> {denyReason || "Unavailable"}
            </>
          ) : (
            <>
              <WifiOff size={10} /> Reconnecting…
            </>
          )}
        </span>
      </div>

      {/* Scrollable Messages */}
      <div className="relative bg-[#f8fafb]">
        <div
          ref={scrollEl}
          onScroll={handleScroll}
          className="nice-scroll flex h-80 flex-col overflow-y-auto px-3.5 py-3 text-sm"
        >
          {hasMore && (
            <button
              onClick={loadOlder}
              disabled={loadingOlder}
              className="mx-auto mb-3 inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-semibold text-slate-600 shadow-sm transition hover:border-brand-300 hover:text-brand-700"
            >
              <History size={12} /> {loadingOlder ? "Loading…" : "Load earlier messages"}
            </button>
          )}

          {msgs.length === 0 && (
            <div className="my-auto flex flex-col items-center justify-center py-8 text-center">
              <div className="mb-2 flex h-11 w-11 items-center justify-center rounded-2xl bg-white text-slate-400 shadow-sm ring-1 ring-slate-200/70">
                <MessageSquare size={18} />
              </div>
              <p className="text-xs font-bold text-slate-700">Say hi to your co-riders</p>
              <p className="mt-0.5 text-[11px] text-slate-400">
                Messages, typing indicators & trip alerts sync instantly.
              </p>
            </div>
          )}

          <div className="space-y-1">
            <AnimatePresence initial={false}>
              {msgs.map((m, i) => {
                if (m.type === "system") {
                  const { cls, Icon } = sysMeta(m.event);
                  return (
                    <motion.div
                      key={m.id || `sys-${i}`}
                      initial={{ opacity: 0, scale: 0.96, y: 6 }}
                      animate={{ opacity: 1, scale: 1, y: 0 }}
                      transition={{ duration: 0.2 }}
                      className={`mx-auto my-2 flex max-w-[92%] items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium ${cls}`}
                    >
                      <Icon size={13} className="shrink-0" />
                      <span className="flex-1">{m.body}</span>
                      {m.created_at && (
                        <span className="shrink-0 text-[10px] opacity-65">
                          {formatTimeShort(m.created_at)}
                        </span>
                      )}
                    </motion.div>
                  );
                }

                const mine = m.sender_id === meId;
                const prev = msgs[i - 1];
                const sameAsPrev =
                  prev && prev.type === "message" && prev.sender_id === m.sender_id;
                const isRead = m.id ? readByOther.has(m.id) : false;

                return (
                  <motion.div
                    key={m.client_id || m.id || i}
                    initial={{ opacity: 0, y: 8, scale: 0.97 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    transition={{ type: "spring", stiffness: 480, damping: 34 }}
                    className={`flex items-end gap-2 ${mine ? "flex-row-reverse" : "flex-row"} ${
                      sameAsPrev ? "mt-0.5" : "mt-2.5"
                    }`}
                  >
                    {!mine &&
                      (sameAsPrev ? (
                        <span className="w-7 shrink-0" />
                      ) : (
                        <Avatar name={m.sender_name} size="sm" className="h-7 w-7 text-[10px]" />
                      ))}

                    <div className={`flex max-w-[78%] flex-col ${mine ? "items-end" : "items-start"}`}>
                      {!sameAsPrev && (
                        <div className="mb-0.5 flex items-center gap-1.5 px-1 text-[10px] text-slate-400">
                          {!mine && (
                            <span className="font-bold text-slate-600">{m.sender_name}</span>
                          )}
                          {m.created_at && <span>{formatTimeShort(m.created_at)}</span>}
                        </div>
                      )}

                      <div className="flex items-end gap-1.5">
                        <div
                          className={`whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2 text-[13px] leading-snug shadow-sm ${
                            mine
                              ? m.localStatus === "failed"
                                ? "rounded-br-md border border-red-200 bg-red-50 text-red-900"
                                : "rounded-br-md bg-gradient-to-br from-brand-500 to-brand-600 text-white"
                              : "rounded-bl-md border border-slate-200/80 bg-white text-ink-900"
                          }`}
                        >
                          {m.body}
                          {mine && (
                            <span className="ml-1.5 inline-flex translate-y-[2px] items-center">
                              {m.localStatus === "sending" ? (
                                <Clock size={11} className="text-white/75" />
                              ) : m.localStatus === "failed" ? (
                                <AlertCircle size={11} className="text-red-600" />
                              ) : isRead ? (
                                <CheckCheck size={12} className="text-emerald-200" />
                              ) : (
                                <Check size={12} className="text-white/80" />
                              )}
                            </span>
                          )}
                        </div>

                        {mine && m.localStatus === "failed" && (
                          <button
                            onClick={() => sendBody(m.body, m.client_id || undefined)}
                            className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-1 text-[10px] font-bold text-red-700 hover:bg-red-200"
                            title="Retry sending"
                          >
                            <RotateCcw size={10} /> Retry
                          </button>
                        )}
                      </div>
                    </div>
                  </motion.div>
                );
              })}
            </AnimatePresence>
          </div>

          {/* Live Typing Indicator */}
          <AnimatePresence>
            {typingNames.length > 0 && (
              <motion.div
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 6 }}
                className="mt-2.5 flex items-center gap-2"
              >
                <div className="flex items-center gap-1 rounded-2xl border border-slate-200/80 bg-white px-3 py-2 shadow-sm">
                  {[0, 1, 2].map((dot) => (
                    <motion.span
                      key={dot}
                      animate={{ y: [0, -3.5, 0] }}
                      transition={{ duration: 0.7, repeat: Infinity, delay: dot * 0.14 }}
                      className="h-1.5 w-1.5 rounded-full bg-brand-500"
                    />
                  ))}
                </div>
                <span className="text-[11px] font-medium text-slate-500">
                  {typingNames.join(", ")} {typingNames.length === 1 ? "is" : "are"} typing…
                </span>
              </motion.div>
            )}
          </AnimatePresence>

          <div ref={bottomRef} />
        </div>

        {/* Jump to bottom pill */}
        <AnimatePresence>
          {!atBottom && (
            <motion.button
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 10 }}
              onClick={() => scrollToBottom("smooth")}
              className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full bg-ink-900 px-3 py-1.5 text-[11px] font-bold text-white shadow-lg"
            >
              <ArrowDown size={12} />
              {unreadBelow > 0 ? `${unreadBelow} new message${unreadBelow > 1 ? "s" : ""}` : "Latest"}
            </motion.button>
          )}
        </AnimatePresence>
      </div>

      {/* Quick Replies */}
      <div className="nice-scroll flex gap-1.5 overflow-x-auto border-t border-slate-100 bg-white px-3 pt-2">
        {QUICK_REPLIES.map((qr) => (
          <button
            key={qr}
            type="button"
            disabled={state !== "open"}
            onClick={() => sendBody(qr)}
            className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-600 transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700 disabled:opacity-40"
          >
            {qr}
          </button>
        ))}
      </div>

      {/* Composer */}
      <div className="flex items-end gap-2 bg-white p-2.5">
        <textarea
          ref={textareaRef}
          rows={1}
          className="input max-h-24 resize-none rounded-2xl bg-slate-50/80 px-4 py-2 text-[13px] leading-snug"
          placeholder={
            state === "open"
              ? "Message your co-riders… (Enter to send)"
              : state === "denied"
              ? denyReason || "Chat unavailable"
              : "Reconnecting to live chat…"
          }
          value={text}
          disabled={state === "denied"}
          onChange={(e) => handleInputChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              sendBody(text);
            }
          }}
        />
        <motion.button
          whileTap={{ scale: 0.92 }}
          className="btn-primary h-9 w-9 shrink-0 rounded-full p-0"
          onClick={() => sendBody(text)}
          disabled={!text.trim() || state === "denied"}
          aria-label="Send message"
        >
          <Send size={14} />
        </motion.button>
      </div>
    </div>
  );
}
