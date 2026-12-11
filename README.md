# ZORA

**A decision-support tool for Zoho partner consultants.** ZORA answers questions from Zoho's official help pages, and turns a consultant's client meeting notes into a draft recommendation of Zoho products and plans, with sources, warnings and open questions. It covers **Zoho Books, Zoho Billing and Zoho Procurement** (India).

A consultant reviews every draft. ZORA does not replace them.

> Not an official Zoho product. Use anonymised notes only.

## Assignment

**Option chosen: Option 1, Chat With Your Docs.** The document collection is 182 official Zoho help pages (1,577 chunks). ZORA answers questions about them with cited extracts, using hybrid retrieval and code checks on every sentence.

**Beyond plain RAG:** ZORA also reads client meeting notes and drafts a product and plan recommendation. The AI reads the notes, but whether a plan has a feature is decided by code against 149 verified plan facts, never by the AI.

**What it does not do (yet):**
- Questions are single-turn: there are no follow-up questions in a chat thread.
- Documents come from an approved list of help pages; users cannot upload their own.

## Screenshots

**1. Sign in:** accounts are created only by an administrator; there is no public sign-up.

![ZORA sign-in screen](docs/screenshots/01-sign-in.png)

**2. Start screen:** paste client notes to create a draft, or type a question about Zoho Books, Billing or Procurement.

![ZORA start screen](docs/screenshots/02-home.png)

**3. While it works:** each step is shown, and which steps use the AI model. An answer takes about 15–30 seconds on a laptop with a graphics chip; the steps are estimated from the elapsed time, because the server does not report progress yet.

![ZORA answering a question](docs/screenshots/03-answering.png)

**4. The answer:** an AI summary in which every sentence cites a help-page extract, the sources (with a note that amounts on a page are examples, not prices), and, separately, the verified plan table for the feature, with its source and the date it was checked.

![An answer with citations and the verified plan table](docs/screenshots/04-answer.png)

**5. Client notes for a draft:** fictional meeting notes (the company and people are made up), pasted in before choosing **Create draft**.

![Fictional client notes ready for a draft](docs/screenshots/05-draft-notes.png)

**6. The draft:** the lowest plan that fits for each product, and a **Please check** list from the guardrails: matches made by the second reading, a number of locations added by code because the AI missed it, and help pages older than 30 days.

![Draft with suggested plans and guardrail warnings](docs/screenshots/06-draft.png)

**7. Every plan compared:** each need checked against each plan's verified facts by code. `!` means "fits, but check the number"; an unknown fact counts as "doesn't fit".

![Every plan compared against the needs](docs/screenshots/07-draft-compare.png)

**8. What the AI read from the notes:** each need with the quote it came from (checked by code to be really in the notes), whether it was said or inferred, and the Zoho feature it was matched to.

![Requirements read from the notes, with quotes](docs/screenshots/08-draft-read.png)

**9. Help articles and data versions:** supporting articles for each need ("they never decide the plan"), and the data versions, models and step timings behind the draft.

![Help articles and the data behind the draft](docs/screenshots/09-draft-sources.png)

**10. Stats (observability):** totals from the recorded runs: drafts, router stops, answered questions, failures, timings, and how often a need matched no feature or had no good evidence. No client notes, questions or requirement wording are stored.

![Stats summary](docs/screenshots/10-stats.png)

**11. How often each guardrail fired**, and which plans were suggested.

![Guardrail counts and recommendations](docs/screenshots/11-stats-guardrails.png)

**12. Recent runs:** time, result, counts and suggested plans for each run, with no notes stored.

![Recent runs](docs/screenshots/12-stats-runs.png)

