"use client";
import { useEffect, useRef, useState } from "react";
import { LocateFixed, MapPin } from "lucide-react";
import { PlaceResult, reverseGeocode, searchPlaces } from "@/lib/api";

export default function PlaceInput({
  value,
  onChange,
  placeholder = "Search area, airport, landmark...",
  allowCurrentLocation = false,
}: {
  value: PlaceResult | null;
  onChange: (place: PlaceResult) => void;
  placeholder?: string;
  allowCurrentLocation?: boolean;
}) {
  const [query, setQuery] = useState(value?.name || "");
  const [results, setResults] = useState<PlaceResult[]>([]);
  const [open, setOpen] = useState(false);
  const [locating, setLocating] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (value?.name && value.name !== query) {
      setQuery(value.name);
    }
  }, [value?.name]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(async () => {
      if (query.trim().length < 2) {
        setResults([]);
        return;
      }
      const list = await searchPlaces(query);
      setResults(list);
    }, 260);
    return () => clearTimeout(t);
  }, [query, open]);

  const useCurrent = () => {
    if (!navigator.geolocation) return;
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = pos.coords.latitude;
        const lng = pos.coords.longitude;
        const name = await reverseGeocode(lat, lng);
        setQuery(name);
        onChange({ name, lat, lng });
        setOpen(false);
        setLocating(false);
      },
      () => setLocating(false),
      { enableHighAccuracy: true, timeout: 8000 }
    );
  };

  return (
    <div ref={wrapRef} className="relative">
      <div className="relative flex items-center">
        <MapPin size={13} className="pointer-events-none absolute left-3 text-slate-400" />
        <input
          className={`input pl-8 ${allowCurrentLocation ? "pr-9" : ""}`}
          placeholder={placeholder}
          value={query}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
        />
        {allowCurrentLocation && (
          <button
            type="button"
            onClick={useCurrent}
            disabled={locating}
            title="Use current GPS location"
            className="absolute right-2 rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-brand-600"
          >
            <LocateFixed size={14} className={locating ? "animate-spin text-brand-600" : ""} />
          </button>
        )}
      </div>

      {open && results.length > 0 && (
        <div className="absolute left-0 right-0 top-full z-50 mt-1 max-h-56 overflow-y-auto rounded-xl border border-slate-200 bg-white p-1 shadow-xl">
          {results.map((r, i) => (
            <button
              key={`${r.lat}-${r.lng}-${i}`}
              type="button"
              onClick={() => {
                setQuery(r.name);
                onChange(r);
                setOpen(false);
              }}
              className="flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-slate-700 hover:bg-brand-50 hover:text-brand-900"
            >
              <MapPin size={13} className="mt-0.5 shrink-0 text-brand-600" />
              <span className="line-clamp-2">{r.name}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
