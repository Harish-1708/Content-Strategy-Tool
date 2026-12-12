// Run by tests/test_cloudflare_worker.py under node: prints one JSON object of results.
import { generateKeyPairSync } from "node:crypto";
import { handle, validate, neutralise, Guard, sheetsApi, headerFor } from "../../cloudflare-worker/worker.js";

const TOKEN = "k7Qx2mZp9Lw4Vb8Nc3Rt6Yh1Fs5Dg0";
const out = {};
const req = (method, path, body, token = TOKEN, ip = "1.1.1.1") => new Request("https://w.example" + path, { method, headers: { Authorization: "Bearer " + token, "CF-Connecting-IP": ip }, body: body ? JSON.stringify(body) : undefined });
const good = { action: "decision", brand: "swoveralls", tab: "Decisions", values: { id: "BR-1", decision: "approve" } };

const wrote = [];
const api = { write: async (b, t, r) => wrote.push([b, t, r]), read: async () => [{ id: "BR-1" }] };
const env = { WRITE_API_TOKEN: TOKEN };
const deps = { api };
let r = await handle(req("POST", "/write", good), env, deps);
out.write = [r.status, wrote.length, wrote[0] && wrote[0][2]];
r = await handle(req("POST", "/write", good, "x".repeat(30)), env, deps);
out.wrong = r.status;
const deps2 = { api, guard: new Guard(TOKEN, () => 0) };
for (let i = 0; i < 10; i++) await handle(req("POST", "/write", good, "x".repeat(30), "9.9.9.9"), env, deps2);
out.locked = (await handle(req("POST", "/write", good, TOKEN, "9.9.9.9"), env, deps2)).status;
out.other_caller = (await handle(req("POST", "/write", good, TOKEN, "2.2.2.2"), env, deps2)).status;
out.weak_token = (await handle(req("POST", "/write", good, "t".repeat(30)), { WRITE_API_TOKEN: "t".repeat(30) }, { api })).status;
out.short_token = (await handle(req("POST", "/write", good, "short"), { WRITE_API_TOKEN: "short" }, { api })).status;
out.bad_tab = validate({ ...good, tab: "Secrets" })[1];
out.bad_col = validate({ ...good, values: { id: "1", formula: "=1" } })[1];
out.formula = ["=1", "+1", "-1", "@x", "ok"].map(neutralise);
out.read = (await handle(req("GET", "/read?brand=swoveralls&tab=Decisions"), env, deps)).status;
out.read_bad = (await handle(req("GET", "/read?brand=swoveralls&tab=Secrets"), env, deps)).status;
out.health = await (await handle(new Request("https://w.example/healthz"), env, deps)).json();

// the Sheets side against a recording fake of Google's REST API, with a REAL generated RSA key (so the JWT signing runs)
const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048, privateKeyEncoding: { type: "pkcs8", format: "pem" }, publicKeyEncoding: { type: "spki", format: "pem" } });
const calls = [];
const fakeFetch = async (url, init = {}) => {
  calls.push([init.method || "GET", url, init.body || ""]);
  const ok = (j) => new Response(JSON.stringify(j), { status: 200 });
  if (url.startsWith("https://oauth2.googleapis.com/token")) return ok({ access_token: "tok" });
  if (url.includes("?fields=sheets.properties.title")) return ok({ sheets: [{ properties: { title: "Other" } }] });
  return ok({ values: [headerFor("Decisions")] });
};
const e2 = { SHEETS_JSON: JSON.stringify({ swoveralls: "SHEETID" }), GOOGLE_SERVICE_ACCOUNT_JSON: JSON.stringify({ client_email: "svc@x.iam", private_key: privateKey }) };
await sheetsApi(e2, fakeFetch).write("swoveralls", "Decisions", ["BR-1", "approve", "", ""]);
out.sheets_calls = calls.map((c) => c[0] + " " + c[1].replace("https://sheets.googleapis.com/v4/spreadsheets/", "S/").replace("https://oauth2.googleapis.com/token", "TOKEN"));
out.append_raw = calls.some((c) => c[1].includes(":append?valueInputOption=RAW"));
out.created_tab = calls.some((c) => c[1].endsWith(":batchUpdate") && c[2].includes("addSheet"));
let refused = "";
try {
  const f2 = async (url, init = {}) => url.startsWith("https://oauth2") ? new Response(JSON.stringify({ access_token: "t" }), { status: 200 }) : url.includes("?fields=") ? new Response(JSON.stringify({ sheets: [{ properties: { title: "Decisions" } }] }), { status: 200 }) : new Response(JSON.stringify({ values: [["wrong", "header"]] }), { status: 200 });
  await sheetsApi(e2, f2).write("swoveralls", "Decisions", ["1", "approve", "", ""]);
} catch (e) { refused = String(e.message); }
out.other_shape = refused;
console.log(JSON.stringify(out));
