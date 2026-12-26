"use client";
import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import QRCode from "qrcode";
import {
  AlertTriangle,
  Banknote,
  Check,
  Clock,
  Copy,
  QrCode,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { formatDateShort, formatTimeShort, statusMeta } from "./ui";
import { useToast } from "./Toast";

function UpiQr({ upiId, name, amountRupees }: { upiId: string; name: string; amountRupees: number }) {
  const [src, setSrc] = useState("");
  const payload = `upi://pay?pa=${encodeURIComponent(upiId)}&pn=${encodeURIComponent(name)}&am=${amountRupees}&cu=INR`;

  useEffect(() => {
    let alive = true;
    QRCode.toDataURL(payload, { width: 148, margin: 1 })
      .then((url) => {
        if (alive) setSrc(url);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [payload]);

  if (!src) return null;
  return <img src={src} alt="UPI QR" className="h-32 w-32 rounded-xl border border-slate-200 bg-white p-1" />;
}

export default function PaymentsPanel({ onOpenPool }: { onOpenPool: (id: string) => void }) {
  const [owedByMe, setOwedByMe] = useState<any[]>([]);
  const [owedToMe, setOwedToMe] = useState<any[]>([]);
  const [requests, setRequests] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();

  const load = async () => {
    setLoading(true);
    try {
      const [p, r] = await Promise.all([api("/me/payments"), api("/me/requests")]);
      setOwedByMe(p.owed_by_me || []);
      setOwedToMe(p.owed_to_me || []);
      setRequests(r || []);
    } catch (e: any) {
      toast.error("Could not load payments", e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const act = async (key: string, fn: () => Promise<any>, okTitle: string) => {
    setBusy(key);
    try {
      await fn();
      toast.success(okTitle);
      await load();
    } catch (e: any) {
      toast.error("Action failed", e.message);
    } finally {
      setBusy(null);
    }
  };

  const copyText = async (val: string) => {
    try {
      await navigator.clipboard.writeText(val);
      toast.success("UPI ID copied");
    } catch {}
  };

  const dueBadge = (s: string) => {
    switch (s) {
      case "CONFIRMED":
        return "bg-emerald-50 text-emerald-700";
      case "MARKED_PAID":
        return "bg-sky-50 text-sky-700";
      case "DISPUTED":
        return "bg-red-50 text-red-700";
      case "WAIVED":
        return "bg-slate-100 text-slate-600";
      default:
        return "bg-amber-50 text-amber-800";
    }
  };

  if (loading) {
    return (
      <div className="space-y-3">
        <div className="skeleton h-28 rounded-2xl" />
        <div className="skeleton h-48 rounded-2xl" />
      </div>
    );
  }

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-4">
      {/* Dues I Owe */}
      <div className="card p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-1.5 text-sm font-extrabold text-ink-900">
            <QrCode size={15} className="text-brand-600" /> Payments I Owe ({owedByMe.length})
          </h3>
          <button onClick={load} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ink-900">
            <RefreshCw size={13} />
          </button>
        </div>

        {owedByMe.length === 0 ? (
          <p className="py-3 text-center text-xs text-slate-400">No direct payments due.</p>
        ) : (
          <div className="space-y-3">
            {owedByMe.map((d) => (
              <div key={d.id} className="space-y-3 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-ink-900">{d.route}</div>
                    <div className="text-[11px] text-slate-500">
                      Pay to <b>{d.payee_name}</b> · {formatDateShort(d.created_at)}
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="font-mono text-base font-extrabold text-ink-900">₹{d.amount_rupees}</div>
                    <span className={`badge ${dueBadge(d.status)}`}>{d.status}</span>
                  </div>
                </div>

                {d.status !== "CONFIRMED" && d.status !== "WAIVED" && d.payee_upi_id && (
                  <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-3">
                    <UpiQr upiId={d.payee_upi_id} name={d.payee_name} amountRupees={d.amount_rupees} />
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="text-[10px] font-bold uppercase text-slate-400">Payee UPI ID</div>
                      <div className="flex items-center gap-1.5">
                        <code className="truncate rounded-lg bg-slate-100 px-2 py-1 font-mono text-xs text-ink-900">
                          {d.payee_upi_id}
                        </code>
                        <button onClick={() => copyText(d.payee_upi_id)} className="btn-ghost px-2 py-1 text-xs">
                          <Copy size={12} /> Copy
                        </button>
                      </div>
                      <p className="text-[11px] text-slate-500">
                        Scan with any UPI app, pay ₹{d.amount_rupees}, then mark paid below.
                      </p>
                    </div>
                  </div>
                )}

                {(d.status === "DUE" || d.status === "DISPUTED") && (
                  <div className="flex flex-wrap gap-2">
                    <button
                      disabled={busy === d.id}
                      onClick={() =>
                        act(d.id, () => api(`/payments/${d.id}/mark-paid`, { body: { method: "UPI" } }), "Marked paid via UPI")
                      }
                      className="btn-primary flex-1 py-1.5 text-xs"
                    >
                      <Check size={13} /> Mark Paid (UPI)
                    </button>
                    <button
                      disabled={busy === d.id}
                      onClick={() =>
                        act(d.id, () => api(`/payments/${d.id}/mark-paid`, { body: { method: "CASH" } }), "Marked paid in Cash")
                      }
                      className="btn-ghost flex-1 py-1.5 text-xs"
                    >
                      <Banknote size={13} /> Paid Cash
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Dues Owed To Me (Host / Driver) */}
      <div className="card p-4">
        <h3 className="mb-3 flex items-center gap-1.5 text-sm font-extrabold text-ink-900">
          <Banknote size={15} className="text-emerald-600" /> Payments Owed to Me ({owedToMe.length})
        </h3>
        {owedToMe.length === 0 ? (
          <p className="py-3 text-center text-xs text-slate-400">No incoming rider dues yet.</p>
        ) : (
          <div className="space-y-2.5">
            {owedToMe.map((d) => (
              <div key={d.id} className="space-y-2 rounded-2xl border border-slate-200/80 bg-slate-50/60 p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-ink-900">
                      {d.payer_name} · <span className="font-normal text-slate-500">{d.route}</span>
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {d.method ? `Method: ${d.method}` : "Awaiting payment"} · {formatTimeShort(d.created_at)}
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="font-mono text-sm font-extrabold text-ink-900">₹{d.amount_rupees}</div>
                    <span className={`badge ${dueBadge(d.status)}`}>{d.status}</span>
                  </div>
                </div>

                {d.status !== "CONFIRMED" && d.status !== "WAIVED" && (
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      disabled={busy === d.id}
                      onClick={() =>
                        act(
                          d.id,
                          () =>
                            api(`/payments/${d.id}/confirm`, {
                              body: d.status === "DUE" ? { method: "CASH" } : {},
                            }),
                          "Payment confirmed!"
                        )
                      }
                      className="btn-primary py-1 text-xs"
                    >
                      <Check size={12} /> {d.status === "DUE" ? "Confirm Cash" : "Confirm"}
                    </button>
                    {d.status === "MARKED_PAID" && (
                      <button
                        disabled={busy === d.id}
                        onClick={() => act(d.id, () => api(`/payments/${d.id}/dispute`, { method: "POST" }), "Marked disputed")}
                        className="btn-danger py-1 text-xs"
                      >
                        <AlertTriangle size={12} /> Dispute
                      </button>
                    )}
                    <button
                      disabled={busy === d.id}
                      onClick={() => act(d.id, () => api(`/payments/${d.id}/waive`, { method: "POST" }), "Due waived")}
                      className="btn-ghost py-1 text-xs"
                    >
                      <X size={12} /> Waive
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Join requests */}
      <div className="card p-4">
        <h3 className="mb-3 flex items-center gap-1.5 text-sm font-bold text-ink-900">
          <Clock size={15} className="text-brand-600" /> My Join Requests
        </h3>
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
    </motion.div>
  );
}
