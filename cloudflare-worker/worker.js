// The write API as a CLOUDFLARE WORKER: the NO-CARD variant of cloudrun/write-api (F28 R9). Same endpoints, same whitelist, same rules; Cloudflare Workers' free plan needs no card.
// Built, tested (tests/test_cloudflare_worker.py runs this file under node) and NOT switched on. Sheets and Drive stay the data store.
//   GET  /healthz            -> {ok, writes, reads, token_configured}
//   GET  /read?brand=&tab=   -> the last rows of Decisions or Controls        (Authorization: Bearer <WRITE_API_TOKEN>)
//   POST /write              -> append one row                                (same header)
// Secrets (Worker secrets, never in chat): WRITE_API_TOKEN (24+ characters), GOOGLE_SERVICE_ACCOUNT_JSON. Variables: SHEETS_JSON ({"brand": "spreadsheetId"} the same ids as sheets.yaml), ALLOWED_ORIGIN.
// Optional KV binding LOCKS keeps the per-caller lock-out across the Worker's instances; without it the lock-out is per instance (weaker, and said so in /healthz).
import GENERATED_SHEETS from "./sheets.generated.json" with { type: "json" };
export const ACTIONS = {
  decision: { tabs: ["Decisions"], columns: ["id", "decision", "note", "by"] },
  control: { tabs: ["Controls"], columns: ["key", "value", "by"] },
};
export const READABLE = ["Decisions", "Controls"];
export const MAX_BODY = 8192, LOCK_AFTER = 10, LOCK_WINDOW_MS = 300000;

export function headerFor(tab) {
  for (const r of Object.values(ACTIONS)) if (r.tabs.includes(tab)) return ["at", ...r.columns];
  return [];
}
export function neutralise(v) {
  const s = String(v ?? "").slice(0, 500);
  return ["=", "+", "-", "@", "\t", "\r"].includes(s[0]) ? "'" + s : s;
}
const isSlug = (b) => typeof b === "string" && b.length > 0 && /^[A-Za-z0-9_-]+$/.test(b);

export function validate(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) return [null, "the body must be a JSON object"];
  const rule = ACTIONS[body.action];
  if (!rule) return [null, `unknown action '${body.action}' (allowed: ${Object.keys(ACTIONS).join(", ")})`];
  if (!rule.tabs.includes(body.tab)) return [null, `the tab '${body.tab}' is not writable by '${body.action}' (allowed: ${rule.tabs.join(", ")})`];
  if (!isSlug(body.brand)) return [null, "brand must be a slug"];
  const values = body.values;
  if (!values || typeof values !== "object" || Array.isArray(values) || Object.keys(values).length === 0) return [null, "values must be a non-empty object"];
  const extra = Object.keys(values).filter((k) => !rule.columns.includes(k)).sort();
  if (extra.length) return [null, `column(s) not writable: ${extra.join(", ")} (allowed: ${rule.columns.join(", ")})`];
  return [{ brand: body.brand, tab: body.tab, row: rule.columns.map((c) => neutralise(values[c])), columns: rule.columns }, ""];
}

function safeEqual(a, b) {                                  // constant time over the longer length
  const x = new TextEncoder().encode(a), y = new TextEncoder().encode(b);
  let d = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) d |= (x[i] || 0) ^ (y[i] || 0);
  return d === 0;
}

export class Guard {
  constructor(token, now = () => Date.now(), kv = null) { this.token = token || ""; this.now = now; this.kv = kv; this.misses = new Map(); }
  async _get(caller) {
    const t = this.now();
    let list = this.misses.get(caller) || [];
    if (this.kv) { try { list = JSON.parse((await this.kv.get("miss:" + caller)) || "[]"); } catch (e) { list = []; } }
    return list.filter((x) => t - x < LOCK_WINDOW_MS);
  }
  async _put(caller, list) {
    this.misses.set(caller, list);
    if (this.kv) await this.kv.put("miss:" + caller, JSON.stringify(list), { expirationTtl: 600 });
  }
  async allowed(header, caller = "unknown") {
    const mine = await this._get(caller);
    if (mine.length >= LOCK_AFTER) return [false, "locked: too many wrong tokens from this address, wait five minutes"];
    if (!this.token || this.token.length < 24 || new Set(this.token).size < 10) return [false, "the service has no strong token (24+ characters, at least 10 different ones) configured, so it refuses every write"];          // F29: without a shared lock-out store a weak token would be guessable, so a weak token is refused outright
    const sent = String(header || "").startsWith("Bearer ") ? String(header).slice(7) : "";
    if (!safeEqual(sent, this.token)) { mine.push(this.now()); await this._put(caller, mine); return [false, "wrong token"]; }
    return [true, ""];
  }
}

