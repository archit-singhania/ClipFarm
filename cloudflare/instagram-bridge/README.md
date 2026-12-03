# ClipFarm Instagram HTTPS helper

This is deployed to **your** Cloudflare account. It handles Meta's HTTPS OAuth
redirect and signed webhook endpoint. Videos and provider access/refresh tokens
remain on the Mac. OAuth codes are held for at most ten minutes and consumed once
using a Durable Object storage transaction. Request logging is disabled in the
configuration; do not enable query-string analytics or log callback URLs.

From this directory:

```sh
npm install
npx wrangler login
npx wrangler secret put LOCAL_PAIR_SECRET
npx wrangler secret put META_APP_SECRET
npx wrangler secret put WEBHOOK_VERIFY_TOKEN
npm run deploy
```

Generate separate random secrets of at least 32 bytes for `LOCAL_PAIR_SECRET` and
`WEBHOOK_VERIFY_TOKEN`. `META_APP_SECRET` is the Meta app secret. The local pairing
secret is also entered in ClipFarm and stored in the macOS Keychain. No secret
belongs in `wrangler.jsonc`, source control, a screenshot or a chat message.

If the deployment URL is `https://clipfarm-instagram-bridge.YOUR.workers.dev`:

- OAuth redirect: `https://clipfarm-instagram-bridge.YOUR.workers.dev/oauth/callback`
- Webhook URL: `https://clipfarm-instagram-bridge.YOUR.workers.dev/webhooks`
- Helper origin entered in ClipFarm: `https://clipfarm-instagram-bridge.YOUR.workers.dev`

Meta requires the exact redirect to be allowed in its app configuration. Use
`WEBHOOK_VERIFY_TOKEN` when verifying the endpoint in the Meta Dashboard. Register
only webhook subscriptions actually required by the configured Instagram use
case; ClipFarm does not read messages or send replies. V1 verifies and acknowledges
events without retaining them; delivery reconciliation is performed from the Mac.

The helper is not a scheduler. A sleeping or disconnected Mac holds missed posts
for rescheduling. Deploying this helper does not connect an account or publish a
video. Run `npm test` for local protocol/security checks.
