"use client";
import { useState } from "react";
import { motion } from "framer-motion";
import { Building2, Car, MapPin, Phone, Save, Shield, User } from "lucide-react";
import { api } from "@/lib/api";
import { useToast } from "./Toast";

export default function ProfilePanel({ me, onSaved }: { me: any; onSaved: () => void }) {
  const toast = useToast();
  const [f, setF] = useState({
    full_name: me.full_name || "",
    phone: "",
    city: me.city || "",
    org_badge: me.org_badge || "",
    emergency_contact: me.emergency_contact || "",
    upi_id: me.upi_id || "",
    bio: me.bio || "",
    role_mode: (me.role_mode || "PASSENGER") as "PASSENGER" | "DRIVER",
    make_model: me.vehicle?.make_model || "",
    plate_number: me.vehicle?.plate_number || "",
    color: me.vehicle?.color || "",
    seat_capacity: me.vehicle?.seat_capacity || 4,
  });
  const [busy, setBusy] = useState(false);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const hasVehicle = f.make_model.trim() && f.plate_number.trim();
      await api("/me", {
        method: "PATCH",
        body: {
          full_name: f.full_name,
          ...(f.phone.trim() ? { phone: f.phone.trim() } : {}),
          city: f.city,
          org_badge: f.org_badge,
          emergency_contact: f.emergency_contact,
          upi_id: f.upi_id,
          bio: f.bio,
          role_mode: f.role_mode,
          ...(hasVehicle
            ? {
                vehicle: {
                  make_model: f.make_model.trim(),
                  plate_number: f.plate_number.trim().toUpperCase(),
                  color: f.color.trim() || null,
                  seat_capacity: Number(f.seat_capacity),
                },
              }
            : {}),
        },
      });
      toast.success("Profile updated", f.role_mode === "DRIVER" ? "Driver mode enabled." : undefined);
      onSaved();
    } catch (err: any) {
      toast.error("Could not save profile", err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <motion.form
      onSubmit={save}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="card space-y-4 p-4 sm:p-5"
    >
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-extrabold text-ink-900">Profile & Role Settings</h2>
          <p className="text-xs text-slate-500">Manage personal details, emergency contact & vehicle.</p>
        </div>
        <div className="rounded-xl bg-brand-50 p-2 text-brand-700">
          <User size={16} />
        </div>
      </div>

      {/* Role Mode Switch */}
      <div>
        <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
          Active role
        </span>
        <div className="grid grid-cols-2 gap-2">
          {(["PASSENGER", "DRIVER"] as const).map((rm) => {
            const active = f.role_mode === rm;
            return (
              <button
                key={rm}
                type="button"
                onClick={() => setF({ ...f, role_mode: rm })}
                className={`flex items-center justify-center gap-2 rounded-xl border py-2.5 text-xs font-bold transition-all ${
                  active
                    ? "border-brand-500 bg-brand-50 text-brand-800 shadow-sm"
                    : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                }`}
              >
                {rm === "DRIVER" ? <Car size={14} /> : <User size={14} />}
                {rm === "DRIVER" ? "Cab / Ride Driver" : "Passenger"}
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <label>
          <span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Full name
          </span>
          <input
            className="input"
            required
            value={f.full_name}
            onChange={(e) => setF({ ...f, full_name: e.target.value })}
          />
        </label>
        <label>
          <span className="mb-1 flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-slate-500">
            <Phone size={10} /> Update phone
          </span>
          <input
            className="input"
            placeholder={me.phone_masked || "Phone (masked only)"}
            value={f.phone}
            onChange={(e) => setF({ ...f, phone: e.target.value })}
          />
        </label>
        <label>
          <span className="mb-1 flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-slate-500">
            <MapPin size={10} /> City
          </span>
          <input
            className="input"
            placeholder="e.g. Bengaluru"
            value={f.city}
            onChange={(e) => setF({ ...f, city: e.target.value })}
          />
        </label>
        <label>
          <span className="mb-1 flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-slate-500">
            <Building2 size={10} /> Organization
          </span>
          <input
            className="input"
            placeholder="Company / College"
            value={f.org_badge}
            onChange={(e) => setF({ ...f, org_badge: e.target.value })}
          />
        </label>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-slate-500">
            <Shield size={10} /> Emergency contact
          </span>
          <input
            className="input"
            placeholder="Name & phone for SOS alerts"
            value={f.emergency_contact}
            onChange={(e) => setF({ ...f, emergency_contact: e.target.value })}
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
            UPI ID (to receive fares)
          </span>
          <input
            className="input font-mono"
            placeholder="e.g. yourname@okaxis"
            value={f.upi_id}
            onChange={(e) => setF({ ...f, upi_id: e.target.value })}
          />
        </label>
      </div>

      <label className="block">
        <span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">
          Short bio
        </span>
        <input
          className="input"
          placeholder="Ride preferences, punctuality, etc."
          value={f.bio}
          onChange={(e) => setF({ ...f, bio: e.target.value })}
        />
      </label>

      {/* Vehicle Section */}
      <div className="space-y-3 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3.5">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-xs font-extrabold text-ink-900">
            <Car size={14} className="text-brand-600" /> Vehicle Details
          </span>
          {f.role_mode === "DRIVER" && (
            <span className="badge bg-amber-100 text-amber-800">Required for Driver mode</span>
          )}
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2">
          <input
            className="input bg-white"
            placeholder="Make & Model (e.g. Maruti Dzire)"
            required={f.role_mode === "DRIVER"}
            value={f.make_model}
            onChange={(e) => setF({ ...f, make_model: e.target.value })}
          />
          <input
            className="input bg-white font-mono uppercase"
            placeholder="Plate (e.g. KA01AB1234)"
            required={f.role_mode === "DRIVER"}
            value={f.plate_number}
            onChange={(e) => setF({ ...f, plate_number: e.target.value })}
          />
          <input
            className="input bg-white"
            placeholder="Color (e.g. White)"
            value={f.color}
            onChange={(e) => setF({ ...f, color: e.target.value })}
          />
          <input
            className="input bg-white font-mono"
            type="number"
            min={1}
            max={6}
            placeholder="Seats"
            value={f.seat_capacity}
            onChange={(e) => setF({ ...f, seat_capacity: Number(e.target.value) })}
          />
        </div>
      </div>

      <button type="submit" disabled={busy} className="btn-primary w-full py-2.5">
        <Save size={14} /> {busy ? "Saving..." : "Save profile"}
      </button>
    </motion.form>
  );
}
