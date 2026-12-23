"use client";
import { motion } from "framer-motion";
import { Car, Compass, PlaneLanding, PlaneTakeoff, Shield, ShieldCheck, Users } from "lucide-react";

const GRADIENTS = [
  "from-emerald-500 to-teal-600",
  "from-sky-500 to-blue-600",
  "from-rose-500 to-pink-600",
  "from-indigo-500 to-violet-600",
  "from-amber-500 to-orange-600",
  "from-cyan-500 to-emerald-600",
];

export function initials(name?: string | null) {
  if (!name) return "?";
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");
}

export function avatarGradient(seed?: string | null) {
  const s = seed || "x";
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % GRADIENTS.length;
  return GRADIENTS[h];
}

export function Avatar({
  name,
  size = "md",
  className = "",
}: {
  name?: string | null;
  size?: "sm" | "md" | "lg";
  className?: string;
}) {
  const dims =
    size === "sm" ? "h-8 w-8 text-xs" : size === "lg" ? "h-12 w-12 text-base" : "h-10 w-10 text-sm";
  return (
    <div
      className={`flex shrink-0 items-center justify-center rounded-full bg-gradient-to-br font-bold text-white shadow-sm ${avatarGradient(
        name
      )} ${dims} ${className}`}
    >
      {initials(name)}
    </div>
  );
}

export function policyMeta(policy: string) {
  if (policy === "WOMEN_ONLY") {
    return {
      label: "Women only",
      cls: "bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-200/80",
      dot: "bg-rose-500",
      Icon: ShieldCheck,
    };
  }
  if (policy === "MEN_ONLY") {
    return {
      label: "Men only",
      cls: "bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/80",
      dot: "bg-indigo-500",
      Icon: Shield,
    };
  }
  return {
    label: "Open",
    cls: "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-200/80",
    dot: "bg-emerald-500",
    Icon: Users,
  };
}

export function statusMeta(status: string) {
  switch (status) {
    case "OPEN":
      return { label: "Open", cls: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200/80" };
    case "PENDING_APPROVAL":
      return { label: "Pending", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-200/80" };
    case "LOCKED":
      return { label: "Full / Locked", cls: "bg-sky-50 text-sky-700 ring-1 ring-sky-200/80" };
    case "IN_PROGRESS":
      return { label: "In progress", cls: "bg-violet-50 text-violet-700 ring-1 ring-violet-200/80" };
    case "COMPLETED":
      return { label: "Completed", cls: "bg-slate-100 text-slate-700 ring-1 ring-slate-200" };
    case "CANCELLED":
    case "EXPIRED":
    case "REJECTED":
      return { label: status.charAt(0) + status.slice(1).toLowerCase(), cls: "bg-red-50 text-red-700 ring-1 ring-red-200/80" };
    default:
      return { label: status, cls: "bg-slate-100 text-slate-700" };
  }
}

export function poolTypeMeta(type: string) {
  switch (type) {
    case "AIRPORT_DROP":
      return { label: "Airport drop", Icon: PlaneTakeoff };
    case "AIRPORT_PICKUP":
      return { label: "Airport pickup", Icon: PlaneLanding };
    case "OUTSTATION":
      return { label: "Outstation", Icon: Compass };
    default:
      return { label: "City corridor", Icon: Car };
  }
}

export function relativeDeparture(iso: string) {
  const diffMs = new Date(iso).getTime() - Date.now();
  const mins = Math.round(diffMs / 60_000);
  if (mins < 0) return "Started";
  if (mins < 60) return `in ${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `in ${hrs}h`;
  const days = Math.floor(hrs / 24);
  return days === 1 ? "Tomorrow" : `in ${days}d`;
}

export function formatTimeShort(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function formatDateShort(iso: string) {
  return new Date(iso).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}

export function SeatDots({ occupied, max }: { occupied: number; max: number }) {
  return (
    <div className="flex items-center gap-1" title={`${occupied} of ${max} seats filled`}>
      {Array.from({ length: max }).map((_, i) => {
        const filled = i < occupied;
        return (
          <motion.span
            key={i}
            initial={false}
            animate={{ scale: filled ? 1 : 0.92 }}
            transition={{ type: "spring", stiffness: 500, damping: 28 }}
            className={`h-2 w-4 rounded-full transition-colors ${
              filled
                ? "bg-gradient-to-r from-brand-500 to-emerald-400 shadow-[0_0_6px_rgba(16,185,129,0.45)]"
                : "border border-dashed border-slate-300 bg-slate-100"
            }`}
          />
        );
      })}
    </div>
  );
}

export function SkeletonPoolCard() {
  return (
    <div className="card space-y-3 p-4">
      <div className="flex justify-between gap-3">
        <div className="space-y-2 flex-1">
          <div className="skeleton h-4 w-3/4" />
          <div className="skeleton h-3.5 w-1/2" />
        </div>
        <div className="skeleton h-7 w-20 rounded-xl" />
      </div>
      <div className="flex gap-2">
        <div className="skeleton h-5 w-20 rounded-full" />
        <div className="skeleton h-5 w-16 rounded-full" />
        <div className="skeleton h-5 w-14 rounded-full" />
      </div>
      <div className="flex items-center justify-between pt-1">
        <div className="flex items-center gap-2">
          <div className="skeleton h-7 w-7 rounded-full" />
          <div className="skeleton h-3 w-28" />
        </div>
        <div className="skeleton h-2 w-16 rounded-full" />
      </div>
    </div>
  );
}

export function SkeletonDetail() {
  return (
    <div className="card space-y-5 p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="flex-1 space-y-2">
          <div className="skeleton h-6 w-2/3" />
          <div className="flex gap-2">
            <div className="skeleton h-5 w-24 rounded-full" />
            <div className="skeleton h-5 w-20 rounded-full" />
            <div className="skeleton h-5 w-16 rounded-full" />
          </div>
        </div>
        <div className="space-y-2">
          <div className="skeleton h-7 w-28 rounded-xl" />
          <div className="skeleton h-3 w-24 ml-auto" />
        </div>
      </div>
      <div className="skeleton h-56 w-full rounded-2xl" />
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="skeleton h-24 w-full rounded-2xl" />
        <div className="skeleton h-24 w-full rounded-2xl" />
      </div>
    </div>
  );
}
