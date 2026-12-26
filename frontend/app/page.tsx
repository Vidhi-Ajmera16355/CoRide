"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeftRight,
  BadgeCheck,
  Car,
  Compass,
  LogOut,
  MapPin,
  Plane,
  Plus,
  Search,
  Shield,
  ShieldAlert,
  Sparkles,
  Star,
  User,
  Users,
  Wallet,
} from "lucide-react";
import { api, logoutSession, PlaceResult, rupees } from "@/lib/api";
import AuthCard from "@/components/AuthCard";
import CreatePoolForm from "@/components/CreatePoolForm";
import PaymentsPanel from "@/components/PaymentsPanel";
import PlaceInput from "@/components/PlaceInput";
import PoolDetail from "@/components/PoolDetail";
import ProfilePanel from "@/components/ProfilePanel";
import {
  Avatar,
  formatTimeShort,
  policyMeta,
  poolTypeMeta,
  relativeDeparture,
  SeatDots,
  SkeletonPoolCard,
} from "@/components/ui";
import { useToast } from "@/components/Toast";

const POOL_TYPE_FILTERS = [
  { value: "", label: "All trips" },
  { value: "AIRPORT_DROP", label: "Airport drop" },
  { value: "AIRPORT_PICKUP", label: "Airport pickup" },
  { value: "CITY_CORRIDOR", label: "City corridor" },
  { value: "OUTSTATION", label: "Outstation" },
];

type TabKey = "browse" | "mine" | "create" | "wallet" | "profile";

function PoolCard({
  p,
  active,
  index,
  onClick,
}: {
  p: any;
  active: boolean;
  index: number;
  onClick: () => void;
}) {
  const pol = policyMeta(p.gender_policy);
  const pt = poolTypeMeta(p.pool_type);
  const saving = Math.round((1 - p.per_seat_fare_paise / p.base_cab_fare_paise) * 100);

  return (
    <motion.button
      layout
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.96 }}
      transition={{ delay: Math.min(index * 0.04, 0.24), type: "spring", stiffness: 360, damping: 30 }}
      whileHover={{ y: -2 }}
      whileTap={{ scale: 0.99 }}
      onClick={onClick}
      className={`group relative w-full overflow-hidden rounded-2xl border p-4 text-left transition-all duration-200 ${
        active
          ? "border-brand-500 bg-white shadow-glow"
          : "border-slate-200/85 bg-white/95 shadow-soft hover:border-brand-300 hover:shadow-card"
      }`}
    >
      {/* Active left accent bar */}
      {active && (
        <motion.span
          layoutId="active-pool-bar"
          className="absolute bottom-3 left-0 top-3 w-1 rounded-r-full bg-gradient-to-b from-brand-400 to-brand-600"
        />
      )}

      {/* Route + Fare row */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          {/* Vertical route connector */}
          <div className="mt-1.5 flex flex-col items-center">
            <span className="h-2.5 w-2.5 rounded-full bg-brand-500 ring-4 ring-brand-100" />
            <span className="my-1 h-4 w-px border-l border-dashed border-slate-300" />
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500 ring-4 ring-rose-100" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[13px] font-bold text-ink-900">{p.pickup_neighborhood}</div>
            <div className="mt-2.5 truncate text-[13px] font-bold text-ink-900">{p.drop_neighborhood}</div>
          </div>
        </div>

        <div className="shrink-0 text-right">
          <div className="font-mono text-base font-extrabold text-ink-900 tabular-nums">
            {rupees(p.per_seat_fare_paise)}
          </div>
          {p.projected_per_seat_paise != null ? (
            <div className="mt-0.5 text-[10px] font-bold text-brand-700 tabular-nums">
              {rupees(p.projected_per_seat_paise)} w/ you
            </div>
          ) : (
            saving > 0 && (
              <div className="mt-0.5 text-[10px] font-bold text-emerald-600">-{saving}% split</div>
            )
          )}
        </div>
      </div>

      {/* Pills */}
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <span className={`badge ${p.ride_mode === "DRIVER_RIDE" ? "bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/80" : "bg-slate-100 text-slate-700"}`}>
          <pt.Icon size={10} /> {p.ride_mode === "DRIVER_RIDE" ? "Driver ride" : pt.label}
        </span>
        <span className={`badge ${pol.cls}`}>
          <pol.Icon size={10} /> {pol.label}
        </span>
        {p.flight_number && (
          <span className="badge bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-200/80">
            <Plane size={10} /> {p.flight_number}
          </span>
        )}
        {p.detour_eta_mins != null && (
          <span className="badge bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-200/70">
            +{p.detour_eta_mins}m detour
          </span>
        )}
      </div>

      {/* Footer: host + seats + time */}
      <div className="mt-3 flex items-center justify-between gap-2 border-t border-slate-100 pt-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <Avatar name={p.creator_name} size="sm" className="h-6 w-6 text-[10px]" />
          <div className="flex min-w-0 items-center gap-1 text-[11px] text-slate-600">
            <span className="truncate font-semibold text-slate-800">{p.creator_name}</span>
            {p.creator_kyc_verified && <BadgeCheck size={12} className="shrink-0 text-emerald-600" />}
            <span className="inline-flex items-center gap-0.5 text-amber-600">
              <Star size={10} className="fill-amber-400 text-amber-400" />
              {Number(p.creator_rating || 5).toFixed(1)}
            </span>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2.5">
          <SeatDots occupied={p.occupied_seats} max={p.max_seats} />
          <span className="text-[11px] font-semibold text-slate-500 tabular-nums">
            {relativeDeparture(p.window_start)} · {formatTimeShort(p.window_start)}
          </span>
        </div>
      </div>
    </motion.button>
  );
}

