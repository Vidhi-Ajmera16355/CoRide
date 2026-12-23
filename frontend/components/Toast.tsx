"use client";
import { createContext, useCallback, useContext, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

type ToastKind = "success" | "error" | "info";
type ToastItem = { id: number; kind: ToastKind; title: string; description?: string };

type ToastCtx = {
  toast: (title: string, kind?: ToastKind, description?: string) => void;
  success: (title: string, description?: string) => void;
  error: (title: string, description?: string) => void;
  info: (title: string, description?: string) => void;
};

const Ctx = createContext<ToastCtx | null>(null);
let nextId = 1;

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const toast = useCallback(
    (title: string, kind: ToastKind = "info", description?: string) => {
      const id = nextId++;
      setItems((prev) => [...prev.slice(-3), { id, kind, title, description }]);
      setTimeout(() => dismiss(id), 4200);
    },
    [dismiss]
  );

  const value: ToastCtx = {
    toast,
    success: (t, d) => toast(t, "success", d),
    error: (t, d) => toast(t, "error", d),
    info: (t, d) => toast(t, "info", d),
  };

  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[9999] flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0">
        <AnimatePresence mode="popLayout">
          {items.map((item) => {
            const Icon =
              item.kind === "success" ? CheckCircle2 : item.kind === "error" ? AlertCircle : Info;
            const tone =
              item.kind === "success"
                ? "border-emerald-200 bg-white/95 text-emerald-950"
                : item.kind === "error"
                ? "border-red-200 bg-white/95 text-red-950"
                : "border-slate-200 bg-white/95 text-ink-900";
            const iconTone =
              item.kind === "success"
                ? "text-emerald-600"
                : item.kind === "error"
                ? "text-red-600"
                : "text-sky-600";
            return (
              <motion.div
                key={item.id}
                layout
                initial={{ opacity: 0, y: 20, scale: 0.94 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 12, scale: 0.94 }}
                transition={{ type: "spring", stiffness: 420, damping: 32 }}
                className={`pointer-events-auto flex items-start gap-2.5 rounded-2xl border p-3.5 shadow-card backdrop-blur-xl ${tone}`}
              >
                <Icon size={18} className={`mt-0.5 shrink-0 ${iconTone}`} />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold leading-snug">{item.title}</div>
                  {item.description && (
                    <div className="mt-0.5 text-xs text-slate-600">{item.description}</div>
                  )}
                </div>
                <button
                  onClick={() => dismiss(item.id)}
                  className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
                  aria-label="Dismiss notification"
                >
                  <X size={14} />
                </button>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useToast must be used within ToastProvider");
  return v;
}