**Video walkthrough (about 5 minutes):** [Google Drive](https://drive.google.com/drive/folders/1zA7UaIBgg1NYBGCzGhRk7aKFm7VKK9-8?usp=drive_link)

**More detail:** [docs/design_decisions.md](docs/design_decisions.md) has the full flows, measurements and production plan.

## Contents

- [a. Quick setup](#a-quick-setup)
- [b. Architecture overview](#b-architecture-overview)
- [c. Productionising and deploying on a hyper-scaler](#c-productionising-and-deploying-on-a-hyper-scaler)
- [d. RAG and LLM approach and decisions](#d-rag-and-llm-approach-and-decisions)
- [e. Key technical decisions](#e-key-technical-decisions)
- [f. Engineering standards](#f-engineering-standards)
- [g. How I used AI tools](#g-how-i-used-ai-tools)
- [h. What I would do differently with more time](#h-what-i-would-do-differently-with-more-time)

---

## a. Quick setup

Needs PostgreSQL 18 with pgvector, Python 3.12, Node 20 and [Ollama](https://ollama.com). The models run locally; no API key is needed.

```sh
ollama pull qwen3:4b && ollama pull nomic-embed-text
createdb zora_dev                                   # the first migration adds pgvector

cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                                # defaults work for a local Postgres
.venv/bin/alembic upgrade head

# Load the data (the database starts empty)
.venv/bin/python -m app.ingestion.plan_facts data/plan_facts/plan_facts.csv
.venv/bin/python -m app.ingestion.feature_descriptions
.venv/bin/python -m app.ingestion.documents data/sources/help_sources.csv   # 182 pages, about 9 minutes
.venv/bin/python -m app.ingestion.embed
.venv/bin/python -m app.auth.users add demo "Demo User"                     # asks for a password

cd ../frontend && npm ci && npm run build
cd ../backend && .venv/bin/uvicorn app.web.main:app --port 8000
```

Open http://127.0.0.1:8000/app/ and sign in. Try **Ask a question** with "How do coupons work in Zoho Billing?", or paste a fictional sample from `backend/data/samples/` and choose **Create draft**.

- **Docker:** `cp deploy.env.example .env` (set `POSTGRES_PASSWORD`), then `docker compose --profile ollama up -d --build`. Full steps, including AWS: [docs/deployment.md](docs/deployment.md). On a Mac, Docker cannot use the graphics chip, so running natively is much faster.
- **Tests:** `cd backend && .venv/bin/python -m pytest -q` (384 tests, fake models, no Ollama needed) and `cd frontend && npm test` (30 tests).

---

## b. Architecture overview

**The main rule: the AI reads and explains. Verified data and plain code decide.**

| Job | Done by | Never by |
|---|---|---|
| Understanding notes and questions, writing explanations | The AI model | |
| Supplying evidence from Zoho's help pages | Retrieval (RAG) | Deciding what a plan includes |
| Deciding whether a plan has a feature, or enough users | Code, over 149 verified plan facts | The AI model |

```mermaid
flowchart LR
    U[Browser<br/>React screen] -->|HTTPS| P[proxy<br/>Caddy]
    P --> A[app<br/>FastAPI + the built React files]
    A --> D[(db<br/>PostgreSQL + pgvector)]
    A --> O[ollama<br/>qwen3:4b + nomic-embed-text]
```

- **proxy** is the only part reachable from outside, and gets its HTTPS certificate by itself.
- **app** is one Python process (a modular monolith): the JSON API, the screen, and migrations on start.
- **db** holds everything: plan facts, chunks with vectors and a full-text index, users, and one record per run.
- **ollama** runs both models on the same machine, so client notes never leave it.

**Answering a question:** hybrid search → evidence check (too weak: "no clear answer", and the AI is not asked) → the AI writes up to 4 sentences, each citing an extract → code removes any sentence that is uncited, names a plan or price, or is not supported by its extract. A verified plan table is shown beside the answer.

**Drafting from notes:** input checks → router → **extract (AI)** → **second look (AI)** → guardrails → eligibility against the plan facts → evidence → report. The AI takes part only in the router and the two reading steps; everything after is plain code.

Full flows and the folder layout: [design details](docs/design_decisions.md#flows).

---

## c. Productionising and deploying on a hyper-scaler

ZORA already runs on **AWS EC2** with HTTPS, using the same Docker Compose file as local development: one `m7i-flex.large` (2 vCPU, 8 GB, **no GPU**), Caddy with Let's Encrypt, only ports 80 and 443 open, a tested backup and restore, and CI on every push.

On AWS there was no GPU, and I used a small hosting plan: the largest EC2 instance the free plan allows, with 2 CPU cores and 8 GB of memory. So every draft takes longer in general, and heavy notes ran for 22 minutes before failing. Until the app is scaled up, the screen should give a clear time limit instead of making the user wait. I also learned that I need to check each model's CPU, GPU and memory requirements before choosing a server, to get a reasonable response time.

**What production needs:**

| Area | On AWS |
|---|---|
| Model speed | A GPU instance; a hosted model only after a privacy decision |
| Long-running work | A job queue (SQS) and a worker; the screen shows progress |
| Database and backups | RDS for PostgreSQL (supports pgvector) with automatic backups |
| Scaling | The app is stateless, so several copies behind a load balancer (ECS Fargate + ALB); the model server scales separately |
| Secrets and deploys | Secrets Manager; CI pushes images to ECR and deploys to staging first |
| Monitoring | CloudWatch alarms, uptime checks, tracing of model calls |
| Access | Roles, a consultant approval step, an audit log |

First, model speed and long-running work: a GPU for the model, and a job queue so the browser does not wait for the whole draft. Consultants cannot wait 3 minutes for a draft.

Today's setup and every gap in detail: [production plan](docs/design_decisions.md#production-plan).

---

## d. RAG and LLM approach and decisions

| Layer | Considered | Chosen |
|---|---|---|
| LLM | A hosted API (the original design suggested OpenAI); `qwen3:8b` locally | `qwen3:4b` in Ollama, temperature 0, output forced into a JSON schema |
| Embeddings | Any model that runs locally | `nomic-embed-text` (768 dimensions) in Ollama |
| Vector database | pgvector "or another vector database" (original design) | PostgreSQL + pgvector, in the same database as everything else |
| Retrieval | Vector only, keyword only, hybrid; a cross-encoder re-ranker | Hybrid (vector + Postgres full-text, reciprocal rank fusion), no re-ranker |
| Orchestration | LangGraph (in the original design, "if needed") | None: fixed steps in plain Python |
| Evaluation | RAGAS (in the original design); custom test sets | Custom test sets per step, with saved history |

Privacy came first: client meeting notes must stay on our own machine. Later, I plan to use multiple agents and our internal policy to create the sales quotation once the meeting is done, after ZORA has found which products and plans suit the client.

- **Chunking:** approved Zoho India help pages only (pricing pages refused), split by the page's own headings, up to about 450 tokens with 60 tokens of overlap; each chunk keeps its heading path.
- **Retrieval:** 20 candidates each from meaning and keyword search, merged by reciprocal rank fusion (keywords at half weight), at most 2 chunks per page. If the best match is below 0.65 similarity, the AI is not asked to answer.
- **Prompt and context:** the model can only name features from the verified catalogue; every requirement must quote the notes, and code checks the quote; answers cite numbered extracts.
- **Guardrails** (plain code, each with its own warning code): personal-data warnings; removal of the model's own Zoho claims; unknown facts count as "no"; answer sentences removed if uncited, naming a plan or price, or not supported by their source (the **grounding** check).
- **Observability:** one record per run (step timings, models, data versions, warning codes, outcome); notes and questions are never stored or logged; `/api/stats` and `/api/health`.

**Retrieval scores** (main set, 32 questions): hybrid hit@1 **66%**, hit@5 **91%**, MRR **0.73**.

**Experiments** (each kept only if no evaluation got worse):

| Change | Result | Kept |
|---|---|---|
| Cross-encoder re-ranker (tested twice) | hit@1 66% → 62%, answers 15 → 13 of 15, 1–2 s slower | No |
| Product names removed from keyword search | Fixed one answer, caused a wrong one elsewhere | No |
| 5 extracts per product instead of 3, plus the best keyword-only match | Answers 12 → 15 of 15 | Yes |

What these experiments taught me: a wrong answer is worse than no answer.

**Quality** (real models, run before and after every change): answers **15/15**, drafts **12/12** (exact product and plan), router **20/21** with no client notes wrongly stopped. The test sets are small and mostly self-written.

Every choice and measurement in detail: [design details](docs/design_decisions.md).

---

## e. Key technical decisions

| # | Decision | Why | Trade-off accepted |
|---|---|---|---|
| 1 | **The AI never decides what a plan includes**; code checks verified plan facts | A false "this plan has it" is the most damaging mistake | 149 facts collected and kept current by hand |
| 2 | **Unknown means no**; availability has 8 states, not yes/no | A missing fact must never become a "yes" | More "confirm with Zoho" items |
| 3 | **Self-hosted models** | Client notes stay on our machine | A small model and slower answers |
| 4 | **"No clear answer" over a possibly wrong one** | A wrong answer with a real citation is worse than none | Some true sentences are removed |
| 5 | **Narrow scope first:** 3 products, India, no pricing | One complete, checked flow before breadth | No cost estimate yet |
| 6 | **Measure every change**; keep it only if nothing gets worse | A fix for one case often breaks another | Slower progress |
| 7 | **One PostgreSQL database** for facts, vectors and keywords | Fewer systems; hybrid search in plain SQL | Not built for very large vector sets |
| 8 | **Plain Python steps, no framework** | The flow is fixed and short; easy to test | Retries and tracing written by hand |

The decisions I believe in most are 1 and 4. While testing, I asked how to handle hotel bookings, and the answer looked correct and cited a real Zoho help page, but the method was made up. A consultant could easily have trusted it. That is why the AI never decides on its own, and why ZORA shows "no clear answer" rather than an answer its source does not support.

---

## f. Engineering standards

**Followed:**
- 384 backend and 30 frontend tests; automatic tests use fake models, so they are fast and repeatable; tests run on a real Postgres.
- Every guardrail is tested for what it must catch **and** what it must not flag.
- CI on every push: migrations and a schema check, all tests, frontend lint and build, Docker image build.
- Typed data (Pydantic, TypeScript, JSON schemas for model output); Alembic migrations; pinned dependencies; settings checked against `.env.example` by a test.
- Security: argon2 passwords, strict session cookies, sign-in lockout, a custom header on every POST, model text never rendered as HTML, a non-root container, closed ports, no secrets in git.

**Skipped (for now):**

| Skipped | Risk |
|---|---|
| Python linter and type checker (Ruff, mypy) | Type mistakes reach the tests instead of being caught earlier |
| End-to-end browser tests (Playwright) | A break between the screen and the API could pass CI |
| Coverage report, load tests, security scanning | Untested paths, behaviour under load and vulnerable packages are not visible |
| Pull requests and code review | No second pair of eyes (I am the only developer; CI is the gate) |

The standard that mattered most was the evaluations with the real model. They caught the re-ranker making answers worse, which unit tests with fake models could never show.

---

## g. How I used AI tools

### Tools and how I worked with them

I used Claude Code in VS Code. Claude Code wrote the code; I decided the scope and checked the results.

### Keeping the code the way I want it

I kept my rules in `CLAUDE.md`, a file Claude Code reads at the start of every session, and I checked each result myself.

### Making it repeatable and maintainable

Three things in the repository keep the work repeatable: `CLAUDE.md` (the rules and commands), the evaluations (they decide whether a change is better), and CI (it checks every push).

### Where the AI was wrong, and how it was caught

- **The hotel answer:** ZORA's model made up a hotel-booking method and cited a real Zoho help page. I caught it while checking answers by hand, and a grounding check was added that removes sentences their source does not support.
- **The re-ranker:** adding a re-ranker looked like an improvement, but the evaluations showed answers got worse (15 of 15 → 13 of 15), so it was not used.

### My do's and don'ts

- **Don't** trust facts that come from the AI; every Zoho fact must come from an official source.
- **Do** check every result myself.

---

## h. What I would do differently with more time

**Next steps, in order:**
1. A notes length limit per server with a clear message, and a larger context window (long notes failed after 22 minutes on AWS).
2. A background job queue with real progress, and a GPU server.
3. Test sets from real consultants' questions, then a synonym list for the search misses (for example, "optional extra" vs Zoho's "Addon").
4. Follow-up questions in a thread, with the previous answer as context.
5. The verified pricing calculator, and scheduled re-checks of help pages and plan facts.

I would collect real questions from consultants on day 1. Most of my test questions were written while building, so they may follow Zoho's own wording; real questions would have shown the true gaps earlier.

All known limits: [design details](docs/design_decisions.md#known-limits-and-next-steps).

---

## Design documents

- [Solution document](zoho_product_recommendation_agent_solution_document.md): what to build first, and in what order
- [Production design](zoho_product_recommendation_agent_production_sdd.md): the full production architecture
- [Original system design](zoho_product_recommendation_agent_system_design.md)
