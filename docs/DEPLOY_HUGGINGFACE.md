# Deploying NOMAD on Hugging Face Spaces (Free — 2 vCPU / 16 GB RAM)

NOMAD's root `Dockerfile` is a single multi-stage image that builds the React **NOMAD Studio** dashboard and serves it alongside the FastAPI REST + WebSocket API on port **`7860`**.

## Step 1: Create the Space
1. Go to **https://huggingface.co/new-space**
2. **Space name:** `nomad-agent`
3. **License:** `mit`
4. **SDK:** Select **Docker** → **Blank**
5. **Hardware:** **CPU basic · 2 vCPU · 16 GB RAM · Free**
6. Click **Create Space**.

## Step 2: Add Your Secret Key
In your new Space, open **Settings → Variables and secrets**:
- Add a **Secret** named **`OPENROUTER_API_KEY`** with your *(rotated)* OpenRouter key from https://openrouter.ai/keys.
- *(Optional)* Add **Variables**:
  - `NOMAD_OPENROUTER_MODEL` = `openrouter/free`
  - `NOMAD_OPENROUTER_SITE_URL` = `https://huggingface.co/spaces/<YOUR_HF_USERNAME>/nomad-agent`
  - `NOMAD_OPENROUTER_APP_NAME` = `NOMAD`

> [!WARNING]
> Never commit `.env` or paste API keys into your Space README or Dockerfile. Always store keys under **Settings → Secrets**.

## Step 3: Push NOMAD to the Space
Copy the Space's Git URL (`https://huggingface.co/spaces/<YOUR_HF_USERNAME>/nomad-agent`), then run:

```bash
cd "NOMAD-Agent"
git remote add hf https://huggingface.co/spaces/<YOUR_HF_USERNAME>/nomad-agent
git push hf main
```

When prompted for password, paste a Hugging Face **Write** access token from https://huggingface.co/settings/tokens.

*(If Hugging Face asks for Space metadata in `README.md`, prepend this block at the top of the Space's `README.md` only:)*
```yaml
---
title: NOMAD Agent
emoji: 🧭
colorFrom: blue
colorTo: red
sdk: docker
app_port: 7860
pinned: false
---
```

Hugging Face will automatically build the Docker image (takes ~2–4 minutes) and serve **NOMAD Studio** live at:
`https://<YOUR_HF_USERNAME>-nomad-agent.hf.space`
