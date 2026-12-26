"use client";
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowRight,
  BadgeCheck,
  Car,
  Eye,
  EyeOff,
  Lock,
  ShieldCheck,
  Users,
  Wallet,
} from "lucide-react";
import { api, GOOGLE_CLIENT_ID } from "@/lib/api";
import { useToast } from "./Toast";

declare global {
  interface Window {
    google?: any;
  }
}

const HIGHLIGHTS = [
  { Icon: BadgeCheck, title: "Verified Profiles", desc: "Admin-reviewed KYC & encrypted phone privacy" },
  { Icon: ShieldCheck, title: "Gender Isolation", desc: "Enforced server-side before results leave" },
  { Icon: Users, title: "Mutual Approval", desc: "Every co-rider approves before unlock" },
  { Icon: Wallet, title: "Direct Cash / UPI", desc: "Whole-rupee split paid directly to host/driver" },
];

export default function AuthCard({ onAuth }: { onAuth: () => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState({ email: "", password: "", full_name: "", phone: "", org_badge: "", bio: "" });
  const [showPw, setShowPw] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [pendingGoogleCred, setPendingGoogleCred] = useState<string | null>(null);
  const [linkPassword, setLinkPassword] = useState("");
  const googleBtnRef = useRef<HTMLDivElement>(null);
  const toast = useToast();

  const handleGoogleCredential = async (credential: string, linkPw?: string) => {
    setBusy(true);
    setErr("");
    try {
      const res = await api("/auth/google", {
        body: { credential, ...(linkPw ? { link_password: linkPw } : {}) },
        retryAuth: false,
      });
      setPendingGoogleCred(null);
      setLinkPassword("");
      toast.success(
        "Signed in with Google",
        res.needs_phone ? "Add your phone number to complete your profile." : undefined
      );
      onAuth();
    } catch (e: any) {
      if (e.status === 409 && e.detail?.code === "LINK_PASSWORD_REQUIRED") {
        setPendingGoogleCred(credential);
        toast.info("Confirm existing password", "Enter your account password once to link Google Sign-In.");
      } else {
        setErr(e.message);
        toast.error("Google sign-in failed", e.message);
      }
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID) return;
    let cancelled = false;

    const initGoogle = () => {
      if (cancelled || !window.google?.accounts?.id || !googleBtnRef.current) return;
      window.google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: (resp: any) => {
          if (resp?.credential) handleGoogleCredential(resp.credential);
        },
      });
      googleBtnRef.current.innerHTML = "";
      window.google.accounts.id.renderButton(googleBtnRef.current, {
        theme: "outline",
        size: "large",
        shape: "pill",
        text: "continue_with",
        width: 340,
      });
    };

    if (window.google?.accounts?.id) {
      initGoogle();
      return;
    }

    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.onload = initGoogle;
    document.head.appendChild(script);

    return () => {
      cancelled = true;
    };
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      if (mode === "login") {
        await api("/auth/login", { body: { email: f.email, password: f.password }, retryAuth: false });
        toast.success("Welcome back");
      } else {
        await api("/auth/register", { body: f, retryAuth: false });
        toast.success("Account created");
      }
      onAuth();
    } catch (e: any) {
      setErr(e.message);
      toast.error(mode === "login" ? "Sign in failed" : "Registration failed", e.message);
    } finally {
      setBusy(false);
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
          <div className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-brand-500/25 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -right-20 h-80 w-80 rounded-full bg-sky-500/20 blur-3xl" />

          <div className="relative z-10">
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
                Secure Sessions
              </span>
            </div>

            <h1 className="text-3xl font-extrabold leading-[1.12] tracking-tight sm:text-4xl lg:text-[2.65rem]">
              Share the cab.{" "}
              <span className="bg-gradient-to-r from-brand-300 via-emerald-200 to-sky-300 bg-clip-text text-transparent">
                Know every co-rider
              </span>{" "}
              first.
            </h1>

            <p className="mt-4 max-w-lg text-sm leading-relaxed text-slate-300 sm:text-base">
              Cab pooling and driver-posted rides with verified profiles, mutual approval, real road
              routing, and direct Cash/UPI settlement.
            </p>

            <div className="mt-8 grid gap-3 sm:grid-cols-2">
              {HIGHLIGHTS.map(({ Icon, title, desc }, i) => (
                <motion.div
                  key={title}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.16 + i * 0.06 }}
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
            {/* Google Identity Services Button */}
            {GOOGLE_CLIENT_ID && (
              <div className="mb-5 space-y-3">
                <div ref={googleBtnRef} className="flex min-h-[42px] justify-center" />
                <div className="relative flex items-center py-1">
                  <div className="flex-grow border-t border-slate-200" />
                  <span className="mx-3 text-[11px] font-bold uppercase tracking-wider text-slate-400">
                    or continue with email
                  </span>
                  <div className="flex-grow border-t border-slate-200" />
                </div>
              </div>
            )}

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
                        placeholder="Phone (encrypted)"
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

              {err && (
                <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700 ring-1 ring-red-200/80">
                  {err}
                </p>
              )}

              <button type="submit" className="btn-primary w-full py-2.5" disabled={busy}>
                {busy ? "Please wait..." : mode === "login" ? "Sign in to CoRide" : "Create my account"}
                {!busy && <ArrowRight size={15} />}
              </button>

              <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-slate-400">
                <Lock size={11} /> HttpOnly cookie sessions & encrypted phone privacy
              </div>
            </form>
          </div>
        </motion.section>
      </div>

      {/* Password-Verification Modal for Linking Non-Gmail Accounts */}
      <AnimatePresence>
        {pendingGoogleCred && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[1000] flex items-center justify-center bg-ink-900/50 p-4 backdrop-blur-sm"
          >
            <div className="w-full max-w-sm rounded-3xl bg-white p-6 shadow-2xl">
              <h3 className="text-base font-extrabold text-ink-900">Verify existing password</h3>
              <p className="mt-1 text-xs text-slate-600">
                To safely link Google Sign-In to your existing email account, enter your current
                password. Old password sign-in will be disabled after linking.
              </p>
              <input
                type="password"
                className="input mt-3"
                placeholder="Current password"
                value={linkPassword}
                onChange={(e) => setLinkPassword(e.target.value)}
              />
              <div className="mt-4 flex gap-2">
                <button
                  className="btn-ghost flex-1"
                  onClick={() => {
                    setPendingGoogleCred(null);
                    setLinkPassword("");
                  }}
                >
                  Cancel
                </button>
                <button
                  className="btn-primary flex-1"
                  disabled={!linkPassword || busy}
                  onClick={() => handleGoogleCredential(pendingGoogleCred, linkPassword)}
                >
                  Link account
                </button>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
