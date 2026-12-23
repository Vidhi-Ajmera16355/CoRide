"use client";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { motion } from "framer-motion";
import { AlertTriangle, ArrowLeft, CheckCircle2, Copy, MapPin, Navigation, RefreshCw, Shield } from "lucide-react";
import { api } from "@/lib/api";
import MapView from "@/components/MapView";
import { formatTimeShort, statusMeta } from "@/components/ui";
import { useToast } from "@/components/Toast";

export default function Track() {
  const { token } = useParams<{ token: string }>();
  const [t, setT] = useState<any>(null);
  const [err, setErr] = useState("");
  const toast = useToast();

  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const d = await api(`/track/${token}`);
        if (alive) {
          setT(d);
          setErr("");
        }
      } catch (e: any) {
        if (alive) setErr(e.message);
      }
    };
    tick();
    const id = setInterval(tick, 3000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [token]);

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast.success("Tracking link copied");
    } catch {
      toast.info("Copy URL from address bar");
    }
  };

  return (
    <main className="mx-auto max-w-3xl space-y-4 px-4 py-6 sm:py-8">
      <div className="flex items-center justify-between gap-3">
        <Link href="/" className="btn-ghost px-3 py-1.5 text-xs">
          <ArrowLeft size={14} /> Back to CoRide
        </Link>
        <button onClick={copyLink} className="btn-ghost px-3 py-1.5 text-xs">
          <Copy size={13} /> Share link
        </button>
      </div>

      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        className="card overflow-hidden"
      >
        {/* Safety Header */}
        <div className="border-b border-red-100 bg-gradient-to-r from-red-50 via-white to-amber-50/40 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="relative flex h-11 w-11 items-center justify-center rounded-2xl bg-red-600 text-white shadow-md shadow-red-600/25">
                <span className="absolute inset-0 animate-radar rounded-2xl bg-red-500" />
                <Navigation size={20} className="relative z-10" />
              </div>
              <div>
                <h1 className="text-lg font-extrabold tracking-tight text-ink-900">
                  Live Trip Safety Share
                </h1>
                <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-600">
                  <span className="inline-flex items-center gap-1 font-semibold text-red-600">
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-red-600" />
                    Auto-updating every 3s
                  </span>
                  {t?.mock && (
                    <span className="rounded-md bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                      SIMULATED GPS
                    </span>
                  )}
                </div>
              </div>
            </div>

            {t && (
              <span className={`badge ${statusMeta(t.status).cls}`}>
                {t.resolved ? <CheckCircle2 size={12} /> : <Shield size={12} />}
                {t.resolved ? "Resolved" : statusMeta(t.status).label}
              </span>
            )}
          </div>
        </div>

        <div className="space-y-4 p-5">
          {err && (
            <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm font-medium text-red-700">
              <AlertTriangle size={16} /> {err}
            </div>
          )}

          {!t && !err && (
            <div className="space-y-3">
              <div className="skeleton h-16 rounded-2xl" />
              <div className="skeleton h-[380px] rounded-2xl" />
            </div>
          )}

          {t && (
            <>
              <div className="grid gap-3 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-4 sm:grid-cols-3">
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                    Rider
                  </div>
                  <div className="mt-0.5 text-sm font-bold text-ink-900">{t.rider}</div>
                </div>
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                    Route
                  </div>
                  <div className="mt-0.5 text-sm font-bold text-ink-900">
                    {t.pickup_neighborhood} → {t.drop_neighborhood}
                  </div>
                </div>
                <div className="sm:text-right">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                    Last ping
                  </div>
                  <div className="mt-0.5 inline-flex items-center gap-1 font-mono text-xs font-semibold text-slate-700">
                    <RefreshCw size={11} className="text-emerald-600" />
                    {formatTimeShort(t.updated_at)}
                  </div>
                </div>
              </div>

              <MapView
                height={420}
                badge="Live cab location"
                points={[
                  { ...t.current, label: "Cab (live)", color: "#dc2626", kind: "cab", pulse: true },
                  { ...t.destination, label: t.drop_neighborhood, color: "#059669" },
                ]}
                lines={[{ from: t.current, to: t.destination, color: "#dc2626" }]}
              />

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <span className="inline-flex items-center gap-1">
                  <MapPin size={12} className="text-red-500" />
                  Lat {t.current.lat.toFixed(4)}, Lng {t.current.lng.toFixed(4)}
                </span>
                <span>CoRide token-gated safety feed</span>
              </div>
            </>
          )}
        </div>
      </motion.div>
    </main>
  );
}
