# Self-hosting

The open-source build runs the API on Node.js 22.18+.

## Running locally

```bash
npm install
npm run dev
```

The API listens on `http://localhost:3000` with an in-memory store and a small demo workspace.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `3000` | HTTP port |
| `SESSION_SECRET` | dev value | Signs session cookies; set a long random value in production |
| `COOKIE_DOMAIN` | `localhost` | Domain shared by the web app and the API |
| `SECURE_COOKIES` | `false` | Adds `Secure` to the session cookie |

Hosted Tickbento runs the same API on Postgres behind a TLS-terminating proxy.
