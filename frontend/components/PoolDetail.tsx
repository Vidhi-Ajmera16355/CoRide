"use client";
import { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { cellToLatLng } from "h3-js";
import {
  AlertTriangle,
  BadgeCheck,
  Building2,
  Check,
  Clock,
  Copy,
  ExternalLink,
  Flag,
  Lock,
  Navigation,
  Phone,
  Plane,
  Play,
  ShieldCheck,
  Sparkles,
  Star,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { api, PlaceResult, rupees } from "@/lib/api";
import MapView from "./MapView";
import ChatPanel from "./ChatPanel";
import PlaceInput from "./PlaceInput";
import {
  Avatar,
  formatDateShort,
  formatTimeShort,
  policyMeta,
  poolTypeMeta,
  relativeDeparture,
  SeatDots,
  SkeletonDetail,
  statusMeta,
} from "./ui";
import { useToast } from "./Toast";

const STAGES = [
  { key: "OPEN", label: "Open" },
  { key: "LOCKED", label: "Locked" },
  { key: "IN_PROGRESS", label: "En route" },
  { key: "COMPLETED", label: "Done" },
];

export default function PoolDetail({
  poolId,
  me,
  onChanged,
}: {
  poolId: string;
  me: any;
  onChanged: () => void;
}) {
  const [pool, setPool] = useState<any>(null);
  const [pax, setPax] = useState<any[]>([]);
  const [reqs, setReqs] = useState<any[]>([]);
  const [pickupPlace, setPickupPlace] = useState<PlaceResult | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [sosInfo, setSosInfo] = useState<{ url: string; emergencyContact?: string } | null>(null);
  const [sosModal, setSosModal] = useState(false);
  const [ratedUsers, setRatedUsers] = useState<Record<string, number>>({});
  const [err, setErr] = useState("");
  const toast = useToast();

  const load = useCallback(async () => {
    try {
      const [p, pa, rq] = await Promise.all([
        api(`/pools/${poolId}`),
        api(`/pools/${poolId}/passengers`),
        api(`/pools/${poolId}/requests`),
      ]);
      setPool(p);
      setPax(pa);
      setReqs(rq);
      setErr("");
    } catch (e: any) {
      setErr(e.message);
    }
  }, [poolId]);

  useEffect(() => {
    setPool(null);
    setSosInfo(null);
    setErr("");
    load();
  }, [load]);

  useEffect(() => {
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  const act = async (key: string, fn: () => Promise<any>, okTitle: string, okDesc?: string) => {
    setBusyKey(key);
    try {
      await fn();
      toast.success(okTitle, okDesc);
      await load();
      onChanged();
    } catch (e: any) {
      toast.error("Action failed", e.message);
      await load();
    } finally {
      setBusyKey(null);
    }
  };

  if (err && !pool) {
    return (
      <div className="card flex flex-col items-center justify-center p-10 text-center">
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-red-50 text-red-600">
          <AlertTriangle size={22} />
        </div>
        <h3 className="text-sm font-bold text-ink-900">Unable to load pool</h3>
        <p className="mt-1 text-xs text-slate-500">{err}</p>
      </div>
    );
  }

  if (!pool) return <SkeletonDetail />;

  const pc = cellToLatLng(pool.pickup_h3_cell);
  const dc = cellToLatLng(pool.drop_h3_cell);
  const pts = [
    { lat: pc[0], lng: pc[1], label: `${pool.pickup_neighborhood} (approx.)`, color: "#059669", pulse: true },
    { lat: dc[0], lng: dc[1], label: pool.drop_neighborhood, color: "#e11d48" },
  ];
  const mapPoints = [
    ...pts,
    ...(pool.member_pickups
      ? pool.member_pickups.map((m: any) => ({
          lat: m.lat,
          lng: m.lng,
          label: "Verified member pickup",
          color: "#2563eb",
        }))
      : []),
    ...(pool.driver_location
      ? [
          {
            lat: pool.driver_location.lat,
            lng: pool.driver_location.lng,
            label: "Live driver",
            color: "#dc2626",
            kind: "cab" as const,
            pulse: true,
          },
        ]
      : []),
  ];

  const pol = policyMeta(pool.gender_policy);
  const st = statusMeta(pool.status);
  const pType = poolTypeMeta(pool.pool_type);
  const mine = pool.my_request;
  const pending = reqs.filter((r) => r.status === "PENDING");
  const minStartSeats = pool.ride_mode === "DRIVER_RIDE" ? 1 : 2;
  const fillPct = Math.min(100, Math.round((pool.occupied_seats / pool.max_seats) * 100));
  const savingPct = Math.round((1 - pool.per_seat_fare_paise / pool.base_cab_fare_paise) * 100);
  const stageIdx =
    pool.status === "COMPLETED"
      ? 3
      : pool.status === "IN_PROGRESS"
      ? 2
      : pool.status === "LOCKED"
      ? 1
      : 0;

  const copySos = async () => {
    if (!sosInfo?.url) return;
    try {
      await navigator.clipboard.writeText(sosInfo.url);
      toast.success("Link copied", "Share it with trusted contacts.");
    } catch {
      toast.info("Copy manually", sosInfo.url);
    }
  };

  const shareLiveLocation = () => {
    if (!navigator.geolocation) {
      toast.error("Geolocation unsupported in this browser");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) =>
        act(
          "loc",
          () =>
            api(`/pools/${poolId}/location`, {
              body: { lat: pos.coords.latitude, lng: pos.coords.longitude },
            }),
          "Live location updated"
        ),
      () => toast.error("Location permission denied")
    );
  };

  return (
    <motion.div
      key={pool.id}
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
      className="space-y-4"
    >
      {/* Main Header & Route Card */}
      <div className="card overflow-hidden">
        <div className="border-b border-slate-100 bg-gradient-to-br from-white via-white to-brand-50/40 p-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {pool.ride_mode === "DRIVER_RIDE" && (
                  <span className="badge bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/80">
                    Driver ride
                  </span>
                )}
                <span className="badge bg-slate-100 text-slate-700">
                  <pType.Icon size={11} /> {pType.label}
                </span>
                <span className={`badge ${pol.cls}`}>
                  <pol.Icon size={11} /> {pol.label}
                </span>
                <span className={`badge ${st.cls}`}>{st.label}</span>
                {pool.flight_number && (
                  <span className="badge bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-200/80">
                    <Plane size={11} /> {pool.flight_number}
                    {pool.flight_delay_mins ? (
                      <span className="ml-0.5 rounded bg-amber-100 px-1 text-[10px] font-bold text-amber-800">
                        +{pool.flight_delay_mins}m
                      </span>
                    ) : null}
                  </span>
                )}
              </div>

              <h2 className="text-lg font-extrabold tracking-tight text-ink-900 sm:text-xl">
                {pool.pickup_neighborhood}
                <span className="mx-2 text-brand-500">→</span>
                {pool.drop_neighborhood}
              </h2>

              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                <span className="inline-flex items-center gap-1 font-medium text-slate-700">
                  <Clock size={12} className="text-brand-600" />
                  {formatDateShort(pool.window_start)} · {formatTimeShort(pool.window_start)} –{" "}
                  {formatTimeShort(pool.window_end)}
                </span>
                <span className="rounded-md bg-amber-50 px-2 py-0.5 text-[11px] font-bold text-amber-700">
                  {relativeDeparture(pool.window_start)}
                </span>
              </div>
            </div>

            {/* Fare callout */}
            <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 text-right shadow-sm">
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                Per seat now
              </div>
              <div className="mt-0.5 flex items-baseline justify-end gap-1.5">
                <span className="font-mono text-xl font-extrabold text-ink-900 tabular-nums">
                  {rupees(pool.per_seat_fare_paise)}
                </span>
                {savingPct > 0 && (
                  <span className="rounded-md bg-emerald-100 px-1.5 py-0.5 text-[10px] font-extrabold text-emerald-700">
                    -{savingPct}%
                  </span>
                )}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-500">
                Cab total {rupees(pool.base_cab_fare_paise)}
              </div>
              {pool.projected_per_seat_paise != null && (
                <div className="mt-1 inline-flex items-center gap-1 rounded-full bg-brand-50 px-2 py-0.5 text-[10px] font-bold text-brand-700">
                  <Sparkles size={10} /> {rupees(pool.projected_per_seat_paise)} if +1 joins
                </div>
              )}
            </div>
          </div>

          {/* Seat fill bar + Trip stage stepper */}
          <div className="mt-5 grid gap-4 border-t border-slate-100 pt-4 sm:grid-cols-2">
            <div>
              <div className="mb-1.5 flex items-center justify-between text-xs">
                <span className="inline-flex items-center gap-1.5 font-semibold text-slate-700">
                  <Users size={13} className="text-brand-600" />
                  Seats filled ({pool.occupied_seats}/{pool.max_seats})
                </span>
                <SeatDots occupied={pool.occupied_seats} max={pool.max_seats} />
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${fillPct}%` }}
                  transition={{ type: "spring", stiffness: 120, damping: 20 }}
                  className="h-full rounded-full bg-gradient-to-r from-brand-500 to-emerald-400"
                />
              </div>
            </div>

            <div className="flex items-center gap-1">
              {STAGES.map((s, i) => {
                const done = i <= stageIdx;
                return (
                  <div key={s.key} className="flex flex-1 flex-col items-center">
                    <div className="flex w-full items-center">
                      <div
                        className={`h-1.5 flex-1 rounded-full transition-colors ${
                          done ? "bg-brand-500" : "bg-slate-200"
                        }`}
                      />
                    </div>
                    <span
                      className={`mt-1 text-[10px] font-bold ${
                        i === stageIdx ? "text-brand-700" : done ? "text-slate-600" : "text-slate-400"
                      }`}
                    >
                      {s.label}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Map */}
        <div className="p-4 sm:p-5">
          <MapView
            points={mapPoints}
            lines={[{ from: pts[0], to: pts[1], color: "#059669" }]}
            height={230}
            badge={
              pool.is_member
                ? "Exact member pickups unlocked"
                : "Privacy protected · ~1 km H3 zone"
            }
          />
          {!pool.is_member && (
            <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-500">
              <Lock size={11} className="text-slate-400" />
              Exact pickup pin is only revealed after mutual approval from existing members.
            </p>
          )}
        </div>
      </div>

      {/* Co-passenger Trust Profiles */}
      <div className="card p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-extrabold text-ink-900">
            <ShieldCheck size={16} className="text-brand-600" />
            Verified Co-Passengers ({pax.length})
          </h3>
          <span className="text-[11px] font-medium text-slate-400">Masked phones only</span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          {pax.map((p, idx) => (
            <motion.div
              key={p.user_id}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: idx * 0.05 }}
              className="group rounded-2xl border border-slate-200/80 bg-slate-50/50 p-3.5 transition-all hover:border-brand-300 hover:bg-white hover:shadow-sm"
            >
              <div className="flex items-start gap-3">
                <div className="relative">
                  <Avatar name={p.full_name} size="md" />
                  {p.kyc_verified && (
                    <span
                      className="absolute -bottom-0.5 -right-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-emerald-500 text-white ring-2 ring-white"
                      title="KYC Verified"
                    >
                      <Check size={9} strokeWidth={3.5} />
                    </span>
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="truncate text-sm font-bold text-ink-900">{p.full_name}</span>
                    {p.is_creator && (
                      <span className="badge bg-ink-900 text-white">Host</span>
                    )}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className="badge bg-amber-50 text-amber-800 ring-1 ring-amber-200/60">
                      <Star size={10} className="fill-amber-500 text-amber-500" />
                      {p.avg_rating.toFixed(1)}
                    </span>
                    <span className="badge bg-slate-100 text-slate-600">{p.completed_trips} trips</span>
                    {p.verified_gender && (
                      <span className="badge bg-slate-100 text-slate-600">{p.verified_gender}</span>
                    )}
                    {p.org_badge && (
                      <span className="badge bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200/60">
                        <Building2 size={10} /> {p.org_badge}
                      </span>
                    )}
                  </div>
                </div>
              </div>
              {p.bio && <p className="mt-2.5 text-xs leading-relaxed text-slate-600">{p.bio}</p>}
              {(p.phone || p.phone_masked) && (
                <div className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-white px-2 py-1 font-mono text-[11px] text-slate-600 ring-1 ring-slate-200/70">
                  <Phone size={10} /> {p.phone || p.phone_masked}
                </div>
              )}
              {pool.is_creator && pool.status === "IN_PROGRESS" && p.user_id !== me.id && !p.no_show && (
                <button
                  onClick={() =>
                    act(
                      `ns-${p.user_id}`,
                      () => api(`/pools/${poolId}/no-show/${p.user_id}`, { method: "POST" }),
                      "Marked no-show"
                    )
                  }
                  className="ml-2 mt-2 rounded-lg bg-amber-50 px-2 py-1 text-[10px] font-bold text-amber-800 hover:bg-amber-100"
                >
                  Mark No-Show
                </button>
              )}
              {pool.is_member && pool.status === "COMPLETED" && p.user_id !== me.id && (
                <div className="mt-2 flex items-center gap-1">
                  <span className="text-[10px] font-semibold text-slate-500 mr-1">Rate:</span>
                  {[1, 2, 3, 4, 5].map((sc) => (
                    <button
                      key={sc}
                      disabled={Boolean(ratedUsers[p.user_id])}
                      onClick={() =>
                        act(
                          `rate-${p.user_id}`,
                          async () => {
                            await api(`/pools/${poolId}/ratings`, {
                              body: { ratee_id: p.user_id, score: sc },
                            });
                            setRatedUsers((prev) => ({ ...prev, [p.user_id]: sc }));
                          },
                          `Rated ${p.full_name} ${sc}★`
                        )
                      }
                      className="p-0.5 text-amber-400 hover:scale-110 disabled:opacity-60"
                    >
                      <Star
                        size={13}
                        className={(ratedUsers[p.user_id] || 0) >= sc ? "fill-amber-400" : ""}
                      />
                    </button>
                  ))}
                </div>
              )}
            </motion.div>
          ))}
        </div>
      </div>

      {/* Request to join bar (non-members) */}
      {!pool.is_member && (
        <div className="card border-brand-200/80 bg-gradient-to-r from-brand-50/80 via-white to-sky-50/50 p-4 sm:p-5">
          {mine && mine.status !== "REJECTED" && mine.status !== "CANCELLED" && mine.status !== "EXPIRED" ? (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
                  <Clock size={18} />
                </div>
                <div>
                  <div className="text-sm font-bold text-ink-900">
                    Request status: {statusMeta(mine.status).label}
                  </div>
                  <div className="text-xs text-slate-500">
                    Waiting for existing pool members to mutually approve your seat.
                  </div>
                </div>
              </div>
              {mine.status === "PENDING" && (
                <button
                  className="btn-ghost"
                  disabled={busyKey === "cancel"}
                  onClick={() =>
                    act(
                      "cancel",
                      () => api(`/pools/${poolId}/requests/${mine.id}/cancel`, { method: "POST" }),
                      "Request cancelled"
                    )
                  }
                >
                  Cancel request
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-3">
              <div>
                <h3 className="flex items-center gap-1.5 text-sm font-extrabold text-ink-900">
                  <UserPlus size={15} className="text-brand-600" /> Request a Seat
                </h3>
                <p className="text-xs text-slate-500">
                  Detour must stay within 15 mins. Fare drops to{" "}
                  <b className="text-brand-700">{rupees(pool.projected_per_seat_paise)}</b> once approved.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2.5">
                <div className="flex-1 sm:max-w-[280px]">
                  <PlaceInput
                    value={pickupPlace}
                    onChange={setPickupPlace}
                    allowCurrentLocation
                    placeholder="Search your pickup..."
                  />
                </div>
                <button
                  className="btn-primary px-5"
                  disabled={!pickupPlace || pool.occupied_seats >= pool.max_seats || busyKey === "req"}
                  onClick={() =>
                    pickupPlace &&
                    act(
                      "req",
                      () =>
                        api(`/pools/${poolId}/requests`, {
                          body: { pickup: { lat: pickupPlace.lat, lng: pickupPlace.lng } },
                        }),
                      "Request sent!",
                      "Pool members will review your profile shortly."
                    )
                  }
                >
                  {busyKey === "req" ? "Sending..." : pool.occupied_seats >= pool.max_seats ? "Pool full" : "Request to join"}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pending Join Requests Queue */}
      <AnimatePresence>
        {pending.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            className="card border-amber-200/80 p-4 sm:p-5"
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="flex items-center gap-2 text-sm font-extrabold text-ink-900">
                <span className="flex h-5 min-w-5 items-center justify-center rounded-full bg-amber-500 px-1.5 text-[11px] font-bold text-white">
                  {pending.length}
                </span>
                Pending Join Requests
              </h3>
              <span className="text-[11px] text-slate-400">Mutual approval required</span>
            </div>

            <div className="space-y-2.5">
              {pending.map((r) => {
                const pct = Math.min(100, Math.round((r.approvals_count / Math.max(1, r.approvals_needed)) * 100));
                const detourCls =
                  r.detour_eta_mins <= 5
                    ? "bg-emerald-50 text-emerald-700"
                    : r.detour_eta_mins <= 11
                    ? "bg-amber-50 text-amber-700"
                    : "bg-red-50 text-red-700";
                return (
                  <div
                    key={r.request_id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200/80 bg-slate-50/60 p-3.5"
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <Avatar name={r.full_name} size="md" />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-sm font-bold text-ink-900">{r.full_name}</span>
                          {r.kyc_verified && <BadgeCheck size={14} className="text-emerald-600" />}
                          <span className={`badge ${detourCls}`}>+{r.detour_eta_mins}m detour</span>
                        </div>
                        <div className="mt-0.5 text-xs text-slate-500">
                          {r.verified_gender} · {r.avg_rating.toFixed(1)}★ · {r.completed_trips} trips
                          {r.org_badge ? ` · ${r.org_badge}` : ""}
                        </div>
                        <div className="mt-2 flex items-center gap-2">
                          <div className="h-1.5 w-28 overflow-hidden rounded-full bg-slate-200">
                            <div
                              className="h-full rounded-full bg-brand-500 transition-all"
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                          <span className="text-[11px] font-semibold text-slate-600 tabular-nums">
                            {r.approvals_count}/{r.approvals_needed} approvals
                          </span>
                        </div>
                      </div>
                    </div>

                    {pool.is_member && r.user_id !== me.id && (
                      <div className="flex gap-2">
                        <button
                          className="btn-primary px-3 py-1.5 text-xs"
                          disabled={r.approved_by_me || busyKey === `app-${r.request_id}`}
                          onClick={() =>
                            act(
                              `app-${r.request_id}`,
                              () => api(`/pools/${poolId}/requests/${r.request_id}/approve`, { method: "POST" }),
                              "Approved!",
                              "Seat & fare ledger updated automatically."
                            )
                          }
                        >
                          <Check size={13} /> {r.approved_by_me ? "Approved" : "Approve"}
                        </button>
                        <button
                          className="btn-ghost px-3 py-1.5 text-xs"
                          disabled={busyKey === `rej-${r.request_id}`}
                          onClick={() =>
                            act(
                              `rej-${r.request_id}`,
                              () => api(`/pools/${poolId}/requests/${r.request_id}/reject`, { method: "POST" }),
                              "Request rejected"
                            )
                          }
                        >
                          <X size={13} /> Reject
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Member Workspace: Live Chat + Safety & Ride Controls */}
      {pool.is_member && (
        <div className="space-y-4">
          <ChatPanel
            poolId={poolId}
            meId={me.id}
            onPoolEvent={() => {
              load();
              onChanged();
            }}
          />

          <div className="card space-y-3 p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold text-ink-900">Ride & Safety Controls</h3>
              <span className="text-[11px] text-slate-400">Real-time events broadcast to chat</span>
            </div>

            <div className="flex flex-wrap gap-2">
              <button className="btn-danger" onClick={() => setSosModal(true)}>
                <AlertTriangle size={14} /> Trigger SOS
              </button>

              {pool.is_creator &&
                ["OPEN", "LOCKED", "PENDING_APPROVAL"].includes(pool.status) &&
                pool.occupied_seats >= minStartSeats && (
                  <button
                    className="btn-dark"
                    disabled={busyKey === "start"}
                    onClick={() =>
                      act(
                        "start",
                        () => api(`/pools/${poolId}/start`, { method: "POST" }),
                        "Ride started!",
                        "Fare is now locked."
                      )
                    }
                  >
                    <Play size={14} /> Start ride
                  </button>
                )}

              {pool.is_creator && pool.status === "IN_PROGRESS" && (
                <>
                  <button className="btn-ghost" disabled={busyKey === "loc"} onClick={shareLiveLocation}>
                    <Navigation size={14} className="text-brand-600" /> Broadcast GPS
                  </button>
                  <button
                    className="btn-primary"
                    disabled={busyKey === "complete"}
                    onClick={() =>
                      act(
                        "complete",
                        () => api(`/pools/${poolId}/complete`, { method: "POST" }),
                        "Ride completed!",
                        "Direct Cash/UPI dues created in Payments."
                      )
                    }
                  >
                    <Flag size={14} /> Complete ride
                  </button>
                </>
              )}

              {!pool.is_creator && ["OPEN", "LOCKED", "PENDING_APPROVAL"].includes(pool.status) && (
                <button
                  className="btn-ghost"
                  disabled={busyKey === "leave"}
                  onClick={() =>
                    act("leave", () => api(`/pools/${poolId}/leave`, { method: "POST" }), "You left the ride")
                  }
                >
                  Leave ride
                </button>
              )}

              {pool.is_creator && ["OPEN", "LOCKED", "PENDING_APPROVAL", "IN_PROGRESS"].includes(pool.status) && (
                <button
                  className="btn-ghost text-red-700 hover:bg-red-50"
                  disabled={busyKey === "cancel-ride"}
                  onClick={() =>
                    act("cancel-ride", () => api(`/pools/${poolId}/cancel`, { method: "POST" }), "Ride cancelled")
                  }
                >
                  Cancel ride
                </button>
              )}
            </div>

            <AnimatePresence>
              {sosInfo && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  className="overflow-hidden"
                >
                  <div className="space-y-2 rounded-xl border border-red-200 bg-red-50 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-red-900">
                      <span className="font-bold">Emergency Helpline: 112 (India)</span>
                      {sosInfo.emergencyContact && (
                        <span className="font-mono">Emergency contact: {sosInfo.emergencyContact}</span>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex min-w-0 items-center gap-2 text-xs text-red-900">
                        <span className="h-2 w-2 animate-pulse rounded-full bg-red-600" />
                        <span className="truncate font-mono font-semibold">{sosInfo.url}</span>
                      </div>
                      <div className="flex gap-1.5">
                        <button onClick={copySos} className="btn-ghost px-2.5 py-1 text-xs">
                          <Copy size={12} /> Copy
                        </button>
                        <a
                          href={sosInfo.url}
                          target="_blank"
                          rel="noreferrer"
                          className="btn-danger px-2.5 py-1 text-xs"
                        >
                          <ExternalLink size={12} /> Track live
                        </a>
                      </div>
                    </div>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      )}

      {/* SOS Confirmation Modal */}
      <AnimatePresence>
        {sosModal && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setSosModal(false)}
            className="fixed inset-0 z-[1000] flex items-center justify-center bg-ink-900/50 p-4 backdrop-blur-sm"
          >
            <motion.div
              initial={{ opacity: 0, scale: 0.92, y: 12 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.92, y: 12 }}
              transition={{ type: "spring", stiffness: 420, damping: 30 }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-sm rounded-3xl border border-red-100 bg-white p-6 shadow-2xl"
            >
              <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-red-100 text-red-600">
                <Navigation size={22} />
              </div>
              <h3 className="text-lg font-extrabold text-ink-900">Trigger SOS Alert?</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-slate-600">
                This alerts all co-riders in group chat and generates a live trip tracking link you
                can share with emergency contacts.
              </p>
              <div className="mt-5 flex gap-2.5">
                <button className="btn-ghost flex-1" onClick={() => setSosModal(false)}>
                  Cancel
                </button>
                <button
                  className="btn-danger flex-1"
                  disabled={busyKey === "sos"}
                  onClick={async () => {
                    setSosModal(false);
                    await act(
                      "sos",
                      async () => {
                        const r = await api(`/pools/${poolId}/sos`, { body: {} });
                        setSosInfo({
                          url: `${window.location.origin}${r.track_url}`,
                          emergencyContact: r.emergency_contact,
                        });
                      },
                      "SOS alert broadcast",
                      "Live tracking link (expires in 24h) is ready."
                    );
                  }}
                >
                  <AlertTriangle size={14} /> Send SOS
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}
