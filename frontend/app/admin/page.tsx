"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  Ban,
  Car,
  Check,
  Compass,
  FileCheck2,
  LogOut,
  RefreshCw,
  Shield,
  ShieldAlert,
  Users,
  X,
} from "lucide-react";
import { api, getToken, rupees, setToken } from "@/lib/api";
import AuthCard from "@/components/AuthCard";
import { Avatar, formatDateShort, formatTimeShort, statusMeta } from "@/components/ui";
import { useToast } from "@/components/Toast";

type AdminTab = "kyc" | "users" | "rides";

export default function AdminDashboard() {
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<any>(null);
  const [tab, setTab] = useState<AdminTab>("kyc");
  const [stats, setStats] = useState<any>(null);
  const [pendingKyc, setPendingKyc] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [rides, setRides] = useState<any[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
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

  const loadAdmin = useCallback(async () => {
    if (!me || me.role !== "ADMIN") return;
    try {
      const [s, k, u, r] = await Promise.all([
        api("/admin/stats"),
        api("/admin/kyc/pending"),
        api("/admin/users"),
        api("/admin/rides"),
      ]);
      setStats(s);
      setPendingKyc(k);
      setUsers(u);
      setRides(r);
    } catch (e: any) {
      toast.error("Failed to load admin data", e.message);
    }
  }, [me]);

  useEffect(() => {
    loadMe();
  }, [loadMe]);

  useEffect(() => {
    loadAdmin();
  }, [loadAdmin]);

  const reviewKyc = async (userId: string, approve: boolean) => {
    setBusy(`kyc-${userId}`);
    try {
      const res = await api(`/admin/kyc/${userId}/review`, {
        body: { approve, notes: approve ? "Verified by admin" : "Document unclear or mismatch" },
      });
      toast.success(
        approve ? "KYC Approved" : "KYC Rejected",
        res.document_deleted ? "Uploaded ID document deleted immediately." : undefined
      );
      await loadAdmin();
    } catch (e: any) {
      toast.error("Review failed", e.message);
    } finally {
      setBusy(null);
    }
  };

  const toggleBlock = async (userId: string, blocked: boolean) => {
    setBusy(`blk-${userId}`);
    try {
      await api(`/admin/users/${userId}/block`, { body: { blocked } });
      toast.success(blocked ? "User suspended" : "User unblocked");
      await loadAdmin();
    } catch (e: any) {
      toast.error("Action failed", e.message);
    } finally {
      setBusy(null);
    }
  };

  if (!ready) return null;
  if (!me) return <AuthCard onAuth={loadMe} />;

  if (me.role !== "ADMIN") {
    return (
      <main className="mx-auto mt-16 max-w-md px-4">
        <div className="card p-8 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-red-50 text-red-600">
            <ShieldAlert size={22} />
          </div>
          <h1 className="text-lg font-extrabold text-ink-900">Admin access required</h1>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-500">
            Your account (<span className="font-mono">{me.email}</span>) does not have admin
            privileges. Add your email to <code className="font-mono">ADMIN_EMAILS</code> in{" "}
            <code className="font-mono">backend/.env</code> and sign in again.
          </p>
          <Link href="/" className="btn-primary mt-5 inline-flex">
            Back to CoRide
          </Link>
        </div>
      </main>
    );
  }

  return (
    <div className="min-h-screen pb-14">
      <header className="sticky top-0 z-50 border-b border-slate-200/70 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-rose-500 to-indigo-600 text-white shadow-md">
              <Shield size={18} />
            </div>
            <div>
              <div className="text-base font-extrabold leading-none text-ink-900">CoRide Admin</div>
              <div className="mt-0.5 text-[10px] font-semibold uppercase tracking-wider text-rose-600">
                Trust & Safety Console
              </div>
            </div>
          </div>

          <nav className="flex items-center gap-1.5 rounded-2xl border border-slate-200/70 bg-slate-100/80 p-1 text-xs font-bold">
            <Link href="/" className="flex items-center gap-1 rounded-xl px-3 py-1.5 text-slate-600 hover:text-ink-900">
              <Compass size={13} /> Rider
            </Link>
            <Link href="/driver" className="flex items-center gap-1 rounded-xl px-3 py-1.5 text-slate-600 hover:text-ink-900">
              <Car size={13} /> Driver
            </Link>
            <span className="flex items-center gap-1 rounded-xl bg-white px-3 py-1.5 text-ink-900 shadow-sm">
              <Shield size={13} className="text-rose-600" /> Admin
            </span>
          </nav>

          <div className="flex items-center gap-2">
            <button onClick={loadAdmin} className="btn-ghost h-9 w-9 rounded-full p-0" title="Refresh">
              <RefreshCw size={14} />
            </button>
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
        {/* KPIs */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            { label: "Total users", value: stats?.total_users ?? "—", Icon: Users, tone: "bg-sky-50 text-sky-700" },
            { label: "Pending KYCs", value: stats?.pending_kyc ?? "—", Icon: FileCheck2, tone: "bg-amber-50 text-amber-700" },
            { label: "Active rides", value: stats?.active_rides ?? "—", Icon: Car, tone: "bg-emerald-50 text-emerald-700" },
            { label: "Blocked users", value: stats?.blocked_users ?? "—", Icon: Ban, tone: "bg-red-50 text-red-700" },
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

        {/* Sub-tabs */}
        <div className="flex gap-2">
          {([
            ["kyc", `KYC Queue (${pendingKyc.length})`],
            ["users", `Users (${users.length})`],
            ["rides", `Rides (${rides.length})`],
          ] as const).map(([k, label]) => (
            <button
              key={k}
              onClick={() => setTab(k)}
              className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
                tab === k ? "bg-ink-900 text-white shadow-sm" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "kyc" && (
          <div className="space-y-3">
            {pendingKyc.length === 0 ? (
              <div className="card p-10 text-center text-sm text-slate-500">
                No pending KYC verification requests.
              </div>
            ) : (
              pendingKyc.map((item) => (
                <motion.div
                  key={item.user_id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="card flex flex-wrap items-center justify-between gap-4 p-4"
                >
                  <div className="flex items-start gap-3">
                    <Avatar name={item.full_name} size="md" />
                    <div>
                      <div className="text-sm font-bold text-ink-900">
                        {item.full_name}{" "}
                        <span className="font-mono text-xs font-normal text-slate-500">({item.email})</span>
                      </div>
                      <div className="mt-1 flex flex-wrap gap-1.5 text-xs">
                        <span className="badge bg-amber-50 text-amber-800">
                          Requested: {item.requested_gender}
                        </span>
                        <span className="badge bg-slate-100 text-slate-700">{item.document_type}</span>
                        {item.submitted_at && (
                          <span className="text-[11px] text-slate-400">
                            {formatDateShort(item.submitted_at)} {formatTimeShort(item.submitted_at)}
                          </span>
                        )}
                      </div>
                      {item.document_data?.startsWith("data:image/") ? (
                        <img
                          src={item.document_data}
                          alt="Submitted ID"
                          className="mt-2 max-h-36 rounded-xl border border-slate-200 object-contain"
                        />
                      ) : (
                        <p className="mt-1.5 max-w-md truncate font-mono text-[11px] text-slate-500">
                          Doc ref: {item.document_data}
                        </p>
                      )}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      disabled={busy === `kyc-${item.user_id}`}
                      onClick={() => reviewKyc(item.user_id, true)}
                      className="btn-primary text-xs"
                    >
                      <Check size={14} /> Approve & Delete ID
                    </button>
                    <button
                      disabled={busy === `kyc-${item.user_id}`}
                      onClick={() => reviewKyc(item.user_id, false)}
                      className="btn-danger text-xs"
                    >
                      <X size={14} /> Reject
                    </button>
                  </div>
                </motion.div>
              ))
            )}
          </div>
        )}

        {tab === "users" && (
          <div className="card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-100 bg-slate-50 text-[11px] uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">User</th>
                    <th className="px-4 py-3">Role / Mode</th>
                    <th className="px-4 py-3">KYC</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <div className="font-bold text-ink-900">{u.full_name}</div>
                        <div className="font-mono text-[11px] text-slate-500">{u.email}</div>
                      </td>
                      <td className="px-4 py-3">
                        <span className="badge bg-slate-100 text-slate-700">{u.role}</span>{" "}
                        <span className="badge bg-sky-50 text-sky-700">{u.role_mode}</span>
                      </td>
                      <td className="px-4 py-3">
                        <span className="badge bg-slate-100 text-slate-700">
                          {u.kyc_status}
                          {u.verified_gender ? ` (${u.verified_gender})` : ""}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        {u.is_blocked ? (
                          <span className="badge bg-red-50 text-red-700">Blocked</span>
                        ) : (
                          <span className="badge bg-emerald-50 text-emerald-700">Active</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {u.id !== me.id && (
                          <button
                            disabled={busy === `blk-${u.id}`}
                            onClick={() => toggleBlock(u.id, !u.is_blocked)}
                            className={u.is_blocked ? "btn-ghost py-1 text-xs" : "btn-danger py-1 text-xs"}
                          >
                            {u.is_blocked ? "Unblock" : "Block"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "rides" && (
          <div className="grid gap-3 sm:grid-cols-2">
            {rides.map((r) => (
              <div key={r.id} className="card space-y-2 p-4 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <div className="font-extrabold text-ink-900">
                    {r.pickup_neighborhood} → {r.drop_neighborhood}
                  </div>
                  <span className={`badge ${statusMeta(r.status).cls}`}>{statusMeta(r.status).label}</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <span className="badge bg-indigo-50 text-indigo-700">
                    {r.ride_mode === "DRIVER_RIDE" ? "Driver Ride" : "Cab Pool"}
                  </span>
                  <span className="badge bg-slate-100 text-slate-700">
                    Seats {r.occupied_seats}/{r.max_seats}
                  </span>
                  <span className="badge bg-emerald-50 text-emerald-700 font-mono">
                    {rupees(r.per_seat_fare_paise)}/seat
                  </span>
                </div>
                <div className="text-[11px] text-slate-500">Host: {r.creator_name}</div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
