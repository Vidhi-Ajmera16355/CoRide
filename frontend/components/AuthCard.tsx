"use client";
import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowRight,
  BadgeCheck,
  Car,
  Eye,
  EyeOff,
  Lock,
  Plane,
  ShieldCheck,
  Sparkles,
  Users,
  Wallet,
} from "lucide-react";
import { api, setToken } from "@/lib/api";
import { Avatar } from "./ui";
import { useToast } from "./Toast";

const DEMO = [
  {
    email: "ananya@example.com",
    name: "Ananya Sharma",
    tag: "WOMEN ONLY",
    tagCls: "bg-rose-50 text-rose-700 ring-rose-200/80",
    desc: "Hosts HSR → KIA T2 · AI-505",
  },
  {
    email: "priya@example.com",
    name: "Priya Nair",
    tag: "FEMALE KYC",
    tagCls: "bg-pink-50 text-pink-700 ring-pink-200/80",
    desc: "Ready to request a seat",
  },
  {
    email: "rohan@example.com",
    name: "Rohan Verma",
    tag: "OPEN POOL",
    tagCls: "bg-emerald-50 text-emerald-700 ring-emerald-200/80",
    desc: "Hosts Koramangala → KIA T1 · 6E-214",
  },
  {
    email: "kabir@example.com",
    name: "Kabir Mehta",
    tag: "MEN ONLY",
    tagCls: "bg-indigo-50 text-indigo-700 ring-indigo-200/80",
    desc: "Hosts Whitefield → Coorg",
  },
];

const HIGHLIGHTS = [
  { Icon: BadgeCheck, title: "Verified Profiles", desc: "KYC hash & masked phone privacy" },
  { Icon: ShieldCheck, title: "Gender Isolation", desc: "Enforced server-side before results leave" },
  { Icon: Users, title: "Mutual Approval", desc: "Every co-rider approves before unlock" },
  { Icon: Wallet, title: "Auto Fare Split", desc: "Exact integer-paise refunds on join" },
];

