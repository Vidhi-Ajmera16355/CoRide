"use client";
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, Bell, MessageSquare, Plane, Send, UserPlus, Wifi, WifiOff } from "lucide-react";
import { WS_URL, getToken } from "@/lib/api";
import { Avatar, formatTimeShort } from "./ui";

type Msg = {
  type?: string;
  event?: string;
  id?: string;
  sender_id?: string;
  sender_name?: string;
  body: string;
  created_at?: string;
};

export default function ChatPanel({ poolId, meId }: { poolId: string; meId: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [state, setState] = useState<"connecting" | "open" | "closed">("connecting");
  const ws = useRef<WebSocket | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const retryTimer = useRef<any>(null);

  useEffect(() => {
    let disposed = false;
    setMsgs([]);

    const connect = () => {
      if (disposed) return;
      setState("connecting");
      const sock = new WebSocket(`${WS_URL}/ws/pools/${poolId}/chat?token=${getToken()}`);
      ws.current = sock;
      sock.onopen = () => {
        if (!disposed) setState("open");
      };
      sock.onclose = () => {
        if (disposed) return;
        setState("closed");
        retryTimer.current = setTimeout(connect, 2500);
      };
      sock.onmessage = (e) => {
        try {
          const data = JSON.parse(e.data);
          if (data.type === "history") setMsgs(data.messages || []);
          else setMsgs((m) => [...m, data]);
        } catch {}
      };
    };

    connect();
    return () => {
      disposed = true;
      if (retryTimer.current) clearTimeout(retryTimer.current);
      ws.current?.close();
    };
  }, [poolId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs]);

  const send = () => {
    if (!text.trim() || ws.current?.readyState !== WebSocket.OPEN) return;
    ws.current.send(JSON.stringify({ body: text }));
    setText("");
  };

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
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/80 px-3.5 py-2.5">
        <div className="flex items-center gap-2 text-xs font-bold text-ink-900">
          <MessageSquare size={14} className="text-brand-600" />
          Live Pool Chat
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
              <Wifi size={10} /> Live
            </>
          ) : state === "connecting" ? (
            <>
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-amber-500" />
              Connecting
            </>
          ) : (
            <>
              <WifiOff size={10} /> Reconnecting
            </>
          )}
        </span>
      </div>

      {/* Messages */}
      <div className="nice-scroll flex h-72 flex-col space-y-2.5 overflow-y-auto bg-[#f8fafb] p-3.5 text-sm">
        {msgs.length === 0 && (
          <div className="my-auto flex flex-col items-center justify-center py-8 text-center">
            <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-2xl bg-white text-slate-400 shadow-sm ring-1 ring-slate-200/70">
              <MessageSquare size={18} />
            </div>
            <p className="text-xs font-semibold text-slate-600">No messages yet</p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Coordinate pickup gates, luggage, or cab arrival here.
            </p>
          </div>
        )}

        <AnimatePresence initial={false}>
          {msgs.map((m, i) => {
            if (m.type === "system") {
              const { cls, Icon } = sysMeta(m.event);
              return (
                <motion.div
                  key={`sys-${i}`}
                  initial={{ opacity: 0, scale: 0.96, y: 6 }}
                  animate={{ opacity: 1, scale: 1, y: 0 }}
                  transition={{ duration: 0.22 }}
                  className={`mx-auto flex max-w-[92%] items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium ${cls}`}
                >
                  <Icon size={13} className="shrink-0" />
                  <span>{m.body}</span>
                </motion.div>
              );
            }

            const mine = m.sender_id === meId;
            return (
              <motion.div
                key={m.id || i}
                initial={{ opacity: 0, y: 8, scale: 0.97 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                transition={{ type: "spring", stiffness: 460, damping: 32 }}
                className={`flex items-end gap-2 ${mine ? "flex-row-reverse" : "flex-row"}`}
              >
                {!mine && <Avatar name={m.sender_name} size="sm" className="h-7 w-7 text-[10px]" />}
                <div className={`max-w-[78%] ${mine ? "items-end" : "items-start"} flex flex-col`}>
                  <div className="mb-0.5 flex items-center gap-1.5 px-1 text-[10px] text-slate-400">
                    {!mine && <span className="font-semibold text-slate-500">{m.sender_name}</span>}
                    {m.created_at && <span>{formatTimeShort(m.created_at)}</span>}
                  </div>
                  <div
                    className={`rounded-2xl px-3.5 py-2 text-[13px] leading-snug shadow-sm ${
                      mine
                        ? "rounded-br-md bg-gradient-to-br from-brand-500 to-brand-600 text-white"
                        : "rounded-bl-md border border-slate-200/80 bg-white text-ink-900"
                    }`}
                  >
                    {m.body}
                  </div>
                </div>
              </motion.div>
            );
          })}
        </AnimatePresence>
        <div ref={bottom} />
      </div>

      {/* Composer */}
      <div className="flex items-center gap-2 border-t border-slate-100 bg-white p-2.5">
        <input
          className="input rounded-full bg-slate-50/80 px-4 py-2 text-[13px]"
          placeholder={state === "open" ? "Message your co-riders..." : "Connecting to live chat..."}
          value={text}
          disabled={state !== "open"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
        />
        <motion.button
          whileTap={{ scale: 0.92 }}
          className="btn-primary h-9 w-9 shrink-0 rounded-full p-0"
          onClick={send}
          disabled={state !== "open" || !text.trim()}
          aria-label="Send message"
        >
          <Send size={14} />
        </motion.button>
      </div>
    </div>
  );
}
