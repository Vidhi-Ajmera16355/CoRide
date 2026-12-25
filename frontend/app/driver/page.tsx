"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  ArrowLeftRight,
  BadgeCheck,
  Car,
  Compass,
  LogOut,
  Plus,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Users,
} from "lucide-react";
import { api, getToken, PLACES, rupees, setToken } from "@/lib/api";
import AuthCard from "@/components/AuthCard";
import PoolDetail from "@/components/PoolDetail";
import ProfilePanel from "@/components/ProfilePanel";
import { Avatar, formatTimeShort, policyMeta, relativeDeparture, SeatDots, statusMeta } from "@/components/ui";
import { useToast } from "@/components/Toast";

const POOL_TYPES = [
  { key: "CITY_CORRIDOR", label: "City Corridor" },
  { key: "AIRPORT_DROP", label: "Airport Drop" },
  { key: "AIRPORT_PICKUP", label: "Airport Pickup" },
  { key: "OUTSTATION", label: "Outstation" },
];

export default function DriverDashboard() {
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<any>(null);
  const [rides, setRides] = useState<any[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [f, setF] = useState({
    pool_type: "CITY_CORRIDOR",
    gender_policy: "OPEN",
    pickup: "Indiranagar 100ft Road",
    drop: "KIA Terminal 1",
    hours: 2,
    seats: 3,
    pricePerSeat: 250,
  });
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const loadMe = useCallback(async () => {
    if (!getToken()) {
      setMe(null);
      setReady(true);
      return;
    }
    try {
      setMe(await api("/me"));
    } catch {
      setToken(null);
      setMe(null);
    }
    setReady(true);
  }, []);

  const loadRides = useCallback(async () => {
    if (!me) return;
    try {
      const list = await api("/driver/rides");
      setRides(list);
      setSelected((prev) => prev || list[0]?.id || null);
    } catch (e: any) {
      toast.error("Could not load driver rides", e.message);
    }
  }, [me]);

  useEffect(() => {
    loadMe();
  }, [loadMe]);

  useEffect(() => {
    loadRides();
  }, [loadRides]);

  const stats = useMemo(() => {
    const openSeats = rides.reduce((s, r) => s + Math.max(0, r.max_seats - r.occupied_seats), 0);
    const pending = rides.reduce((s, r) => s + (r.pending_requests || 0), 0);
    const active = rides.filter((r) => ["OPEN", "LOCKED", "IN_PROGRESS"].includes(r.status)).length;
    return { total: rides.length, active, openSeats, pending };
  }, [rides]);

  const postRide = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    const start = new Date(Date.now() + f.hours * 3600_000);
    try {
      const created = await api("/pools", {
        body: {
          ride_mode: "DRIVER_RIDE",
          pool_type: f.pool_type,
          gender_policy: f.gender_policy,
          pickup_neighborhood: f.pickup,
          drop_neighborhood: f.drop,
          pickup: PLACES[f.pickup],
          drop: PLACES[f.drop],
          window_start: start.toISOString(),
          window_end: new Date(start.getTime() + 45 * 60_000).toISOString(),
          max_seats: Number(f.seats),
          base_cab_fare_paise: Math.round(Number(f.pricePerSeat) * 100),
        },
      });
      toast.success("Driver ride published!", "Passengers can now request seats.");
      setSelected(created.id);
      await loadRides();
    } catch (err: any) {
      toast.error("Could not post ride", err.message);
    } finally {
      setBusy(false);
    }
  };

  if (!ready) return null;
  if (!me) return <AuthCard onAuth={loadMe} />;

  const isDriverReady = me.role_mode === "DRIVER" && Boolean(me.vehicle);

  return (
    <div className="min-h-screen pb-14">
      <header className="sticky top-0 z-50 border-b border-slate-200/70 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-ink-900 to-ink-700 text-white shadow-md">
              <Car size={18} />
            </div>
            <div>
              <div className="text-base font-extrabold leading-none text-ink-900">CoRide Driver</div>
              <div className="mt-0.5 text-[10px] font-semibold uppercase tracking-wider text-brand-600">
                Driver Dashboard
              </div>
            </div>
          </div>

          <nav className="flex items-center gap-1.5 rounded-2xl border border-slate-200/70 bg-slate-100/80 p-1 text-xs font-bold">
            <Link href="/" className="flex items-center gap-1 rounded-xl px-3 py-1.5 text-slate-600 hover:text-ink-900">
              <Compass size={13} /> Rider
            </Link>
            <span className="flex items-center gap-1 rounded-xl bg-white px-3 py-1.5 text-ink-900 shadow-sm">
              <Car size={13} className="text-brand-600" /> Driver
            </span>
            {me.role === "ADMIN" && (
              <Link href="/admin" className="flex items-center gap-1 rounded-xl px-3 py-1.5 text-slate-600 hover:text-ink-900">
                <Shield size={13} /> Admin
              </Link>
            )}
          </nav>

          <div className="flex items-center gap-2">
            <div className="hidden items-center gap-2 rounded-full border border-slate-200/80 bg-white py-1 pl-1 pr-3 sm:flex">
              <Avatar name={me.full_name} size="sm" className="h-7 w-7 text-[11px]" />
              <span className="text-xs font-bold text-ink-900">{me.full_name}</span>
            </div>
            <button
              className="btn-ghost h-9 w-9 rounded-full p-0"
              onClick={() => {
                setToken(null);
                setMe(null);
              }}
              title="Sign out"
            >
              <LogOut size={15} />
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 pt-5 sm:px-6">
        {/* Vehicle / Driver Onboarding Banner */}
        {(!isDriverReady || showOnboarding) && (
          <div className="space-y-3">
            {!isDriverReady && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4">
                <div className="flex items-center gap-3">
                  <ShieldAlert className="text-amber-700" size={20} />
                  <div>
                    <div className="text-sm font-bold text-amber-950">Driver vehicle setup required</div>
                    <div className="text-xs text-amber-800">
                      Switch your active role to Driver and save vehicle details to post per-seat rides.
                    </div>
                  </div>
                </div>
              </div>
            )}
            <ProfilePanel
              me={{ ...me, role_mode: "DRIVER" }}
              onSaved={async () => {
                setShowOnboarding(false);
                await loadMe();
              }}
            />
          </div>
        )}

        {/* Driver KPI Strip */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            { label: "Active rides", value: stats.active, Icon: Car, tone: "bg-brand-50 text-brand-700" },
            { label: "Open seats", value: stats.openSeats, Icon: Users, tone: "bg-sky-50 text-sky-700" },
            { label: "Pending bookings", value: stats.pending, Icon: ShieldCheck, tone: "bg-amber-50 text-amber-700" },
            { label: "Total posted", value: stats.total, Icon: BadgeCheck, tone: "bg-indigo-50 text-indigo-700" },
          ].map(({ label, value, Icon, tone }) => (
            <div key={label} className="card flex items-center gap-3 px-4 py-3">
              <div className={`flex h-9 w-9 items-center justify-center rounded-xl ${tone}`}>
                <Icon size={16} />
              </div>
              <div>
                <div className="font-mono text-lg font-extrabold text-ink-900 tabular-nums">{value}</div>
                <div className="text-[11px] font-medium text-slate-500">{label}</div>
              </div>
            </div>
          ))}
        </div>

        <div className="grid gap-5 lg:grid-cols-12">
          {/* Left: Post Driver Ride + My Driver Rides */}
          <section className="space-y-4 lg:col-span-5">
            {isDriverReady && (
              <div className="card space-y-3 p-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-sm font-extrabold text-ink-900">Post a Driver Ride</h2>
                    <p className="text-[11px] text-slate-500">
                      {me.vehicle.make_model} · <span className="font-mono">{me.vehicle.plate_number}</span>
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowOnboarding((v) => !v)}
                    className="text-xs font-bold text-brand-700 hover:underline"
                  >
                    {showOnboarding ? "Hide vehicle" : "Edit vehicle"}
                  </button>
                </div>

                <form onSubmit={postRide} className="space-y-3">
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      className="input text-xs"
                      value={f.pool_type}
                      onChange={(e) => setF({ ...f, pool_type: e.target.value })}
                    >
                      {POOL_TYPES.map((t) => (
                        <option key={t.key} value={t.key}>
                          {t.label}
                        </option>
                      ))}
                    </select>
                    <select
                      className="input text-xs"
                      value={f.gender_policy}
                      onChange={(e) => setF({ ...f, gender_policy: e.target.value })}
                    >
                      <option value="OPEN">Open</option>
                      <option value="WOMEN_ONLY">Women Only</option>
                      <option value="MEN_ONLY">Men Only</option>
                    </select>
                  </div>

                  <div className="flex items-center gap-2">
                    <div className="grid flex-1 grid-cols-2 gap-2">
                      <select
                        className="input text-xs"
                        value={f.pickup}
                        onChange={(e) => setF({ ...f, pickup: e.target.value })}
                      >
                        {Object.keys(PLACES).map((k) => (
                          <option key={k}>{k}</option>
                        ))}
                      </select>
                      <select
                        className="input text-xs"
                        value={f.drop}
                        onChange={(e) => setF({ ...f, drop: e.target.value })}
                      >
                        {Object.keys(PLACES).map((k) => (
                          <option key={k}>{k}</option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="button"
                      onClick={() => setF((s) => ({ ...s, pickup: s.drop, drop: s.pickup }))}
                      className="btn-ghost h-9 w-9 shrink-0 rounded-xl p-0"
                    >
                      <ArrowLeftRight size={13} />
                    </button>
                  </div>

                  <div className="grid grid-cols-3 gap-2">
                    <label className="text-[10px] font-bold uppercase text-slate-500">
                      Departs (hrs)
                      <input
                        className="input mt-1 font-mono"
                        type="number"
                        min={1}
                        max={72}
                        value={f.hours}
                        onChange={(e) => setF({ ...f, hours: Number(e.target.value) })}
                      />
                    </label>
                    <label className="text-[10px] font-bold uppercase text-slate-500">
                      Seats (1-6)
                      <input
                        className="input mt-1 font-mono"
                        type="number"
                        min={1}
                        max={6}
                        value={f.seats}
                        onChange={(e) => setF({ ...f, seats: Number(e.target.value) })}
                      />
                    </label>
                    <label className="text-[10px] font-bold uppercase text-slate-500">
                      Price / seat (₹)
                      <input
                        className="input mt-1 font-mono"
                        type="number"
                        min={20}
                        step={10}
                        value={f.pricePerSeat}
                        onChange={(e) => setF({ ...f, pricePerSeat: Number(e.target.value) })}
                      />
                    </label>
                  </div>

                  <button type="submit" disabled={busy} className="btn-primary w-full py-2 text-xs">
                    <Plus size={14} /> {busy ? "Publishing..." : "Publish driver ride"}
                  </button>
                </form>
              </div>
            )}

            {/* Driver Rides List */}
            <div className="space-y-2.5">
              {rides.length === 0 ? (
                <div className="card p-6 text-center text-xs text-slate-500">
                  No driver rides posted yet.
                </div>
              ) : (
                rides.map((r) => {
                  const st = statusMeta(r.status);
                  const pol = policyMeta(r.gender_policy);
                  return (
                    <motion.button
                      key={r.id}
                      whileHover={{ y: -1 }}
                      onClick={() => setSelected(r.id)}
                      className={`card w-full p-3.5 text-left transition ${
                        selected === r.id ? "border-brand-500 shadow-glow" : "hover:border-brand-300"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="text-xs font-extrabold text-ink-900">
                          {r.pickup_neighborhood} → {r.drop_neighborhood}
                        </div>
                        <div className="font-mono text-sm font-extrabold text-brand-700 tabular-nums">
                          {rupees(r.per_seat_fare_paise)}/seat
                        </div>
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <span className={`badge ${st.cls}`}>{st.label}</span>
                        <span className={`badge ${pol.cls}`}>{pol.label}</span>
                        {r.pending_requests > 0 && (
                          <span className="badge bg-amber-500 text-white">
                            {r.pending_requests} pending
                          </span>
                        )}
                      </div>
                      <div className="mt-2.5 flex items-center justify-between text-[11px] text-slate-500">
                        <SeatDots occupied={r.occupied_seats} max={r.max_seats} />
                        <span>
                          {relativeDeparture(r.window_start)} · {formatTimeShort(r.window_start)}
                        </span>
                      </div>
                    </motion.button>
                  );
                })
              )}
            </div>
          </section>

          {/* Right: Selected Ride Workspace */}
          <section className="lg:col-span-7">
            {selected ? (
              <PoolDetail poolId={selected} me={me} onChanged={loadRides} />
            ) : (
              <div className="card p-10 text-center text-sm text-slate-500">
                Post or select a driver ride to manage passenger bookings, chat, and trip status.
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