export default function AuthCard({ onAuth }: { onAuth: () => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState({ email: "", password: "", full_name: "", phone: "", org_badge: "", bio: "" });
  const [showPw, setShowPw] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();

  const login = async (email: string, password: string, key = "form") => {
    setBusy(key);
    setErr("");
    try {
      const r = await api("/auth/login", { body: { email, password } });
      setToken(r.access_token);
      toast.success("Welcome back", `Signed in as ${email}`);
      onAuth();
    } catch (e: any) {
      setErr(e.message);
      toast.error("Sign in failed", e.message);
    } finally {
      setBusy(null);
    }
  };

  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (mode === "login") return login(f.email, f.password, "form");
    setBusy("form");
    setErr("");
    try {
      const r = await api("/auth/register", { body: f });
      setToken(r.access_token);
      toast.success("Account created", "Complete quick KYC to unlock restricted pools");
      onAuth();
    } catch (e: any) {
      setErr(e.message);
      toast.error("Registration failed", e.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="relative min-h-screen w-full overflow-hidden">
      <div className="mx-auto grid min-h-screen max-w-6xl items-center gap-8 px-4 py-8 lg:grid-cols-12 lg:gap-10 lg:py-10">
        {/* Left Hero Showcase */}
        <motion.section
          initial={{ opacity: 0, x: -24 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
          className="relative overflow-hidden rounded-[2rem] bg-ink-900 p-7 text-white shadow-2xl shadow-ink-900/25 lg:col-span-7 lg:p-10"
        >
          {/* Ambient radial glow */}
          <div className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-brand-500/25 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -right-20 h-80 w-80 rounded-full bg-sky-500/20 blur-3xl" />
          <div
            className="pointer-events-none absolute inset-0 opacity-[0.07]"
            style={{
              backgroundImage:
                "linear-gradient(to right, #fff 1px, transparent 1px), linear-gradient(to bottom, #fff 1px, transparent 1px)",
              backgroundSize: "36px 36px",
            }}
          />

          <div className="relative z-10">
            {/* Brand mark */}
            <div className="mb-8 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-400 to-brand-600 shadow-lg shadow-brand-500/30">
                  <Car size={22} className="text-white" />
                </div>
                <div>
                  <div className="text-xl font-extrabold tracking-tight">CoRide</div>
                  <div className="text-[11px] font-medium uppercase tracking-[0.14em] text-brand-300">
                    Trust-First Pooling
                  </div>
                </div>
              </div>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-400/10 px-3 py-1 text-xs font-semibold text-emerald-300">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
                Bengaluru Live
              </span>
            </div>

            <motion.h1
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.1, duration: 0.5 }}
              className="text-3xl font-extrabold leading-[1.12] tracking-tight sm:text-4xl lg:text-[2.65rem]"
            >
              Share the cab.{" "}
              <span className="bg-gradient-to-r from-brand-300 via-emerald-200 to-sky-300 bg-clip-text text-transparent">
                Know every co-rider
              </span>{" "}
              first.
            </motion.h1>

            <p className="mt-4 max-w-lg text-sm leading-relaxed text-slate-300 sm:text-base">
              Airport drops, city corridors & outstation trips with verified co-passenger profiles,
              mutual consent approvals, and automatic per-seat fare splitting.
            </p>

            {/* Animated route preview card */}
            <motion.div
              animate={{ y: [0, -5, 0] }}
              transition={{ duration: 5.5, repeat: Infinity, ease: "easeInOut" }}
              className="mt-7 rounded-2xl border border-white/10 bg-white/[0.06] p-4 backdrop-blur-md"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300">
                <span className="inline-flex items-center gap-1.5 font-semibold text-white">
                  <Plane size={13} className="text-sky-300" /> AI-505 · Airport Drop
                </span>
                <span className="rounded-full bg-rose-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-rose-200 ring-1 ring-rose-400/30">
                  WOMEN ONLY
                </span>
              </div>

              {/* Animated SVG route */}
              <div className="my-3 flex items-center gap-3">
                <div className="text-xs">
                  <div className="font-bold text-white">HSR Sector 2</div>
                  <div className="text-slate-400">~1 km H3 zone</div>
                </div>
                <div className="relative flex-1">
                  <svg viewBox="0 0 200 26" className="h-6 w-full overflow-visible">
                    <path
                      d="M4 13 C 60 2, 140 24, 196 13"
                      fill="none"
                      stroke="rgba(52,211,153,0.28)"
                      strokeWidth="3"
                    />
                    <path
                      d="M4 13 C 60 2, 140 24, 196 13"
                      fill="none"
                      stroke="#34d399"
                      strokeWidth="2.5"
                      strokeDasharray="6 6"
                      className="animate-dash"
                    />
                    <circle cx="4" cy="13" r="4.5" fill="#34d399" />
                    <circle cx="196" cy="13" r="4.5" fill="#fb7185" />
                  </svg>
                </div>
                <div className="text-right text-xs">
                  <div className="font-bold text-white">KIA T2</div>
                  <div className="text-slate-400">45 min window</div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-3">
                <div className="flex items-center -space-x-2">
                  <Avatar name="Ananya Sharma" size="sm" className="ring-2 ring-ink-900" />
                  <Avatar name="Priya Nair" size="sm" className="ring-2 ring-ink-900" />
                  <span className="flex h-8 w-8 items-center justify-center rounded-full border border-dashed border-white/35 bg-white/5 text-[11px] font-semibold text-slate-300 ring-2 ring-ink-900">
                    +1
                  </span>
                  <span className="pl-4 text-xs text-slate-300">2/3 seats joined</span>
                </div>
                <div className="flex items-baseline gap-2">
                  <span className="font-mono text-xs text-slate-400 line-through">₹1,200</span>
                  <span className="font-mono text-lg font-bold text-brand-300 tabular-nums">₹600</span>
                  <span className="rounded-md bg-brand-500/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-300">
                    -50%
                  </span>
                </div>
              </div>
            </motion.div>

            {/* Feature Grid */}
            <div className="mt-6 grid gap-3 sm:grid-cols-2">
              {HIGHLIGHTS.map(({ Icon, title, desc }, i) => (
                <motion.div
                  key={title}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.22 + i * 0.06 }}
                  className="flex items-start gap-3 rounded-xl border border-white/[0.08] bg-white/[0.04] p-3"
                >
                  <div className="mt-0.5 rounded-lg bg-brand-500/15 p-1.5 text-brand-300">
                    <Icon size={15} />
                  </div>
                  <div>
                    <div className="text-xs font-bold text-white">{title}</div>
                    <div className="text-[11px] text-slate-400">{desc}</div>
                  </div>
                </motion.div>
              ))}
            </div>
          </div>
        </motion.section>

        {/* Right Auth Panel */}
        <motion.section
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.08, ease: [0.22, 1, 0.36, 1] }}
          className="space-y-4 lg:col-span-5"
        >
          <div className="card-glass p-6 sm:p-7">
            {/* Segmented switch */}
            <div className="relative mb-5 grid grid-cols-2 rounded-xl bg-slate-100 p-1">
              {(["login", "register"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => {
                    setMode(m);
                    setErr("");
                  }}
                  className={`relative z-10 rounded-lg py-2 text-sm font-semibold transition-colors ${
                    mode === m ? "text-ink-900" : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  {mode === m && (
                    <motion.span
                      layoutId="auth-mode-pill"
                      transition={{ type: "spring", stiffness: 450, damping: 34 }}
                      className="absolute inset-0 -z-10 rounded-lg bg-white shadow-sm"
                    />
                  )}
                  {m === "login" ? "Sign in" : "Create account"}
                </button>
              ))}
            </div>

            <form onSubmit={submit} className="space-y-3">
              <AnimatePresence initial={false} mode="popLayout">
                {mode === "register" && (
                  <motion.div
                    key="register-fields"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: "auto" }}
                    exit={{ opacity: 0, height: 0 }}
                    transition={{ duration: 0.25 }}
                    className="space-y-3 overflow-hidden"
                  >
                    <input
                      className="input"
                      placeholder="Full name"
                      required
                      value={f.full_name}
                      onChange={(e) => setF({ ...f, full_name: e.target.value })}
                    />
                    <div className="grid grid-cols-2 gap-2.5">
                      <input
                        className="input"
                        placeholder="Phone (masked only)"
                        value={f.phone}
                        onChange={(e) => setF({ ...f, phone: e.target.value })}
                      />
                      <input
                        className="input"
                        placeholder="Org / College"
                        value={f.org_badge}
                        onChange={(e) => setF({ ...f, org_badge: e.target.value })}
                      />
                    </div>
                    <input
                      className="input"
                      placeholder="Short bio (optional)"
                      value={f.bio}
                      onChange={(e) => setF({ ...f, bio: e.target.value })}
                    />
                  </motion.div>
                )}
              </AnimatePresence>

              <input
                className="input"
                type="email"
                placeholder="Email address"
                required
                value={f.email}
                onChange={(e) => setF({ ...f, email: e.target.value })}
              />

              <div className="relative">
                <input
                  className="input pr-10"
                  type={showPw ? "text" : "password"}
                  placeholder="Password (min 8 chars)"
                  required
                  value={f.password}
                  onChange={(e) => setF({ ...f, password: e.target.value })}
                />
                <button
                  type="button"
                  onClick={() => setShowPw((v) => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:text-slate-700"
                  aria-label="Toggle password visibility"
                >
                  {showPw ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>

              <AnimatePresence>
                {err && (
                  <motion.p
                    initial={{ opacity: 0, y: -4 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700 ring-1 ring-red-200/80"
                  >
                    {err}
                  </motion.p>
                )}
              </AnimatePresence>

              <button type="submit" className="btn-primary w-full py-2.5" disabled={busy !== null}>
                {busy === "form" ? (
                  <span className="inline-flex items-center gap-2">
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                    Please wait...
                  </span>
                ) : (
                  <>
                    {mode === "login" ? "Sign in to CoRide" : "Create my account"}
                    <ArrowRight size={15} />
                  </>
                )}
              </button>
              <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-slate-400">
                <Lock size={11} /> Raw phone numbers & KYC IDs are never stored
              </div>
            </form>
          </div>

          {/* Demo Personas */}
          <div className="card p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-sm font-bold text-ink-900">
                <Sparkles size={15} className="text-brand-600" /> Quick demo login
              </div>
              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-medium text-slate-600">
                pw: password123
              </span>
            </div>
            <div className="grid gap-2">
              {DEMO.map((d, i) => (
                <motion.button
                  key={d.email}
                  type="button"
                  disabled={busy !== null}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.16 + i * 0.05 }}
                  whileHover={{ y: -1 }}
                  whileTap={{ scale: 0.985 }}
                  onClick={() => login(d.email, "password123", d.email)}
                  className="group flex w-full items-center gap-3 rounded-xl border border-slate-200/80 bg-white p-2.5 text-left transition-all hover:border-brand-400 hover:bg-brand-50/40 hover:shadow-sm disabled:opacity-60"
                >
                  <Avatar name={d.name} size="sm" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-xs font-bold text-ink-900">{d.name}</span>
                      <span className={`badge shrink-0 ring-1 ring-inset ${d.tagCls}`}>{d.tag}</span>
                    </div>
                    <div className="truncate text-[11px] text-slate-500">{d.desc}</div>
                  </div>
                  {busy === d.email ? (
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
                  ) : (
                    <ArrowRight
                      size={14}
                      className="shrink-0 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-brand-600"
                    />
                  )}
                </motion.button>
              ))}
            </div>
          </div>
        </motion.section>
      </div>
    </div>
  );
}
