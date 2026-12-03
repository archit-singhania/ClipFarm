import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import test from "node:test";
import worker, { OAuthTransaction } from "../src/worker.mjs";

globalThis.crypto ||= webcrypto;

function fixture() {
  const objects = new Map();
  const env = { LOCAL_PAIR_SECRET: "local-secret", WEBHOOK_VERIFY_TOKEN: "verify-secret", META_APP_SECRET: "app-secret" };
  env.OAUTH = {
    idFromName: value => value,
    get(id) {
      if (!objects.has(id)) {
        const values = new Map();
        const storage = { get: async key => structuredClone(values.get(key)), put: async (key, value) => values.set(key, structuredClone(value)),
          deleteAll: async () => values.clear(), setAlarm: async () => {}, transaction: async fn => fn(storage) };
        objects.set(id, new OAuthTransaction({ storage }));
      }
      return objects.get(id);
    },
  };
  return (path, options = {}) => worker.fetch(new Request("https://bridge.example" + path, options), env);
}

test("registration requires installation secret and OAuth code is consumed once", async () => {
  const fetch = fixture(), state = "s".repeat(43), poll = "p".repeat(43), route = "/v1/transactions/" + state;
  assert.equal((await fetch(route, { method: "PUT", body: JSON.stringify({ poll_token: poll }) })).status, 401);
  assert.equal((await fetch(route, { method: "PUT", headers: { Authorization: "Bearer local-secret" }, body: JSON.stringify({ poll_token: poll }) })).status, 201);
  assert.equal((await fetch(route, { headers: { Authorization: "Bearer " + poll } })).status, 202);
  assert.equal((await fetch("/oauth/callback?state=" + state + "&code=one-time-code")).status, 200);
  assert.equal((await fetch(route, { headers: { Authorization: "Bearer wrong-token" } })).status, 404);
  const handoff = await fetch(route, { headers: { Authorization: "Bearer " + poll } });
  assert.deepEqual(await handoff.json(), { code: "one-time-code" });
  assert.equal((await fetch(route, { headers: { Authorization: "Bearer " + poll } })).status, 410);
  assert.equal((await fetch("/oauth/callback?state=" + state + "&code=replay")).status, 400);
});

test("unknown state, webhook verification and invalid signatures are rejected", async () => {
  const fetch = fixture();
  assert.equal((await fetch("/oauth/callback?state=unknown&code=x")).status, 400);
  assert.equal((await fetch("/webhooks?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=hi")).status, 403);
  assert.equal(await (await fetch("/webhooks?hub.mode=subscribe&hub.verify_token=verify-secret&hub.challenge=hi")).text(), "hi");
  assert.equal((await fetch("/webhooks", { method: "POST", body: "{}", headers: { "X-Hub-Signature-256": "sha256=" + "0".repeat(64) } })).status, 403);
});

test("valid HMAC webhook is acknowledged without retaining payload", async () => {
  const fetch = fixture(), body = '{"object":"instagram"}', enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode("app-secret"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const signature = Array.from(new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(body))), n => n.toString(16).padStart(2, "0")).join("");
  const result = await fetch("/webhooks", { method: "POST", body, headers: { "X-Hub-Signature-256": "sha256=" + signature } });
  assert.equal(result.status, 200);
  assert.deepEqual(await result.json(), { received: true });
});
