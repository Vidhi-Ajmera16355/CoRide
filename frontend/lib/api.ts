export const API_URL = process.env.API_URL || "http://localhost:8000";
export const WS_URL = API_URL.replace(/^http/, "ws");
export const MAPTILER_KEY = process.env.NEXT_PUBLIC_MAPTILER_KEY || "";
export const GOOGLE_CLIENT_ID = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID || "";

export type PlaceResult = { name: string; lat: number; lng: number };

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

let refreshPromise: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const csrf = readCookie("coride_csrf");
        const res = await fetch(`${API_URL}/auth/refresh`, {
          method: "POST",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
            ...(csrf ? { "X-CSRF-Token": csrf } : {}),
          },
        });
        return res.ok;
      } catch {
        return false;
      } finally {
        refreshPromise = null;
      }
    })();
  }
  return refreshPromise;
}

export async function api<T = any>(
  path: string,
  opts: { method?: string; body?: any; retryAuth?: boolean } = {}
): Promise<T> {
  const method = opts.method || (opts.body ? "POST" : "GET");
  const csrf = readCookie("coride_csrf");
  const res = await fetch(`${API_URL}${path}`, {
    method,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(method !== "GET" && csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });

  if (res.status === 401 && opts.retryAuth !== false && !path.startsWith("/auth/")) {
    const ok = await tryRefresh();
    if (ok) {
      return api<T>(path, { ...opts, retryAuth: false });
    }
  }

  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const detail = data?.detail;
    const msg =
      typeof detail === "string"
        ? detail
        : detail?.message
          ? detail.message
          : detail
            ? JSON.stringify(detail)
            : `HTTP ${res.status}`;
    throw Object.assign(new Error(msg), { status: res.status, detail });
  }
  return data as T;
}

export async function logoutSession(): Promise<void> {
  try {
    await api("/auth/logout", { method: "POST", retryAuth: false });
  } catch { }
}

export async function getWsTicket(): Promise<string> {
  const res = await api<{ ticket: string }>("/auth/ws-ticket", { method: "POST" });
  return res.ticket;
}

export const rupees = (paise: number | null | undefined) => {
  if (paise == null) return "-";
  const whole = Math.floor(paise / 100);
  return `\u20b9${whole.toLocaleString("en-IN")}`;
};

export async function searchPlaces(query: string): Promise<PlaceResult[]> {
  const q = query.trim();
  if (q.length < 2 || !MAPTILER_KEY) return [];
  const url = `https://api.maptiler.com/geocoding/${encodeURIComponent(q)}.json?key=${MAPTILER_KEY}&limit=5&country=in`;
  const res = await fetch(url);
  if (!res.ok) return [];
  const data = await res.json();
  return (data.features || []).map((f: any) => ({
    name: f.place_name || f.text,
    lng: Number(f.center[0]),
    lat: Number(f.center[1]),
  }));
}

export async function reverseGeocode(lat: number, lng: number): Promise<string> {
  if (!MAPTILER_KEY) return `${lat.toFixed(4)}, ${lng.toFixed(4)}`;
  try {
    const res = await fetch(
      `https://api.maptiler.com/geocoding/${lng},${lat}.json?key=${MAPTILER_KEY}&limit=1`
    );
    if (!res.ok) return `${lat.toFixed(4)}, ${lng.toFixed(4)}`;
    const data = await res.json();
    return data.features?.[0]?.place_name || `${lat.toFixed(4)}, ${lng.toFixed(4)}`;
  } catch {
    return `${lat.toFixed(4)}, ${lng.toFixed(4)}`;
  }
}

export async function getRoadRoute(
  from: { lat: number; lng: number },
  to: { lat: number; lng: number }
): Promise<{ coords: [number, number][]; distanceKm: number; durationMin: number } | null> {
  try {
    const url = `https://router.project-osrm.org/route/v1/driving/${from.lng},${from.lat};${to.lng},${to.lat}?overview=full&geometries=geojson`;
    const res = await fetch(url);
    if (!res.ok) return null;
    const data = await res.json();
    const route = data.routes?.[0];
    if (!route) return null;
    return {
      coords: route.geometry.coordinates.map((c: [number, number]) => [c[1], c[0]]),
      distanceKm: Math.round((route.distance / 1000) * 10) / 10,
      durationMin: Math.round(route.duration / 60),
    };
  } catch {
    return null;
  }
}
