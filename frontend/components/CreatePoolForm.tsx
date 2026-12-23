"use client";
import { useState } from "react";
import { motion } from "framer-motion";
import {
  ArrowLeftRight,
  Car,
  Compass,
  Minus,
  Plane,
  PlaneLanding,
  PlaneTakeoff,
  Plus,
  Shield,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import { api, PLACES, rupees } from "@/lib/api";
import { useToast } from "./Toast";

const POOL_TYPES = [
  { key: "AIRPORT_DROP", label: "Airport Drop", Icon: PlaneTakeoff },
  { key: "AIRPORT_PICKUP", label: "Airport Pickup", Icon: PlaneLanding },
  { key: "CITY_CORRIDOR", label: "City Corridor", Icon: Car },
  { key: "OUTSTATION", label: "Outstation", Icon: Compass },
];

const POLICIES = [
  { key: "OPEN", label: "Open", desc: "Everyone", Icon: Users, active: "border-emerald-500 bg-emerald-50 text-emerald-800" },
  { key: "WOMEN_ONLY", label: "Women Only", desc: "Female KYC", Icon: ShieldCheck, active: "border-rose-500 bg-rose-50 text-rose-800" },
  { key: "MEN_ONLY", label: "Men Only", desc: "Male KYC", Icon: Shield, active: "border-indigo-500 bg-indigo-50 text-indigo-800" },
];

const HOUR_PRESETS = [2, 3, 4, 6, 24];

export default function CreatePoolForm({
  me,
  onCreated,
}: {
  me: any;
  onCreated: (id: string) => void;
}) {
  const names = Object.keys(PLACES);
  const toast = useToast();
  const [f, setF] = useState({
    pool_type: "AIRPORT_DROP",
    gender_policy: "OPEN",
    pickup: "Indiranagar 100ft Road",
    drop: "KIA Terminal 1",
    hours: 4,
    seats: 3,
    fare: 1100,
    flight: "UK-812",
  });
  const [flightInfo, setFlightInfo] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  const policyAllowed = (key: string) => {
    if (key === "OPEN") return true;
    if (!me?.kyc_verified) return false;
    if (key === "WOMEN_ONLY") return me.verified_gender === "FEMALE";
    if (key === "MEN_ONLY") return me.verified_gender === "MALE";
    return false;
  };

  const swap = () => setF((prev) => ({ ...prev, pickup: prev.drop, drop: prev.pickup }));

  const lookupFlight = async () => {
    if (!f.flight.trim()) return;
    try {
      const info = await api(`/flights/${f.flight.trim()}`);
      setFlightInfo(info);
      toast.success(`Flight ${info.flight_number}`, `${info.airline} · ${info.route} · ${info.terminal}`);
    } catch (e: any) {
      setFlightInfo(null);
      toast.error("Flight lookup failed", e.message);
    }
  };

  const submit = async () => {
    setBusy(true);
    const start = new Date(Date.now() + f.hours * 3600_000);
    try {
      const p = await api("/pools", {
        body: {
          pool_type: f.pool_type,
          gender_policy: f.gender_policy,
          pickup_neighborhood: f.pickup,
          drop_neighborhood: f.drop,
          pickup: PLACES[f.pickup],
          drop: PLACES[f.drop],
          window_start: start.toISOString(),
          window_end: new Date(start.getTime() + 45 * 60_000).toISOString(),
          flight_number: f.pool_type.startsWith("AIRPORT") ? f.flight || null : null,
          max_seats: Number(f.seats),
          base_cab_fare_paise: Math.round(Number(f.fare) * 100),
        },
      });
      toast.success("Pool published!", "Your ride is now visible to eligible co-riders.");
      onCreated(p.id);
    } catch (e: any) {
      toast.error("Could not create pool", e.message);
    } finally {
      setBusy(false);
    }
  };

  const farePaise = Math.max(1, Math.round(Number(f.fare) * 100));
  const fullSplit = Math.floor(farePaise / f.seats);

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="card space-y-4 p-4 sm:p-5"
    >
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-extrabold text-ink-900">Host a Ride Pool</h2>
          <p className="text-xs text-slate-500">Split the cab fare automatically as riders join.</p>
        </div>
        <div className="rounded-xl bg-brand-50 p-2 text-brand-700">
          <Sparkles size={16} />
        </div>
      </div>

      {/* Trip Type */}
      <div>
        <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">Trip type</div>
        <div className="grid grid-cols-2 gap-2">
          {POOL_TYPES.map(({ key, label, Icon }) => {
            const active = f.pool_type === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setF({ ...f, pool_type: key })}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs font-semibold transition-all ${
                  active
                    ? "border-brand-500 bg-brand-50 text-brand-800 shadow-sm"
                    : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                }`}
              >
                <Icon size={14} className={active ? "text-brand-600" : "text-slate-400"} />
                {label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Gender Policy */}
      <div>
        <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">Who can join</div>
        <div className="grid grid-cols-3 gap-2">
          {POLICIES.map(({ key, label, desc, Icon, active: activeCls }) => {
            const allowed = policyAllowed(key);
            const active = f.gender_policy === key;
            return (
              <button
                key={key}
                type="button"
                disabled={!allowed}
                onClick={() => setF({ ...f, gender_policy: key })}
                title={!allowed ? "Requires matching verified KYC" : undefined}
                className={`flex flex-col items-center rounded-xl border px-2 py-2.5 text-center transition-all disabled:cursor-not-allowed disabled:opacity-45 ${
                  active ? `${activeCls} shadow-sm` : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                }`}
              >
                <Icon size={14} />
                <span className="mt-1 text-[11px] font-bold leading-tight">{label}</span>
                <span className="text-[10px] opacity-70">{desc}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Route */}
      <div className="space-y-2 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3">
        <div className="flex items-center gap-2">
          <div className="flex-1 space-y-2">
            <label className="block">
              <span className="mb-0.5 block text-[10px] font-bold uppercase tracking-wider text-slate-500">
                Pickup zone
              </span>
              <select
                className="input bg-white"
                value={f.pickup}
                onChange={(e) => setF({ ...f, pickup: e.target.value })}
              >
                {names.map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="mb-0.5 block text-[10px] font-bold uppercase tracking-wider text-slate-500">
                Destination
              </span>
              <select
                className="input bg-white"
                value={f.drop}
                onChange={(e) => setF({ ...f, drop: e.target.value })}
              >
                {names.map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
          </div>
          <motion.button
            type="button"
            whileTap={{ rotate: 180, scale: 0.9 }}
            onClick={swap}
            className="btn-ghost h-9 w-9 shrink-0 rounded-full p-0"
            title="Swap pickup and drop"
          >
            <ArrowLeftRight size={14} />
          </motion.button>
        </div>
      </div>

      {/* Departure presets + Flight */}
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Departs in
          </span>
          <div className="flex flex-wrap gap-1.5">
            {HOUR_PRESETS.map((h) => (
              <button
                key={h}
                type="button"
                onClick={() => setF({ ...f, hours: h })}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${
                  f.hours === h
                    ? "bg-ink-900 text-white shadow-sm"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {h === 24 ? "+1d" : `+${h}h`}
              </button>
            ))}
          </div>
        </div>

        {f.pool_type.startsWith("AIRPORT") && (
          <div>
            <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
              Flight number
            </span>
            <div className="flex gap-1.5">
              <input
                className="input font-mono uppercase"
                value={f.flight}
                placeholder="AI-505"
                onChange={(e) => setF({ ...f, flight: e.target.value })}
              />
              <button type="button" onClick={lookupFlight} className="btn-ghost shrink-0 px-2.5" title="Lookup flight">
                <Plane size={14} />
              </button>
            </div>
            {flightInfo && (
              <p className="mt-1 text-[11px] font-medium text-sky-700">
                {flightInfo.airline} · {flightInfo.route} · {flightInfo.terminal}
              </p>
            )}
          </div>
        )}
      </div>

      {/* Seats & Fare */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Total seats
          </span>
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-2 py-1.5">
            <button
              type="button"
              onClick={() => setF({ ...f, seats: Math.max(2, f.seats - 1) })}
              className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-ink-900"
            >
              <Minus size={14} />
            </button>
            <span className="font-mono text-sm font-bold text-ink-900 tabular-nums">{f.seats}</span>
            <button
              type="button"
              onClick={() => setF({ ...f, seats: Math.min(6, f.seats + 1) })}
              className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-ink-900"
            >
              <Plus size={14} />
            </button>
          </div>
        </div>
        <label>
          <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Total cab fare (₹)
          </span>
          <input
            className="input font-mono tabular-nums"
            type="number"
            min={50}
            step={50}
            value={f.fare}
            onChange={(e) => setF({ ...f, fare: Number(e.target.value) })}
          />
        </label>
      </div>

      {/* Live Fare Split Preview */}
      <div className="rounded-2xl border border-brand-200/70 bg-gradient-to-br from-brand-50 to-emerald-50/40 p-3.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-semibold text-brand-900">Full-cab fare split</span>
          <span className="badge bg-brand-600 text-white">
            Save {Math.round((1 - 1 / f.seats) * 100)}%
          </span>
        </div>
        <div className="mt-2 flex items-baseline justify-between">
          <span className="text-xs text-brand-800/80">Per rider at {f.seats}/{f.seats} seats</span>
          <span className="font-mono text-lg font-extrabold text-brand-700 tabular-nums">
            {rupees(fullSplit)}
          </span>
        </div>
        <div className="mt-2 flex gap-1.5">
          {Array.from({ length: f.seats }).map((_, i) => {
            const count = i + 1;
            return (
              <div
                key={count}
                className="flex-1 rounded-lg bg-white/80 px-1.5 py-1 text-center text-[10px] ring-1 ring-brand-200/60"
              >
                <div className="font-semibold text-slate-500">{count}p</div>
                <div className="font-mono font-bold text-ink-900 tabular-nums">
                  ₹{Math.floor(farePaise / count / 100)}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <button type="button" className="btn-primary w-full py-2.5" disabled={busy} onClick={submit}>
        {busy ? (
          <span className="inline-flex items-center gap-2">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            Publishing pool...
          </span>
        ) : (
          <>
            <Plus size={15} /> Publish ride pool
          </>
        )}
      </button>
    </motion.div>
  );
}
