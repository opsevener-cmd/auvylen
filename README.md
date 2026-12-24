# Auvylen

Auvylen helps adults choose and improve photos of themselves. It is a website in English and
Simplified Chinese, built with Next.js, FastAPI, PostgreSQL and Redis.

> **This repository is public.** Never commit photos, ratings, model weights, consent or approval
> documents, exports, passwords or keys.

## What it does

| Part | Page | Status |
| --- | --- | --- |
| **Gemini photo check**: ranks 1–5 photos, gives photo tips and appearance feedback | `/photo-check/gemini` | Main product. Switch: `FREE_HOOK_ENABLED` |
| **Auvylen V1**: our own model gives a 1–7 score after an 18+ step and a Gemini screening | `/photo-check/auvylen-v1` | Built. Opened with its own switch on the server |
| **V1 score inside the Gemini check** | `/photo-check/gemini` | Built. Has its own switch on the server |
| **Accounts, Credits and redemption codes** | `/account` | In use |
| **Buying Credits with Stripe** | `/credits/purchase` | Test mode only. No real payments |
| **Studies**: consented portraits and human ratings, including the V2 holdout | `/research/studies` | Built. Real collection is off until its review is recorded |
| **Personal preference models** | `/research` | Private research |
| **1–10 scoring model** | `/research/aesthetic` | Off until a trained model passes the release gate |
| **V2** | – | In development. Not available to users |

The code cannot show what is switched on right now. Ask the server with the
[monitoring command](docs/photo-models.md#monitoring).

## Find your way

| I want to… | Read |
| --- | --- |
| Update, back up, restore or roll back the live site | [docs/vps-restore.md](docs/vps-restore.md) |
| Turn Auvylen V1 on or off | [docs/v1-rollout.md](docs/v1-rollout.md) |
| Understand the photo check and its models | [docs/photo-check.md](docs/photo-check.md), [docs/photo-models.md](docs/photo-models.md) |
| Run a study or the V2 holdout | [docs/phase7a/README.md](docs/phase7a/README.md), [docs/phase7a/holdout-campaign.md](docs/phase7a/holdout-campaign.md) |
| Run or test the code | [docs/development.md](docs/development.md) |
| Know the rules every change must follow | [AGENTS.md](AGENTS.md) |
| Find anything else | [docs/README.md](docs/README.md) |

## Folders

```text
apps/web/             Website (Next.js, TypeScript)
services/api/         API, worker jobs, database migrations (FastAPI)
services/inference/   Our own models and training code. A Python package, not a separate server
packages/contracts/   Data shapes shared by the API and the website
infra/                Caddy (web server) configuration
scripts/              Backup, model and maintenance commands
research/             Model experiments. Never part of the live site
docs/                 Current guides. Old reports are in docs/history/
```

Some code, database and Docker names still say `aevyra`, the old brand. **Do not rename them**: the live
data depends on them ([why](docs/brand-rename.md)).

### Which Compose and env file?

| File | Use |
| --- | --- |
| `docker-compose.prod.yml` + `.env.production` | **The live server**, always with `-p auvylen-b` |
| `docker-compose.yml` + `.env` | Local PostgreSQL and Redis for development |
| `docker-compose.prod.local.yml` | Tests the production setup on one machine and in CI |
| `docker-compose.cloud.yml`, `docker-compose.cloud.local.yml`, `.env.cloud.example` | Alternative cloud setup, tested in CI. Not the live server |
| `docker-compose.pilot.yml`, `.env.pilot.example` | Old tunnel pilot. Not in use |

## How changes reach the site

1. Work on a branch and open a pull request into `main`.
2. Merge when every check passes, then delete the branch.
3. Back up and deploy by hand on the server ([steps](docs/vps-restore.md#update-procedure)). **Merging does not deploy.**
