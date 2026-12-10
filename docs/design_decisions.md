# ZORA: design details

The detail behind the [README](../README.md): how each part works, the measurements, and the full production plan.

- [Flows](#flows)
- [Documents and chunking](#documents-and-chunking)
- [Embedding model and vector database](#embedding-model-and-vector-database)
- [Retrieval](#retrieval)
- [LLM and orchestration](#llm-and-orchestration)
- [Prompt and context management](#prompt-and-context-management)
- [Guardrails](#guardrails)
- [Quality](#quality)
- [Observability](#observability)
- [Production plan](#production-plan)
- [Engineering standards in detail](#engineering-standards-in-detail)
- [Known limits and next steps](#known-limits-and-next-steps)

---

## Flows

### Loading the documents (run by hand)

```
help_sources.csv ──► fetch page ──► clean ──► split by headings ──► embed ──► PostgreSQL
(approved list)      (robots.txt,   (main article   (up to about       (nomic-      (vector +
                      3 s apart)     only)           450 tokens)        embed-text)  full-text index)

plan_facts.csv ──► validate ──► PostgreSQL   (each fact has a source address and a verified date)
```

### Answering a question

```
Question
  │
  ├─► AI picks up to 3 catalogue features ─► code keeps only features named in the question
  │                                          ─► verified plan table for those features
  │
  ├─► hybrid search (meaning + keywords) ─► evidence check: is the best match similar enough?
  │                                          └─ if not: "no clear answer", and the AI is not asked
  │
  ├─► AI writes up to 4 sentences, each citing an extract [n]
  │
  └─► code checks every sentence and removes it if it:
        cites nothing · names a plan, price or trial · claims Zoho lacks something
        · is not supported by the extract it cites
```

### Drafting a recommendation from client notes

```
Client notes
  1. Input checks (code)  personal data warning; instruction-like text warning
  2. Router (AI + code)   client notes, a Zoho question, or off-topic?
  3. Extract (AI)         requirements, each with a quote that code checks is really in the notes;
                          feature names limited to the verified catalogue
  4. Second look (AI)     needs left without a feature are asked again, one at a time
  5. Guardrails (code)    remove loose matches; keep stated numbers of users and locations
  6. Eligibility (code)   check every plan against the verified facts; unknown counts as "no"
  7. Evidence (search)    help-page extracts for each requirement
  8. Report (code)        the lowest plan that passes, with sources, warnings and questions
```

### Folders

```
backend/app/
  agent/        the steps above (router, extract, guardrails, eligibility, evidence, report, answer)
  retrieval/    hybrid search and embeddings
  ingestion/    loading plan facts and help pages, chunking
  evaluation/   scoring search, drafts, answers and the router
  web/          the JSON API
  auth/         sign-in
backend/data/   plan facts, the approved page list, evaluation cases, fictional sample notes
backend/tests/  384 tests
frontend/       the React screen (30 tests)
deploy/         proxy settings, backup and restore scripts
docs/           this file, the deployment guide, adding a product
```

---

## Documents and chunking

- **Source:** official Zoho **India** help pages only. A page is fetched only if it is on an approved list (`backend/data/sources/help_sources.csv`, 182 pages). Pricing pages are refused, because prices must come from verified data, not from search. Pages removed from the list are retired from search.
- **Fetching:** obeys robots.txt and waits 3 seconds between pages. Raw pages are kept locally and never committed.
- **Cleaning:** only the main article area is kept; menus, scripts, images and buttons are removed.
- **Chunking:** split **by the page's own headings** (h1–h4), up to about **450 tokens** with **60 tokens of overlap**. Each chunk keeps its heading path (for example, "Custom Approval > Create a Custom Approval"), so a small chunk still says what it is about. Result: 1,577 chunks.
- **Why headings:** Zoho help pages are already organised as one task per heading. Splitting there keeps each step list together, where fixed-size splitting would cut it in half.
- **Lesson:** Zoho's page markup broke the cleaning rules once, so real chunks are checked after any chunking change, not only the tests.
- **Known weakness:** chunk sizes vary a lot. One "Record Payments Received" chunk is only 132 characters (a heading and one sentence), which hurts its search ranking.

---

## Embedding model and vector database

- `nomic-embed-text` (768 dimensions), run in Ollama. It is small and fast, runs on an 8 GB laptop, and keeps the data on the machine.
- It needs task prefixes: `search_document:` for chunks and `search_query:` for questions. The code always adds them.
- The model name is stored with every vector, and search only uses vectors from the configured model. Changing the model means re-embedding everything.
- **PostgreSQL with pgvector** (HNSW index), plus Postgres full-text search (GIN index) on the same table:
  - one database for verified plan facts, chunks, users and run records
  - filters in plain SQL (product, region, current version, approved source)
  - hybrid search without a second system

---

## Retrieval

- **Hybrid search:** 20 candidates from meaning search and 20 from keyword search, merged by reciprocal rank fusion (k = 60), with the keyword list at **half weight**. At most **2 chunks per page**, so one long page cannot fill all the results.
- **Evidence gate:** search always returns something, so code checks that the best meaning similarity is at least **0.65**. Below that, the AI is not asked to answer, and the screen says there is no clear answer.
- **For answers:** up to 5 extracts per product, and the best keyword-only match (if it ranks 3rd or better) takes the last slot.

Scores (hit@1 = the right page is first; hit@5 = it is in the top 5; MRR = how high it ranks on average):

| Question set | Mode | hit@1 | hit@5 | MRR |
|---|---|---|---|---|
| Main (32 questions) | **Hybrid (used)** | **66%** | **91%** | **0.73** |
| | Vector only | 62% | 94% | 0.75 |
| | Keyword only | 41% | 72% | 0.53 |
| Coverage (15 questions, pages added later) | **Hybrid (used)** | **60%** | **67%** | **0.62** |
| | Vector only | 53% | 60% | 0.56 |
| | Keyword only | 33% | 67% | 0.46 |

Vector-only scores slightly higher on the main set, but hybrid was kept because keyword search finds exact Zoho terms that meaning search misses. For "How do I record a payment received from a customer in Zoho Books?", the Payments Received page is keyword rank 1 but not in the top 20 by meaning.

### Experiments

Each change was tested on its own and kept only if no evaluation got worse:

| Change | Result | Kept |
|---|---|---|
| Cross-encoder re-ranker (fastembed) | Fixed 1 of 45 questions; about 1.6 s slower per search | No |
| Re-ranker again (`ms-marco-MiniLM-L-6-v2`, 20 candidates) | hit@1 66% → 62%; answers 15 → 13 of 15; 1.1–2.4 s slower | No |
| Product names removed from keyword search | Fixed one answer, but caused a wrong, off-topic answer elsewhere | No |
| 5 extracts per product instead of 3 | Answers 12 → 14 of 15 | Yes |
| Best keyword-only match takes the last slot | Answers 14 → 15 of 15 | Yes |

### Remaining misses

Every right page is loaded; the rank shown is where the right page lands with hybrid search.

| Question | Right page | Rank | Cause |
|---|---|---|---|
| A manager must check sales documents before they go to the customer | Books: Transaction Approval | 8 (vector alone: 2) | No keyword match pulls it down |
| Sell an optional extra on top of the main subscription | Billing: Addons | not in top 40 | Different words ("optional extra" vs "Addon") |
| How do I record a payment received from a customer in Zoho Books? | Books: Payments Received | 21 (keyword alone: 1) | The product name pulls it towards other pages |
| Let customers manage their own subscription online | Billing: Customer Portal | 17 | A close neighbour (Subscriptions) wins |
| Send goods to a customer before raising an invoice | Books: Delivery Challan | not in top 40 | Different words ("send goods" vs "Delivery Challan") |
| Invoice a client in US dollars while our accounts stay in rupees | Books: Currencies | 11 | The Books Customer Portal page ranks high for many questions |
| Each department should only see its own purchase requests | Procurement: Departments / Roles | 11 | Just outside the top 5 |
| Send each request to the requester's reporting manager for approval | Procurement: Hierarchical Approval | 17 | A close neighbour (Simple Approval) wins |

---

## LLM and orchestration

- `qwen3:4b` in Ollama, temperature 0, thinking turned off, and the output **forced into a JSON schema**.
- **Why local:** client meeting notes are commercially sensitive. With a local model they never leave the machine, so no outside-provider approval is needed.
- **Why 4B:** the development Mac has 8 GB of memory shared with the graphics chip. An 8B model only just fits, and anything bigger does not. Changing the model is one setting (`LLM_MODEL`).
- **Consequence:** a small model makes mistakes, so quality comes from code checks around the model, not from trusting it.
- **Lesson:** with this model, changing a prompt tends to move errors around rather than remove them, so prompt changes are judged with the evaluations, not with one example.
- **No orchestration framework.** The steps are plain Python functions called in a fixed order in `backend/app/agent/pipeline.py`. The flow has no loops or branching beyond the router, so a graph framework would add dependencies and hidden behaviour without solving a real problem. Plain functions are also easy to test with a fake model.

---

## Prompt and context management

- **Closed vocabulary:** the JSON schema lists only features from the verified catalogue, so the model cannot invent a feature name.
- **Quotes are checked:** each requirement must carry a quote from the notes. Code checks that the quote really is in the notes and drops the requirement if not.
- **Feature meanings:** `feature_descriptions.csv` tells the model what each feature means (for example, one warehouse is not "Warehouse management"). It never says which plans include a feature.
- **Second look:** needs left without a feature are asked again one at a time, limited to the products already chosen, so one loose match cannot add a new product.
- **Answers:** the model sees numbered extracts and writes at most 4 sentences, each citing `[n]`.
- **A removed field:** the model was first asked to say whether the extracts answer the question. The small model often said "no" when they did, so the field was removed and the code checks decide.
- **Context limit:** Ollama's context window is 4,096 tokens. Very long notes exceed it, so a notes length limit per server is on the to-do list.

---

## Guardrails

All guardrails are plain code (no AI), and each has its own warning code, shown in the draft and counted in the run records:

| Where | Guardrail |
|---|---|
| Input | Warns about personal data (emails, Indian phone numbers, GSTIN, PAN), naming the kind, never the value; warns about instruction-like text |
| Draft | Removes the model's own claims about Zoho products or prices; keeps the number of users and locations stated in the notes and checks plans against them; removes matches to catch-all features (such as Custom modules) unless asked; keeps e-Invoicing only when the notes mention e-invoice, IRN or IRP |
| Eligibility | A missing, unknown or needs-review fact counts as **not supported** (fail closed). A stated number of users is a hard limit: a 5-user plan cannot serve 8 users |
| Answers | Removes any sentence that cites nothing, names a plan, price or trial, says Zoho lacks something, or is **not supported by the extract it cites** |
| Data | Flags help-page amounts as examples, not prices; flags plan facts older than 90 days and help pages older than 30 days |

**Grounding**, the most important answer check: each sentence's topic words must appear in the extract it cites, and at least 60% of its content words too. It was added on 14 November, after the model answered a hotel-booking question with a made-up method and a real citation. It is strict and can remove a true sentence worded differently from the page, but "no clear answer" is a safer mistake than a wrong answer.

**Known gap:** a sentence can be supported by its extract and still not answer the question (a payment-link sentence for a question about automatic reminders).

Every guardrail has tests for what it must catch **and** for ordinary text it must not flag.

---

## Quality

Each step has its own evaluation, run against the real models before and after every change to prompts, search or checks. Each saves its history, so a run is compared question by question with the last one.

| Evaluation | What passes | Result |
|---|---|---|
| Retrieval (32 + 15 questions) | The right help page ranks first or in the top 5 | See [Retrieval](#retrieval) |
| Answers (15 questions) | The right features in the plan table, the right pages cited, no answer when there is no evidence | 15 / 15 |
| Drafts (12 fictional notes) | Exactly the expected product and plan (an extra or missing product is a fail) | 12 / 12 |
| Router (21 cases) | Notes vs question vs off-topic; stopping real client notes is the serious mistake | 20 / 21, none wrongly stopped |

Expected plans come from the verified plan facts, never from model knowledge. The test sets are small, and most questions were written during development, so they may follow Zoho's own wording.

---

## Observability

- One `agent_runs` row and one log line per answer or draft: the time for each step, the models and data versions, counts, warning codes, the outcome and the user.
- **The notes and questions are never stored or logged**, nor are error messages (they can quote the notes); only the error type and the step. A test checks this.
- `/api/stats` shows recent runs, failures, timings and the most common warnings. `/api/health` checks the database, Ollama and both models.
- Not yet: tracing of each model call, and alerts.

---

## Production plan

### Where it runs today

| Part | Today |
|---|---|
| Server | One EC2 `m7i-flex.large` (2 vCPU, 8 GB memory, 4 GB swap, **no GPU**), Ubuntu 24.04 |
| Address | Elastic IP (fixed), a free DuckDNS name, Let's Encrypt certificate renewed by Caddy |
| Network | Security group: only ports 80 and 443 open to everyone; SSH only from listed IP addresses; database, app and model ports closed |
| Packaging | One Docker image (two stages, runs as a non-root user, migrations on start) |
| Data | Restored from a database dump; `deploy/backup.sh` keeps 14 dumps and can copy each to S3; a backup → data loss → restore round trip was tested |
| CI | GitHub Actions on every push: backend tests on a real Postgres, migration check, frontend lint, test and build, Docker image build |
| Deploying a new version | By hand: `git pull`, then `docker compose up -d --build` |

Speed: a draft takes about 15 seconds on the development Mac (Apple M2 graphics chip) and about 3 minutes on this server. Notes of about 7,450 characters failed: the model wrote about 1–2 tokens per second and hit the 10-minute time limit twice (about 22 minutes in all), and the notes nearly filled the 4,096-token context window.

### What production needs

| Area | Gap today | What to use on AWS |
|---|---|---|
| **Model speed** | CPU only; long notes time out | A GPU instance (for example, the g-series) for Ollama or vLLM; or a managed model service, but only after a privacy decision, because client notes would leave our servers |
| **Long-running work** | Drafts run inside the web request; one at a time; the browser waits | A job queue (SQS, or a queue table in Postgres) and a separate worker; the screen polls for progress |
| **Database** | Postgres in a container on the same server | RDS for PostgreSQL (supports pgvector) with automatic backups and point-in-time restore |
| **Backups** | The script exists, but the daily schedule and the S3 copy are not switched on | Until RDS: a daily cron job, an S3 bucket, and an IAM role (no keys stored on the server) |
| **Scaling** | One server | The app keeps no state in memory (sessions are in the database), so several app copies can run behind a load balancer (ECS Fargate + ALB). The model server is the real limit and scales separately |
| **Secrets** | A `.env` file on the server | AWS Secrets Manager or SSM Parameter Store |
| **Deployments** | `git pull` and rebuild by hand | CI builds the image, pushes it to ECR, and deploys to a staging environment first, then production |
| **Monitoring** | Logs, `/api/stats` and `/api/health` | CloudWatch metrics and alarms, uptime checks, error alerts, tracing (OpenTelemetry; Langfuse or Phoenix for the model calls) |
| **Access and records** | Sign-in only; every user can do everything | Roles, a consultant approval step before a draft becomes a proposal, an audit log, and data kept separate per organisation |
| **Data freshness** | Plan facts and help pages are reloaded by hand; stale data is flagged in every draft | A scheduled job that re-fetches help pages and reports changed pages, so plan facts citing them are re-checked |

The same design maps to other clouds: Cloud Run with Cloud SQL on GCP, Container Apps with Azure Database for PostgreSQL on Azure. Steps for today's setup: [deployment.md](deployment.md).

---

## Engineering standards in detail

**Testing**
- 384 backend tests (pytest) and 30 frontend tests (Vitest).
- Automatic tests never call a real model; they use fakes, so they are fast and give the same result every time. Tests that need the real models are marked `live` and run only on demand.
- Tests run against a real PostgreSQL database (migrated from scratch), not a mock.
- Every guardrail has two kinds of tests: what it must catch, and ordinary text it must not flag.

**Continuous integration** (GitHub Actions, on every push)
- Backend: migrations applied to an empty database, a check that the database models match the migrations, then all tests. The model address points at a closed port, so a test that reached for a real model would fail.
- Frontend: lint, tests, build.
- Docker: the Compose file is validated and the image is built.

**Code and data**
- A modular monolith: each step is its own module with one job.
- Typed data at the edges: Pydantic in Python, TypeScript on the screen, JSON schemas for model output. The screen's types mirror the API's, and both are changed together.
- Database changes only through Alembic migrations (6 so far).
- Dependencies pinned to exact versions, with separate files for running and for testing.
- Every setting is listed in `.env.example` with its default, and a test fails if the two drift apart.
- Data files are validated before loading (for example, plan facts must cite an official Zoho address and a verified date).

**Security**
- Passwords stored as argon2 hashes; accounts created only by an administrator.
- Session cookie: HttpOnly, SameSite=Strict, Secure on HTTPS, 12 hours; only a hash of the token is stored.
- Sign-in lockout after 5 failures, for 15 minutes.
- Every POST must carry a custom header, and the app allows no cross-site requests, so other websites cannot send requests as a signed-in user.
- Model and note text is shown only as plain text, never as HTML; only `http(s)` links are made clickable; notes are never saved in the browser. Tests check all three.
- The container runs as a non-root user; only the proxy's ports are open.
- Secrets, raw Zoho pages and database backups are kept out of git and out of the image.

---

## Known limits and next steps

| Limit | Effect |
|---|---|
| Single-turn questions | No follow-up questions in a thread; each question stands alone |
| Fixed document collection | Users cannot upload their own documents; pages come from an approved list |
| Slow without a GPU | A draft takes about 3 minutes on the current server; notes of about 7,450 characters timed out |
| 4,096-token context window | Very long notes do not fit together with the model's answer |
| Small model | Extraction mistakes happen; code checks and the consultant review are there to catch them |
| Small, self-written test sets | Scores may be higher than with real consultants' wording |
| Some search misses | Different words for the same thing; one page that ranks high for unrelated questions |
| No pricing | Plans are checked for features and limits, not cost |
| Manual data updates | Plan facts and help pages are reloaded by hand; stale data is only flagged |

| Next step | Fixes | Comes from |
|---|---|---|
| A notes length limit per server, with a clear message straight away, and a larger context window | Long notes failing after 22 minutes | The 27 November timeout on AWS |
| A background job queue with real progress on the screen | The browser waiting; one draft at a time | The same timeout; progress is only estimated today |
| A GPU server (or a privacy-approved hosted model) | Speed | 15 s on the Mac vs 3 min on AWS |
| Questions and notes from real consultants as the test sets | Overfitting to self-written wording | Every search experiment so far |
| A synonym list built from those real questions; a fix for the page that ranks high for everything | The 8 search misses | The 9 December miss analysis |
| A check that an answer covers the question's key words, not only that it matches its source | A grounded but off-topic answer | The payment-reminder answer during the 14 November experiments |
| Follow-up questions in a thread, with the previous answer as context | Single-turn only | The assignment's "conversational" goal |
| The verified pricing calculator from the design documents | No cost in drafts | Planned for after the first version |
| Scheduled re-checks of help pages and plan facts | Stale data | The 90- and 30-day stale warnings |
