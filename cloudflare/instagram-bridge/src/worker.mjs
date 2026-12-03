// This helper receives short-lived OAuth codes, never provider access tokens or
// media. Durable Objects make consuming a code atomic, including concurrent polls.
const encoder = new TextEncoder();
const expiryMs = 10 * 60 * 1000;
const statePattern = /^[A-Za-z0-9_-]{40,128}$/;
const headers = {
  "Cache-Control": "no-store",
  "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
};

function reply(value, status = 200) {
  return new Response(JSON.stringify(value), { status, headers: { ...headers, "Content-Type": "application/json" } });
}

async function digest(value) {
  const bytes = await crypto.subtle.digest("SHA-256", encoder.encode(value));
  return Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
}

async function equal(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || !right) return false;
  // Equal-size digests avoid leaking the configured secret through length/time.
  const a = await digest(left), b = await digest(right);
  let difference = 0;
  for (let i = 0; i < a.length; i++) difference |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return difference === 0;
}

function bearer(request) {
  const value = request.headers.get("Authorization") || "";
  return value.startsWith("Bearer ") ? value.slice(7) : "";
}

export class OAuthTransaction {
  constructor(state) { this.state = state; }

  async fetch(request) {
    // Worker authorizes registration and routes only a validated state to this
    // object. Storage transactions ensure a code can be handed off only once.
    const route = new URL(request.url).pathname;
    if (route === "/register" && request.method === "PUT") {
      const { poll_token } = await request.json();
      if (!statePattern.test(poll_token || "")) return reply({ error: "invalid_pairing" }, 400);
      const value = { poll_hash: await digest(poll_token), expires_at: Date.now() + expiryMs };
      const created = await this.state.storage.transaction(async txn => {
        if (await txn.get("request")) return false;
        await txn.put("request", value);
        return true;
      });
      if (!created) return reply({ error: "already_registered" }, 409);
      await this.state.storage.setAlarm(value.expires_at);
      return reply({ state: "pending" }, 201);
    }
    if (route === "/callback" && request.method === "POST") {
      const result = await request.json();
      const accepted = await this.state.storage.transaction(async txn => {
        const value = await txn.get("request");
        if (!value || value.expires_at < Date.now() || value.consumed || value.code || value.error) return false;
        if (result.code && typeof result.code === "string" && result.code.length <= 4096) value.code = result.code;
        else value.error = "authorization_rejected";
        await txn.put("request", value);
        return true;
      });
      return reply({ accepted }, accepted ? 200 : 400);
    }
    if (route === "/poll" && request.method === "GET") {
      const hash = await digest(bearer(request));
      const result = await this.state.storage.transaction(async txn => {
        const value = await txn.get("request");
        if (!value || value.expires_at < Date.now() || value.poll_hash !== hash) return { status: 404, value: { error: "not_found" } };
        if (value.consumed) return { status: 410, value: { error: "already_consumed" } };
        if (!value.code && !value.error) return { status: 202, value: { state: "pending" } };
        const response = value.code ? { code: value.code } : { error: value.error };
        delete value.code;
        delete value.error;
        value.consumed = true;
        await txn.put("request", value);
        return { status: 200, value: response };
      });
      return reply(result.value, result.status);
    }
    return reply({ error: "not_found" }, 404);
  }

  async alarm() { await this.state.storage.deleteAll(); }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.protocol !== "https:") return reply({ error: "https_required" }, 400);
    if (url.pathname === "/health" && request.method === "GET") return reply({ service: "clipfarm-instagram-bridge", version: 1 });
    const matched = url.pathname.match(/^\/v1\/transactions\/([A-Za-z0-9_-]{40,128})$/);
    if (matched) {
      const id = env.OAUTH.idFromName(matched[1]);
      const object = env.OAUTH.get(id);
      if (request.method === "PUT") {
        if (!await equal(bearer(request), env.LOCAL_PAIR_SECRET)) return reply({ error: "unauthorized" }, 401);
        const raw = await request.text();
        if (raw.length > 4096) return reply({ error: "too_large" }, 413);
        try { JSON.parse(raw); } catch { return reply({ error: "invalid_json" }, 400); }
        return object.fetch(new Request("https://internal/register", { method: "PUT", body: raw }));
      }
      if (request.method === "GET") return object.fetch(new Request("https://internal/poll", { headers: { Authorization: request.headers.get("Authorization") || "" } }));
    }
    if (url.pathname === "/oauth/callback" && request.method === "GET") {
      const state = url.searchParams.get("state") || "";
      if (!statePattern.test(state)) return reply({ error: "invalid_state" }, 400);
      const object = env.OAUTH.get(env.OAUTH.idFromName(state));
      const result = await object.fetch(new Request("https://internal/callback", { method: "POST", body: JSON.stringify({ code: url.searchParams.get("code"), error: !!url.searchParams.get("error") }) }));
      const okay = result.status === 200;
      return new Response(okay ? "Authorization received. Return to ClipFarm on your Mac to finish connecting." : "This authorization request is invalid or expired. Start again in ClipFarm.",
        { status: okay ? 200 : 400, headers: { ...headers, "Content-Type": "text/plain; charset=utf-8" } });
    }
    if (url.pathname === "/webhooks" && request.method === "GET") {
      if (url.searchParams.get("hub.mode") === "subscribe" && await equal(url.searchParams.get("hub.verify_token"), env.WEBHOOK_VERIFY_TOKEN))
        return new Response(url.searchParams.get("hub.challenge") || "", { headers });
      return reply({ error: "verification_failed" }, 403);
    }
    if (url.pathname === "/webhooks" && request.method === "POST") {
      const signature = request.headers.get("X-Hub-Signature-256") || "";
      if (!/^sha256=[0-9a-f]{64}$/.test(signature) || !env.META_APP_SECRET) return reply({ error: "invalid_signature" }, 403);
      const raw = await request.arrayBuffer();
      if (raw.byteLength > 1024 * 1024) return reply({ error: "too_large" }, 413);
      const expected = Uint8Array.from(signature.slice(7).match(/../g), x => parseInt(x, 16));
      const key = await crypto.subtle.importKey("raw", encoder.encode(env.META_APP_SECRET), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
      if (!await crypto.subtle.verify("HMAC", key, expected, raw)) return reply({ error: "invalid_signature" }, 403);
      // V1 acknowledges validated events without storing payloads. The local
      // publisher checks account authorization and remote processing directly.
      return reply({ received: true });
    }
    return reply({ error: "not_found" }, 404);
  },
};
