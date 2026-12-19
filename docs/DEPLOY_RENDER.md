# Deploying NOMAD on Render (Free — 750 hrs/mo, No Credit Card)

NOMAD includes a `render.yaml` Blueprint that builds the multi-stage `Dockerfile` (React **NOMAD Studio** UI + FastAPI REST/WebSocket API in one container).

## 1-Click Blueprint Deploy
1. Open this link (sign in with GitHub if prompted):
   **https://render.com/deploy?repo=https://github.com/chellamuthukumar001/NOMAD-Agent**
2. When Render prompts for **`OPENROUTER_API_KEY`**, paste a *(rotated)* key from https://openrouter.ai/keys.
3. Click **Apply** (or **Deploy Blueprint**).

Render builds the Docker image (~3–5 minutes) and exposes your live URL at:
`https://nomad-agent-<id>.onrender.com`

## Notes on Render's Free Tier
- **Health check:** Configured to `/health`.
- **Cold starts:** Free Render services sleep after 15 minutes of inactivity and wake in ~50 seconds on the next request.
- **Storage:** SQLite state in `/data` resets on redeploy/spin-down on free instances. For persistent cloud history across deploys, attach a free external PostgreSQL database (e.g., Supabase or Neon) and set `NOMAD_DATABASE_URL`.
- **Sandboxing:** PaaS containers cannot run nested Docker, so `NOMAD_SANDBOX_BACKEND=local_dev` is used with `policies/default.yaml` approval gates active.
