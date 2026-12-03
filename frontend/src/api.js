// Thin wrapper over the Django REST API (/api/), plus a small in-memory cache for GETs.
const cache = new Map();

const SESS = "on_session_v1";
export function getSession() {
  try { return localStorage.getItem(SESS) || ""; } catch { return ""; }
}
export function setSession(k) {
  try { k ? localStorage.setItem(SESS, k) : localStorage.removeItem(SESS); } catch { /* ignore */ }
}
function headers(extra = {}) {
  const h = { Accept: "application/json", ...extra };
  const s = getSession();
  if (s) h.Authorization = `Bearer ${s}`;
  return h;
}

export async function get(path, { fresh = false } = {}) {
  if (!fresh && cache.has(path)) return cache.get(path);
  const res = await fetch(`/api/${path}`, { headers: headers() });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  cache.set(path, data);
  return data;
}

export async function post(path, body, method = "POST") {
  const res = await fetch(`/api/${path}`, {
    method,
    headers: headers({ "Content-Type": "application/json" }),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || data.message || `HTTP ${res.status}`);
    err.data = data;
    throw err;
  }
  return data;
}

export function qs(params) {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, v);
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}

// ---- local profile (browser only; used for matching and the chat agent)
const PKEY = "on_profile_v1";
export function loadProfile() {
  try {
    return JSON.parse(localStorage.getItem(PKEY)) || null;
  } catch {
    return null;
  }
}
export function saveProfile(p, { sync = true } = {}) {
  if (sync && p && getSession()) post("me/", p, "PUT").catch(() => {});
  try {
    localStorage.setItem(PKEY, JSON.stringify(p));
  } catch {
    /* private mode */
  }
  window.dispatchEvent(new Event("profile-changed"));
}
