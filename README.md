# ZORA

**A decision-support tool for Zoho partner consultants.** ZORA reads a consultant's client meeting notes, turns them into a clear list of requirements, and drafts a recommendation of Zoho products and plans, with sources, warnings and open questions. It covers **Zoho Books, Zoho Billing and Zoho Procurement** (India).

A consultant reviews every draft. ZORA does not replace them.

> Not an official Zoho product. Use anonymised notes only.

## The main idea

**The AI reads and explains. Verified data and plain code decide.**

| Job | Done by | Never by |
|---|---|---|
| Understanding the client's notes, writing explanations | The AI model | |
| Finding supporting evidence in Zoho's help pages | Search over official help pages (RAG) | Deciding what a plan includes |
| Deciding whether a plan has a feature or enough users | Code, checking a table of verified plan facts | The AI model |

A small AI model can be confidently wrong. So it never decides whether a plan includes a feature: code checks every requirement against **149 plan facts** taken from Zoho's official plan comparison pages, each with its source and the date it was checked. An unknown fact counts as "not supported", never as "yes".

## What it does

**1. Draft a recommendation from client notes**

```
Client notes
   │
   ▼
Router ─────────── is this client notes, a question about Zoho, or neither?
   │
   ▼
Extract (AI) ───── a list of requirements, each tied to a quote from the notes
   │
   ▼
Guardrails (code)  flags personal data, removes AI claims about Zoho, keeps user and location counts
   │
   ▼
Eligibility (code) checks each plan against the verified plan facts
   │
   ▼
Evidence (search)  finds help-page extracts for each requirement
   │
   ▼
Report ─────────── suggested product and plan, sources, cautions, questions for the client
```

**2. Answer questions about Zoho** ("Can Zoho Billing apply coupons?")

The answer is built only from extracts of Zoho's official help pages, and every sentence must cite one. Code then removes any sentence that:
- cites nothing
- names a plan or a price
- claims Zoho lacks something
- isn't supported by the extract it cites

A verified plan table is shown beside the answer.

## Technology

| Part | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL 18 with pgvector (vector search plus full-text search) |
| AI models | Self-hosted with Ollama: `qwen3:4b` (language) and `nomic-embed-text` (embeddings). Client notes never go to an outside AI service. |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS |
| Testing | Pytest, Vitest, plus model evaluations |
| Delivery | Docker Compose, Caddy (HTTPS), GitHub Actions CI, AWS EC2 |

## Project layout

```
backend/
  app/agent/        the draft and answer steps (router, extract, guardrails, eligibility, evidence, report, answer)
  app/retrieval/    hybrid search and embeddings
  app/ingestion/    loading plan facts and help pages
  app/evaluation/   scoring search, drafts, answers and the router
  app/web/          the JSON API
  app/auth/         sign-in
  data/             plan facts, the approved help-page list, evaluation cases, fictional sample notes
  tests/
frontend/           the React screen
deploy/             proxy config, backup and restore scripts
docs/               deployment guide, adding a product
```

## Running it

**On a Mac (development).** Needs PostgreSQL 18 with pgvector, Python 3.12, Node 20 and Ollama.

```sh
ollama pull qwen3:4b && ollama pull nomic-embed-text

cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                       # then edit the database settings
.venv/bin/alembic upgrade head
.venv/bin/python -m app.ingestion.plan_facts data/plan_facts/plan_facts.csv
.venv/bin/python -m app.ingestion.feature_descriptions
.venv/bin/python -m app.ingestion.documents data/sources/help_sources.csv
.venv/bin/python -m app.ingestion.embed
.venv/bin/python -m app.auth.users add USERNAME "Your Name"

cd ../frontend && npm ci && npm run build
cd ../backend && .venv/bin/uvicorn app.web.main:app --port 8000
```

Open http://127.0.0.1:8000/app/ and sign in.

**With Docker, on a server.** See [docs/deployment.md](docs/deployment.md):

```sh
cp deploy.env.example .env                 # set the password and the site address
docker compose --profile ollama up -d --build
```

## Testing and evaluation

- **Automatic tests** (384 backend tests, plus frontend tests) run on every push in GitHub Actions. They use fake AI models, so they are fast and repeatable.
- **Model evaluations** run on the development Mac against the real models, before and after every change to prompts, search or checks:

| Evaluation | What it checks | Latest result |
|---|---|---|
| Drafts | 12 fictional client notes must get exactly the expected product and plan | 12 / 12 |
| Answers | 15 questions: right features, right help pages cited, no answer when there is no evidence | 15 / 15 |
| Search | Does the right help page come first, or in the top 5? (32 questions) | 66% first, 91% in top 5 |
| Router | Notes vs questions vs off-topic (21 cases) | 20 / 21, no client notes wrongly stopped |

These sets are small and mostly written during development. Questions from real consultants are the real test.

## Security and privacy

- Sign-in accounts are created only by an administrator. Passwords are stored as argon2 hashes, and repeated failed sign-ins lock the account for 15 minutes.
- Client notes and questions are **never stored or logged**. Only timings, counts and warning codes are kept.
- AI and note text is always shown as plain text, never as HTML.
- Only the HTTPS proxy is reachable from outside. The database, app and model ports are closed.

## Known limits

- **No pricing yet.** The first version checks features and limits only; cost calculation comes later.
- **Slow on CPU-only servers.** A draft takes about 15 seconds on the development Mac and about 3 minutes on the current cloud server, which has no GPU. Long notes (over about 2,000 characters) can time out there.
- **A small model.** `qwen3:4b` sometimes misreads notes, which is why code checks its work and a consultant reviews every draft.
- **Plan facts must be kept current.** Facts older than 90 days and help pages older than 30 days are flagged as stale.

## Design documents

- [Solution document](zoho_product_recommendation_agent_solution_document.md): what to build first, and in what order
- [Production design](zoho_product_recommendation_agent_production_sdd.md): the full production architecture
- [Original system design](zoho_product_recommendation_agent_system_design.md)
