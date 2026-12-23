"use client";
import { useEffect, useRef, useState } from "react";
import { Layers } from "lucide-react";
import { MAPTILER_KEY } from "@/lib/api";

export type MapPoint = {
  lat: number;
  lng: number;
  label?: string;
  color?: string;
  pulse?: boolean;
  kind?: "pin" | "cab";
};
export type MapLine = { from: MapPoint; to: MapPoint; color?: string };

type MapStyleId = "streets-v2" | "basic-v2" | "hybrid";

const MAP_STYLES: { id: MapStyleId; label: string; ext: "png" | "jpg" }[] = [
  { id: "streets-v2", label: "Streets", ext: "png" },
  { id: "basic-v2", label: "Light", ext: "png" },
  { id: "hybrid", label: "Satellite", ext: "jpg" },
];

const FALLBACK_TILES = "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png";

function getTileConfig(styleId: MapStyleId) {
  if (!MAPTILER_KEY) {
    return {
      url: FALLBACK_TILES,
      attribution: "&copy; OpenStreetMap &copy; CARTO",
      subdomains: "abcd",
      maxZoom: 19,
    };
  }
  const style = MAP_STYLES.find((s) => s.id === styleId) || MAP_STYLES[0];
  return {
    url: `https://api.maptiler.com/maps/${style.id}/256/{z}/{x}/{y}@2x.${style.ext}?key=${MAPTILER_KEY}`,
    attribution:
      '&copy; <a href="https://www.maptiler.com/copyright/" target="_blank" rel="noreferrer">MapTiler</a> &copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>',
    subdomains: undefined,
    maxZoom: 20,
  };
}

/**
 * Leaflet + MapTiler high-DPI real street/satellite maps (configured via NEXT_PUBLIC_MAPTILER_KEY).
 * Gracefully falls back to OpenStreetMap/CARTO Voyager if the key is absent.
 */
export default function MapView({
  points = [],
  lines = [],
  height = 280,
  badge,
  defaultStyle = "streets-v2",
}: {
  points?: MapPoint[];
  lines?: MapLine[];
  height?: number;
  badge?: string;
  defaultStyle?: MapStyleId;
}) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<any>(null);
  const tileLayer = useRef<any>(null);
  const layer = useRef<any>(null);
  const fittedKey = useRef<string>("");
  const [styleId, setStyleId] = useState<MapStyleId>(defaultStyle);

  // Initialize map once
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const L = (await import("leaflet")).default;
      if (cancelled || !el.current || map.current) return;
      map.current = L.map(el.current, { zoomControl: true, scrollWheelZoom: false }).setView(
        [12.9716, 77.5946],
        11
      );
      const cfg = getTileConfig(styleId);
      tileLayer.current = L.tileLayer(cfg.url, {
        attribution: cfg.attribution,
        maxZoom: cfg.maxZoom,
        ...(cfg.subdomains ? { subdomains: cfg.subdomains } : {}),
      }).addTo(map.current);
      layer.current = L.layerGroup().addTo(map.current);
      setTimeout(() => map.current && map.current.invalidateSize(), 60);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Swap MapTiler style cleanly without recreating the map
  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!map.current) return;
      const L = (await import("leaflet")).default;
      if (cancelled || !map.current) return;
      if (tileLayer.current) {
        map.current.removeLayer(tileLayer.current);
      }
      const cfg = getTileConfig(styleId);
      tileLayer.current = L.tileLayer(cfg.url, {
        attribution: cfg.attribution,
        maxZoom: cfg.maxZoom,
        ...(cfg.subdomains ? { subdomains: cfg.subdomains } : {}),
      }).addTo(map.current);
      if (tileLayer.current.bringToBack) tileLayer.current.bringToBack();
    })();
    return () => {
      cancelled = true;
    };
  }, [styleId]);

  // Draw route lines and animated markers
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const L = (await import("leaflet")).default;
      if (cancelled || !el.current) return;
      // Wait briefly if map is still initializing
      if (!map.current || !layer.current) {
        setTimeout(() => {
          if (!cancelled && map.current && layer.current) {
            drawOverlays(L);
          }
        }, 120);
        return;
      }
      drawOverlays(L);
    })();

    function drawOverlays(L: any) {
      if (!layer.current || !map.current) return;
      layer.current.clearLayers();
      const bounds: [number, number][] = [];

      lines.forEach((l) => {
        L.polyline(
          [
            [l.from.lat, l.from.lng],
            [l.to.lat, l.to.lng],
          ],
          {
            color: l.color || "#059669",
            weight: 5,
            opacity: 0.24,
          }
        ).addTo(layer.current);
        L.polyline(
          [
            [l.from.lat, l.from.lng],
            [l.to.lat, l.to.lng],
          ],
          {
            color: l.color || "#059669",
            weight: 2.75,
            dashArray: "7 7",
            opacity: 0.95,
          }
        ).addTo(layer.current);
      });

      points.forEach((p) => {
        const color = p.color || "#059669";
        const html =
          p.kind === "cab"
            ? `<div class="cr-pin"><span class="cr-pin-ring" style="background:${color}"></span><span class="cr-cab-dot"></span></div>`
            : `<div class="cr-pin">${
                p.pulse ? `<span class="cr-pin-ring" style="background:${color}"></span>` : ""
              }<span class="cr-pin-dot" style="background:${color}"></span></div>`;
        const icon = L.divIcon({
          html,
          className: "",
          iconSize: [24, 24],
          iconAnchor: [12, 12],
        });
        const marker = L.marker([p.lat, p.lng], { icon }).addTo(layer.current);
        if (p.label) marker.bindTooltip(p.label, { direction: "top", offset: [0, -10] });
        bounds.push([p.lat, p.lng]);
      });

      const key = JSON.stringify(bounds.map((b) => [b[0].toFixed(3), b[1].toFixed(3)]));
      if (bounds.length && key !== fittedKey.current) {
        fittedKey.current = key;
        map.current.fitBounds(bounds, { padding: [40, 40], maxZoom: 13 });
      }
      setTimeout(() => map.current && map.current.invalidateSize(), 60);
    }

    return () => {
      cancelled = true;
    };
  }, [JSON.stringify(points), JSON.stringify(lines)]);

  useEffect(
    () => () => {
      if (map.current) {
        map.current.remove();
        map.current = null;
        tileLayer.current = null;
        layer.current = null;
      }
    },
    []
  );

  return (
    <div className="relative overflow-hidden rounded-2xl border border-slate-200/90 shadow-inner">
      <div ref={el} style={{ height }} className="w-full" />

      {badge && (
        <div className="pointer-events-none absolute left-3 top-3 z-[400] flex items-center gap-1.5 rounded-full border border-white/80 bg-white/95 px-3 py-1 text-[11px] font-semibold text-slate-700 shadow-sm backdrop-blur-md">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
          {badge}
        </div>
      )}

      {MAPTILER_KEY && (
        <div className="absolute right-3 top-3 z-[400] flex items-center gap-1 rounded-full border border-white/80 bg-white/95 p-1 shadow-sm backdrop-blur-md">
          <Layers size={12} className="ml-1.5 mr-0.5 text-slate-400" />
          {MAP_STYLES.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => setStyleId(s.id)}
              className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold transition-all ${
                styleId === s.id
                  ? "bg-ink-900 text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-100 hover:text-ink-900"
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
