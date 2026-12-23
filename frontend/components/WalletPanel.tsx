"use client";
import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import {
  ArrowDownLeft,
  ArrowUpRight,
  Clock,
  ReceiptText,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import { api, rupees } from "@/lib/api";
import { formatDateShort, formatTimeShort, statusMeta } from "./ui";

export default function WalletPanel({ onOpenPool }: { onOpenPool: (id: string) => void }) {
  const [ledger, setLedger] = useState<any[]>([]);
  const [requests, setRequests] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    try {
      const [l, r] = await Promise.all([api("/me/ledger"), api("/me/requests")]);
      setLedger(l || []);
      setRequests(r || []);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const totalHeld = ledger
    .filter((t) => t.tx_type === "PRE_AUTH_HOLD")
    .reduce((s, t) => s + t.amount_paise, 0);
  const totalRefunded = ledger
    .filter((t) => t.tx_type === "REFUND")
    .reduce((s, t) => s + t.amount_paise, 0);
  const totalCaptured = ledger
    .filter((t) => t.tx_type === "CAPTURE")
    .reduce((s, t) => s + t.amount_paise, 0);

  const txMeta = (type: string) => {
    switch (type) {
      case "REFUND":
        return { label: "Refund", cls: "bg-emerald-50 text-emerald-700", sign: "+", Icon: ArrowDownLeft };
      case "PRE_AUTH_HOLD":
        return { label: "Pre-auth hold", cls: "bg-amber-50 text-amber-700", sign: "-", Icon: ShieldCheck };
      case "CAPTURE":
        return { label: "Fare captured", cls: "bg-sky-50 text-sky-700", sign: "-", Icon: ArrowUpRight };
      default:
        return { label: "Platform fee", cls: "bg-slate-100 text-slate-700", sign: "-", Icon: ReceiptText };
    }
  };

  if (loading) {
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-2">
          <div className="skeleton h-20 rounded-2xl" />
          <div className="skeleton h-20 rounded-2xl" />
          <div className="skeleton h-20 rounded-2xl" />
        </div>
        <div className="skeleton h-48 rounded-2xl" />
      </div>
    );
  }

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-4">
      {/* KPI cards */}
      <div className="grid grid-cols-3 gap-2.5">
        <div className="card p-3">
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Held</div>
          <div className="mt-1 font-mono text-sm font-extrabold text-ink-900 tabular-nums">
            {rupees(totalHeld)}
          </div>
        </div>
        <div className="card border-emerald-200/80 bg-emerald-50/50 p-3">
          <div className="text-[10px] font-bold uppercase tracking-wider text-emerald-700">Refunded</div>
          <div className="mt-1 font-mono text-sm font-extrabold text-emerald-700 tabular-nums">
            +{rupees(totalRefunded)}
          </div>
        </div>
        <div className="card p-3">
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Captured</div>
          <div className="mt-1 font-mono text-sm font-extrabold text-ink-900 tabular-nums">
            {rupees(totalCaptured)}
          </div>
        </div>
      </div>

      {/* Join requests */}
      <div className="card p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-1.5 text-sm font-bold text-ink-900">
            <Clock size={15} className="text-brand-600" /> My Join Requests
          </h3>
          <button onClick={load} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ink-900" title="Refresh">
            <RefreshCw size={13} />
          </button>
        </div>
        {requests.length === 0 ? (
          <p className="py-3 text-center text-xs text-slate-400">No join requests yet.</p>
        ) : (
          <div className="space-y-2">
            {requests.map((r) => {
              const st = statusMeta(r.status);
              return (
                <button
                  key={r.request_id}
                  onClick={() => onOpenPool(r.pool_id)}
                  className="flex w-full items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/50 p-3 text-left transition hover:border-brand-400 hover:bg-brand-50/30"
                >
                  <div className="min-w-0">
                    <div className="truncate text-xs font-bold text-ink-900">
                      {r.pickup_neighborhood} → {r.drop_neighborhood}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      Approvals {r.approvals_count}/{r.approvals_needed} · +{r.detour_eta_mins}m detour
                    </div>
                  </div>
                  <span className={`badge shrink-0 ${st.cls}`}>{st.label}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Ledger */}
      <div className="card p-4">
        <h3 className="mb-3 flex items-center gap-1.5 text-sm font-bold text-ink-900">
          <Wallet size={15} className="text-brand-600" /> Immutable Fare Ledger
        </h3>
        {ledger.length === 0 ? (
          <p className="py-4 text-center text-xs text-slate-400">No transactions yet.</p>
        ) : (
          <div className="nice-scroll max-h-80 space-y-2 overflow-y-auto pr-1">
            {ledger.map((tx) => {
              const meta = txMeta(tx.tx_type);
              const Icon = meta.Icon;
              return (
                <div
                  key={tx.id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-slate-100 bg-slate-50/70 px-3 py-2.5"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${meta.cls}`}>
                      <Icon size={14} />
                    </div>
                    <div className="min-w-0">
                      <div className="text-xs font-bold text-ink-900">{meta.label}</div>
                      <div className="truncate text-[10px] text-slate-500">
                        {formatDateShort(tx.created_at)} · {formatTimeShort(tx.created_at)}
                      </div>
                    </div>
                  </div>
                  <div
                    className={`shrink-0 font-mono text-xs font-extrabold tabular-nums ${
                      tx.tx_type === "REFUND" ? "text-emerald-600" : "text-ink-900"
                    }`}
                  >
                    {meta.sign}
                    {rupees(tx.amount_paise)}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </motion.div>
  );
}