export default function Home() {
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<any>(null);
  const [tab, setTab] = useState<TabKey>("browse");
  const [pools, setPools] = useState<any[]>([]);
  const [mine, setMine] = useState<any[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [searching, setSearching] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [pickupPlace, setPickupPlace] = useState<PlaceResult | null>(null);
  const [dropPlace, setDropPlace] = useState<PlaceResult | null>(null);
  const [poolTypeFilter, setPoolTypeFilter] = useState("");
  const [searched, setSearched] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [phoneInput, setPhoneInput] = useState("");
  const [savingPhone, setSavingPhone] = useState(false);
  const [kycOpen, setKycOpen] = useState(false);
  const [kycForm, setKycForm] = useState({ gender: "FEMALE", document_type: "GOVT_ID", document_data: "" });
  const detailRef = useRef<HTMLDivElement>(null);
  const toast = useToast();

  const loadMe = useCallback(async () => {
    try {
      setMe(await api("/me", { retryAuth: true }));
    } catch {
      setMe(null);
    }
    setReady(true);
  }, []);

  useEffect(() => {
    loadMe();
  }, [loadMe]);

  const loadPools = useCallback(async () => {
    if (!me) return;
    setLoadingList(true);
    setSearched(false);
    try {
      const [all, my] = await Promise.all([api("/pools"), api("/me/pools")]);
      setPools(all);
      setMine(my);
      setSelected((prev) => prev || all[0]?.id || my[0]?.id || null);
    } catch (e: any) {
      toast.error("Could not load pools", e.message);
    } finally {
      setLoadingList(false);
    }
  }, [me]);

  useEffect(() => {
    loadPools();
  }, [loadPools]);

  const runSearch = async (overrideType?: string) => {
    if (!pickupPlace || !dropPlace) {
      toast.error("Select pickup and drop", "Search and select real places first.");
      return;
    }
    const ptype = overrideType !== undefined ? overrideType : poolTypeFilter;
    setSearching(true);
    try {
      const res = await api("/pools/search", {
        body: {
          pickup: { lat: pickupPlace.lat, lng: pickupPlace.lng },
          drop: { lat: dropPlace.lat, lng: dropPlace.lng },
          pool_type: ptype || null,
        },
      });
      setPools(res);
      setSearched(true);
      if (res.length === 0) toast.info("No exact H3 matches", "Try another route or reset to see all pools.");
      else toast.success(`Found ${res.length} matching pool${res.length > 1 ? "s" : ""}`);
    } catch (e: any) {
      toast.error("Search failed", e.message);
    } finally {
      setSearching(false);
    }
  };

  const savePhone = async () => {
    setSavingPhone(true);
    try {
      await api("/me", { method: "PATCH", body: { phone: phoneInput } });
      toast.success("Phone saved", "Encrypted and visible only to confirmed co-riders.");
      setPhoneInput("");
      await loadMe();
    } catch (e: any) {
      toast.error("Invalid phone", e.message);
    } finally {
      setSavingPhone(false);
    }
  };

  const submitKyc = async () => {
    if (kycForm.document_data.trim().length < 16) {
      toast.error("ID document required", "Upload an ID image/PDF or enter a valid document reference.");
      return;
    }
    setVerifying(true);
    try {
      await api("/kyc/submit", { body: kycForm });
      toast.success("KYC submitted for admin review", "Gender-restricted pools remain locked until approved.");
      setKycOpen(false);
      await loadMe();
    } catch (e: any) {
      toast.error("Submission failed", e.message);
    } finally {
      setVerifying(false);
    }
  };

  const selectPool = (id: string) => {
    setSelected(id);
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      setTimeout(() => detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
    }
  };

  const stats = useMemo(() => {
    const openSeats = pools.reduce((acc, p) => acc + Math.max(0, p.max_seats - p.occupied_seats), 0);
    const bestSaving = pools.reduce((best, p) => {
      const next = p.projected_per_seat_paise;
      if (!next) return best;
      const pct = Math.round((1 - next / p.base_cab_fare_paise) * 100);
      return Math.max(best, pct);
    }, 0);
    return { count: pools.length, openSeats, myCount: mine.length, bestSaving };
  }, [pools, mine]);

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-500 to-brand-600 text-white shadow-lg shadow-brand-500/30">
            <Car size={22} className="animate-bounce" />
          </div>
          <span className="text-xs font-semibold tracking-wider text-slate-400 uppercase">Loading CoRide…</span>
        </div>
      </div>
    );
  }

  if (!me) return <AuthCard onAuth={loadMe} />;

  const list = tab === "mine" ? mine : pools;
  const TABS: { key: TabKey; label: string; Icon: any; count?: number }[] = [
    { key: "browse", label: "Discover", Icon: Compass, count: pools.length },
    { key: "mine", label: "My Rides", Icon: Users, count: mine.length },
    { key: "create", label: "Host", Icon: Plus },
    { key: "wallet", label: "Payments", Icon: Wallet },
    { key: "profile", label: "Profile", Icon: User },
  ];

  return (
    <div className="min-h-screen pb-14">
      {/* Sticky Frosted Header */}
      <header className="sticky top-0 z-50 border-b border-slate-200/70 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <button
            onClick={() => {
              setTab("browse");
              loadPools();
            }}
            className="flex items-center gap-2.5 text-left"
          >
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-600 text-white shadow-md shadow-brand-500/25">
              <Car size={18} />
            </div>
            <div className="hidden sm:block">
              <div className="text-base font-extrabold leading-none tracking-tight text-ink-900">CoRide</div>
              <div className="mt-0.5 text-[10px] font-semibold uppercase tracking-wider text-brand-600">
                Bengaluru Pooling
              </div>
            </div>
          </button>

          {/* Desktop Center Nav Tabs */}
          <nav className="hidden items-center gap-1 rounded-2xl border border-slate-200/70 bg-slate-100/80 p-1 md:flex">
            {TABS.map(({ key, label, Icon, count }) => {
              const active = tab === key;
              return (
                <button
                  key={key}
                  onClick={() => setTab(key)}
                  className={`relative z-10 flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-bold transition-colors ${
                    active ? "text-ink-900" : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="nav-tab-pill"
                      transition={{ type: "spring", stiffness: 450, damping: 34 }}
                      className="absolute inset-0 -z-10 rounded-xl bg-white shadow-sm"
                    />
                  )}
                  <Icon size={13} className={active ? "text-brand-600" : ""} />
                  {label}
                  {count !== undefined && count > 0 && (
                    <span
                      className={`ml-0.5 rounded-full px-1.5 py-0.2 text-[10px] font-bold tabular-nums ${
                        active ? "bg-brand-50 text-brand-700" : "bg-slate-200/80 text-slate-600"
                      }`}
                    >
                      {count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {/* Profile & Dashboard Switcher */}
          <div className="flex items-center gap-2">
            <Link href="/driver" className="btn-ghost hidden px-3 py-1.5 text-xs sm:inline-flex">
              <Car size={13} className="text-brand-600" /> Driver
            </Link>
            {me.role === "ADMIN" && (
              <Link href="/admin" className="btn-ghost hidden px-3 py-1.5 text-xs sm:inline-flex">
                <Shield size={13} className="text-rose-600" /> Admin
              </Link>
            )}
            <button
              onClick={() => setTab("profile")}
              className="flex items-center gap-2 rounded-full border border-slate-200/80 bg-white py-1 pl-1 pr-3 shadow-sm transition hover:border-brand-300"
            >
              <Avatar name={me.full_name} size="sm" className="h-7 w-7 text-[11px]" />
              <div className="hidden text-left sm:block">
                <div className="text-xs font-bold leading-none text-ink-900">{me.full_name}</div>
                <div className="mt-0.5 text-[10px] font-semibold">
                  {me.kyc_verified ? (
                    <span className="inline-flex items-center gap-0.5 text-emerald-600">
                      <BadgeCheck size={10} /> KYC {me.verified_gender}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-0.5 text-amber-600">
                      <ShieldAlert size={10} /> Unverified
                    </span>
                  )}
                </div>
              </div>
            </button>
            <button
              className="btn-ghost h-9 w-9 rounded-full p-0"
              title="Sign out"
              onClick={async () => {
                await logoutSession();
                setMe(null);
                setSelected(null);
                toast.info("Signed out");
              }}
            >
              <LogOut size={15} />
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 pt-5 sm:px-6">
        {/* Mobile Tabs */}
        <div className="mb-4 flex gap-1 overflow-x-auto rounded-2xl bg-slate-200/70 p-1 md:hidden">
          {TABS.map(({ key, label, Icon }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`flex flex-1 items-center justify-center gap-1 rounded-xl px-2.5 py-2 text-xs font-bold transition ${
                tab === key ? "bg-white text-ink-900 shadow-sm" : "text-slate-600"
              }`}
            >
              <Icon size={13} /> {label}
            </button>
          ))}
        </div>

        {/* Phone Collection Onboarding Banner (after Google Signup) */}
        <AnimatePresence>
          {me.needs_phone && (
            <motion.div
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, height: 0 }}
              className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-brand-200 bg-brand-50/70 p-4 shadow-sm"
            >
              <div>
                <div className="text-sm font-bold text-ink-900">Add your phone number</div>
                <div className="text-xs text-slate-600">
                  Stored encrypted and shared only with confirmed riders/drivers on your trips.
                </div>
              </div>
              <div className="flex items-center gap-2">
                <input
                  className="input w-48 bg-white text-xs"
                  placeholder="+91 98765 43210"
                  value={phoneInput}
                  onChange={(e) => setPhoneInput(e.target.value)}
                />
                <button disabled={savingPhone || !phoneInput.trim()} onClick={savePhone} className="btn-primary py-1.5 text-xs">
                  {savingPhone ? "Saving..." : "Save phone"}
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* KYC Verification Banner */}
        <AnimatePresence>
          {!me.kyc_verified && (
            <motion.div
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, height: 0 }}
              className="mb-5 rounded-2xl border border-amber-200 bg-gradient-to-r from-amber-50 via-amber-50/70 to-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
                    <ShieldAlert size={18} />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-amber-950">
                      {me.kyc_status === "PENDING"
                        ? "Verification pending admin review"
                        : me.kyc_status === "REJECTED"
                        ? "Verification rejected — please resubmit"
                        : "Identity verification required for restricted pools"}
                    </div>
                    <div className="text-xs text-amber-800/80">
                      Women-only and Men-only rides remain locked until an admin reviews your ID. Documents are deleted after review.
                    </div>
                  </div>
                </div>
                {me.kyc_status !== "PENDING" && (
                  <button className="btn-dark py-1.5 text-xs" onClick={() => setKycOpen((v) => !v)}>
                    {kycOpen ? "Close" : "Submit ID for review"}
                  </button>
                )}
              </div>

              {kycOpen && me.kyc_status !== "PENDING" && (
                <div className="mt-3 grid gap-2.5 border-t border-amber-200/70 pt-3 sm:grid-cols-4">
                  <select
                    className="input bg-white text-xs"
                    value={kycForm.gender}
                    onChange={(e) => setKycForm({ ...kycForm, gender: e.target.value })}
                  >
                    <option value="FEMALE">Female</option>
                    <option value="MALE">Male</option>
                    <option value="OTHER">Other</option>
                  </select>
                  <select
                    className="input bg-white text-xs"
                    value={kycForm.document_type}
                    onChange={(e) => setKycForm({ ...kycForm, document_type: e.target.value })}
                  >
                    <option value="GOVT_ID">Govt ID</option>
                    <option value="AADHAAR">Aadhaar</option>
                    <option value="PASSPORT">Passport</option>
                    <option value="DRIVING_LICENSE">Driving License</option>
                  </select>
                  <input
                    type="file"
                    accept="image/*,.pdf"
                    className="input bg-white text-xs file:mr-2 file:rounded-lg file:border-0 file:bg-slate-100 file:px-2 file:py-1 file:text-xs file:font-semibold"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      const reader = new FileReader();
                      reader.onload = () => setKycForm((f) => ({ ...f, document_data: String(reader.result || "") }));
                      reader.readAsDataURL(file);
                    }}
                  />
                  <button className="btn-primary text-xs" disabled={verifying} onClick={submitKyc}>
                    {verifying ? "Submitting..." : "Submit for review"}
                  </button>
                </div>
              )}
            </motion.div>
          )}
        </AnimatePresence>

        {/* Compact KPI Strip */}
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4"
        >
          {[
            { label: "Eligible pools", value: stats.count, Icon: Compass, tone: "text-brand-600 bg-brand-50" },
            { label: "Open seats", value: stats.openSeats, Icon: Users, tone: "text-sky-600 bg-sky-50" },
            { label: "My active rides", value: stats.myCount, Icon: Car, tone: "text-indigo-600 bg-indigo-50" },
            {
              label: "Max split savings",
              value: stats.bestSaving ? `${stats.bestSaving}%` : "—",
              Icon: Sparkles,
              tone: "text-emerald-600 bg-emerald-50",
            },
          ].map(({ label, value, Icon, tone }) => (
            <div key={label} className="card flex items-center gap-3 px-4 py-3">
              <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${tone}`}>
                <Icon size={16} />
              </div>
              <div>
                <div className="font-mono text-lg font-extrabold leading-none text-ink-900 tabular-nums">
                  {value}
                </div>
                <div className="mt-1 text-[11px] font-medium text-slate-500">{label}</div>
              </div>
            </div>
          ))}
        </motion.div>

        {/* Main 2-Column Workspace */}
        <div className="grid gap-5 lg:grid-cols-12">
          {/* Left Rail */}
          <section className="space-y-4 lg:col-span-5">
            {tab === "create" ? (
              <CreatePoolForm
                me={me}
                onCreated={(id) => {
                  setTab("mine");
                  selectPool(id);
                  loadPools();
                }}
              />
            ) : tab === "profile" ? (
              <ProfilePanel me={me} onSaved={loadMe} />
            ) : tab === "wallet" ? (
              <PaymentsPanel
                onOpenPool={(id) => {
                  setTab("mine");
                  selectPool(id);
                }}
              />
            ) : (
              <>
                {tab === "browse" && (
                  <div className="card space-y-3 p-4">
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wider text-slate-500">
                        <MapPin size={12} className="text-brand-600" /> Smart Route Match
                      </span>
                      {searched && (
                        <button
                          onClick={loadPools}
                          className="text-xs font-bold text-brand-700 hover:underline"
                        >
                          Show all
                        </button>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      <div className="grid flex-1 gap-2 sm:grid-cols-2">
                        <PlaceInput value={pickupPlace} onChange={setPickupPlace} allowCurrentLocation placeholder="Pickup..." />
                        <PlaceInput value={dropPlace} onChange={setDropPlace} placeholder="Destination..." />
                      </div>
                      <motion.button
                        whileTap={{ rotate: 180, scale: 0.9 }}
                        onClick={() => {
                          const p = pickupPlace;
                          setPickupPlace(dropPlace);
                          setDropPlace(p);
                        }}
                        className="btn-ghost h-9 w-9 shrink-0 rounded-xl p-0"
                        title="Swap pickup and drop"
                      >
                        <ArrowLeftRight size={14} />
                      </motion.button>
                    </div>

                    <div className="nice-scroll flex gap-1.5 overflow-x-auto pb-0.5">
                      {POOL_TYPE_FILTERS.map((f) => {
                        const active = poolTypeFilter === f.value;
                        return (
                          <button
                            key={f.value}
                            onClick={() => {
                              setPoolTypeFilter(f.value);
                              if (searched) runSearch(f.value);
                            }}
                            className={`shrink-0 rounded-full px-3 py-1 text-[11px] font-bold transition ${
                              active
                                ? "bg-ink-900 text-white shadow-sm"
                                : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                            }`}
                          >
                            {f.label}
                          </button>
                        );
                      })}
                    </div>

                    <div className="flex items-center justify-between gap-2 pt-0.5">
                      <span className="text-[11px] text-slate-400">
                        H3 k=3 radius · ≤15 min detour
                      </span>
                      <button
                        className="btn-primary px-4 py-1.5 text-xs"
                        disabled={searching}
                        onClick={() => runSearch()}
                      >
                        <Search size={13} /> {searching ? "Matching..." : "Find matches"}
                      </button>
                    </div>
                  </div>
                )}

                {/* Pool List */}
                <div className="space-y-3">
                  {loadingList ? (
                    <>
                      <SkeletonPoolCard />
                      <SkeletonPoolCard />
                      <SkeletonPoolCard />
                    </>
                  ) : list.length === 0 ? (
                    <motion.div
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      className="card flex flex-col items-center justify-center p-8 text-center"
                    >
                      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
                        <Car size={22} />
                      </div>
                      <h3 className="text-sm font-bold text-ink-900">
                        {tab === "mine" ? "You haven't joined any rides yet" : "No matching pools found"}
                      </h3>
                      <p className="mt-1 max-w-xs text-xs text-slate-500">
                        {tab === "mine"
                          ? "Browse eligible pools or host your own to split the next cab fare."
                          : "Try switching route zones or publish your own pool for others to join."}
                      </p>
                      <button
                        className="btn-primary mt-4 text-xs"
                        onClick={() => setTab(tab === "mine" ? "browse" : "create")}
                      >
                        {tab === "mine" ? "Discover pools" : "Host a pool"}
                      </button>
                    </motion.div>
                  ) : (
                    <AnimatePresence mode="popLayout">
                      {list.map((p, i) => (
                        <PoolCard
                          key={p.id}
                          p={p}
                          index={i}
                          active={selected === p.id}
                          onClick={() => selectPool(p.id)}
                        />
                      ))}
                    </AnimatePresence>
                  )}
                </div>
              </>
            )}
          </section>

          {/* Right Detail Workspace */}
          <section ref={detailRef} className="lg:col-span-7">
            <div className="lg:sticky lg:top-[76px]">
              {selected ? (
                <PoolDetail poolId={selected} me={me} onChanged={loadPools} />
              ) : (
                <div className="card flex min-h-[380px] flex-col items-center justify-center p-10 text-center">
                  <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-3xl bg-gradient-to-br from-brand-50 to-emerald-100 text-brand-600 shadow-sm">
                    <Compass size={28} />
                  </div>
                  <h3 className="text-base font-extrabold text-ink-900">Pick a pool to explore</h3>
                  <p className="mt-1 max-w-sm text-xs leading-relaxed text-slate-500">
                    Inspect verified co-passenger profiles, view the privacy-safe H3 zone map,
                    request a seat, or jump into live group chat.
                  </p>
                </div>
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