const json = (status, obj, origin = "") => new Response(status === 204 ? null : JSON.stringify(obj), { status, headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": origin, "Access-Control-Allow-Headers": "Authorization, Content-Type", "Access-Control-Allow-Methods": "GET, POST, OPTIONS" } });

// ---- Google Sheets over REST with the service account (RS256 JWT signed with WebCrypto)
const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export async function accessToken(keyJson, fetchFn = fetch, now = () => Math.floor(Date.now() / 1000)) {
  const key = JSON.parse(keyJson);
  const head = b64u(new TextEncoder().encode(JSON.stringify({ alg: "RS256", typ: "JWT" })));
  const t = now();
  const claim = b64u(new TextEncoder().encode(JSON.stringify({ iss: key.client_email, scope: "https://www.googleapis.com/auth/spreadsheets", aud: "https://oauth2.googleapis.com/token", iat: t, exp: t + 3000 })));
  const pem = key.private_key.replace(/-----[A-Z ]+-----/g, "").replace(/\s+/g, "");
  const der = Uint8Array.from(atob(pem), (c) => c.charCodeAt(0));
  const k = await crypto.subtle.importKey("pkcs8", der, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
  const sig = b64u(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", k, new TextEncoder().encode(head + "." + claim)));
  const r = await fetchFn("https://oauth2.googleapis.com/token", { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: "grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion=" + head + "." + claim + "." + sig });
  const j = await r.json();
  if (!r.ok || !j.access_token) throw new Error("Google refused the service account (" + r.status + ")");
  return j.access_token;
}

export function sheetsApi(env, fetchFn = fetch) {
  const ids = { ...GENERATED_SHEETS, ...JSON.parse(env.SHEETS_JSON || "{}") };          // F29: the brand sheet ids come from sheets.yaml (built into sheets.generated.json); SHEETS_JSON is only an optional override
  const call = async (token, method, path, body) => {
    const r = await fetchFn("https://sheets.googleapis.com/v4/spreadsheets/" + path, { method, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error("Sheets " + r.status + ": " + String(j.error && j.error.message || "").slice(0, 160));
    return j;
  };
  const prepare = async (brand, tab) => {
    const id = ids[brand];
    if (!id) throw new Error("no sheet is configured for '" + brand + "'");
    const token = await accessToken(env.GOOGLE_SERVICE_ACCOUNT_JSON, fetchFn);
    const meta = await call(token, "GET", id + "?fields=sheets.properties.title");
    const header = headerFor(tab);
    const q = encodeURIComponent(tab);
    if (!(meta.sheets || []).some((s) => s.properties.title === tab)) {                 // create the tab with its header row
      await call(token, "POST", id + ":batchUpdate", { requests: [{ addSheet: { properties: { title: tab } } }] });
      await call(token, "PUT", id + "/values/" + q + "!A1?valueInputOption=RAW", { values: [header] });
    } else {
      const have = ((await call(token, "GET", id + "/values/" + q + "!1:1")).values || [[]])[0].slice(0, header.length);
      if (JSON.stringify(have) !== JSON.stringify(header)) throw new Error("the tab '" + tab + "' exists with a different header; refusing to write into it");
    }
    return { token, id, q };
  };
  return {
    async write(brand, tab, row) {
      const { token, id, q } = await prepare(brand, tab);
      const at = new Date().toISOString().replace(/\.\d+Z$/, "Z");
      await call(token, "POST", id + "/values/" + q + "!A1:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS", { values: [[at, ...row]] });   // RAW: never parsed as a formula
    },
    async read(brand, tab, limit) {
      const { token, id, q } = await prepare(brand, tab);
      const rows = (await call(token, "GET", id + "/values/" + q)).values || [];
      const head = rows[0] || headerFor(tab);
      return rows.slice(1).slice(-limit).reverse().map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
    },
  };
}

export async function handle(request, env, deps = {}) {
  const origin = env.ALLOWED_ORIGIN || "";
  const guard = deps.guard || (deps.guard = new Guard(env.WRITE_API_TOKEN, undefined, env.LOCKS || null));
  const api = deps.api || sheetsApi(env, deps.fetch);
  const url = new URL(request.url);
  const caller = request.headers.get("CF-Connecting-IP") || "unknown";
  if (request.method === "OPTIONS") return json(204, {}, origin);
  if (request.method === "GET" && url.pathname === "/healthz") return json(200, { ok: true, writes: Object.keys(ACTIONS).sort(), reads: READABLE, token_configured: !!env.WRITE_API_TOKEN, lockout: env.LOCKS ? "shared (KV)" : "per instance (no KV bound)" }, origin);
  if ((request.method === "POST" && url.pathname === "/write") || (request.method === "GET" && url.pathname === "/read")) {
    const [ok, why] = await guard.allowed(request.headers.get("Authorization"), caller);
    if (!ok) return json(why.startsWith("locked") ? 429 : 401, { ok: false, error: why }, origin);
    if (url.pathname === "/read") {
      const brand = url.searchParams.get("brand") || "", tab = url.searchParams.get("tab") || "";
      if (!READABLE.includes(tab) || !isSlug(brand)) return json(400, { ok: false, error: "read needs a brand slug and a tab from: " + READABLE.join(", ") }, origin);
      const limit = Math.max(1, Math.min(200, parseInt(url.searchParams.get("limit") || "50", 10) || 50));
      try { return json(200, { ok: true, brand, tab, rows: await api.read(brand, tab, limit) }, origin); }
      catch (e) { return json(502, { ok: false, error: "the Sheet read failed: " + String(e.message || e).slice(0, 200) }, origin); }
    }
    const raw = await request.text();
    if (raw.length > MAX_BODY) return json(413, { ok: false, error: "body too large" }, origin);
    let body;
    try { body = JSON.parse(raw || "{}"); } catch (e) { return json(400, { ok: false, error: "the body is not JSON" }, origin); }
    const [clean, reason] = validate(body);
    if (!clean) return json(400, { ok: false, error: reason }, origin);
    try { await api.write(clean.brand, clean.tab, clean.row); }
    catch (e) { return json(502, { ok: false, error: "the Sheet write failed: " + String(e.message || e).slice(0, 200) }, origin); }
    return json(200, { ok: true, wrote: { brand: clean.brand, tab: clean.tab, columns: ["at", ...clean.columns] } }, origin);
  }
  return json(404, { ok: false, error: "not found" }, origin);
}

export default { fetch: (request, env) => handle(request, env) };
