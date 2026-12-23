export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const WS_URL = API_URL.replace(/^http/, "ws");
export const MAPTILER_KEY = process.env.NEXT_PUBLIC_MAPTILER_KEY || "";

export const TOKEN_KEY = "coride_token";

export function getToken(): string | null {
  try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
}
export function setToken(t: string | null) {
  try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } catch {}
}

export async function api<T = any>(path: string, opts: { method?: string; body?: any } = {}): Promise<T> {
  const token = getToken();
  const res = await fetch(`${API_URL}${path}`, {
    method: opts.method || (opts.body ? "POST" : "GET"),
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const detail = data?.detail;
    const msg = typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : `HTTP ${res.status}`;
    throw Object.assign(new Error(msg), { status: res.status });
  }
  return data as T;
}

export const rupees = (paise: number | null | undefined) =>
  paise == null ? "-" : `\u20b9${(paise / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export const PLACES: Record<string, { lat: number; lng: number }> = {
  "HSR Layout Sector 2": { lat: 12.9116, lng: 77.6474 },
  "Koramangala 4th Block": { lat: 12.9352, lng: 77.6245 },
  "Indiranagar 100ft Road": { lat: 12.9719, lng: 77.6412 },
  "Whitefield ITPL": { lat: 12.9863, lng: 77.737 },
  "KIA Terminal 1": { lat: 13.1989, lng: 77.7068 },
  "KIA Terminal 2": { lat: 13.1969, lng: 77.713 },
  "Electronic City Phase 1": { lat: 12.8452, lng: 77.6602 },
  "MG Road": { lat: 12.9756, lng: 77.6068 },
  "Coorg (Madikeri)": { lat: 12.4244, lng: 75.7382 },
};
