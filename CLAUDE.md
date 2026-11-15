# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Ingestion (plan facts and help pages), embeddings, search, the agent (drafts and "Ask about Zoho" answers), the JSON API in `backend/`, and the React app in `frontend/` exist. The repository is pushed to the user's personal GitHub only. 149 plan facts (38 features) were loaded on 2026-11-07 from `data/plan_facts/plan_facts.csv`; 140 matched the comparison pages exactly when cross-checked, and 9 where the page shows text ("Custom", "Basic", "2-way matching") were judged by the user. It holds three design documents:

- [zoho_product_recommendation_agent_solution_document.md](zoho_product_recommendation_agent_solution_document.md): what to build first, the delivery order, and the decisions that resolve conflicts between the other two. Check this first; it takes precedence.
- [zoho_product_recommendation_agent_production_sdd.md](zoho_product_recommendation_agent_production_sdd.md): the production architecture, including roles, schema, API, security, and deployment.
- [zoho_product_recommendation_agent_system_design.md](zoho_product_recommendation_agent_system_design.md): the original blueprint, cited below as "the spec" with section numbers.

The stack is Python, FastAPI, Pydantic, PostgreSQL with pgvector, Alembic, Pytest, React, and Docker Compose, with self-hosted LLM and embedding models behind configurable interfaces.

## Commands

Run from `backend/`. The first version runs natively (no Docker) against local PostgreSQL 18 with pgvector, using Python 3.12 in `.venv`. Databases: `zora_dev` and `zora_test`. Settings come from `backend/.env`; `.env.example` lists every setting in `app/config.py` with its default, and `tests/test_config.py` fails if the two drift apart.

Dependencies are pinned to exact versions: `requirements.txt` holds what the app needs to run, and `requirements-dev.txt` adds the test tools (pytest). Install with `.venv/bin/pip install -r requirements-dev.txt`. When upgrading a package, change its pin, run the tests, and commit both together. `fastembed` (used only for the re-ranker experiments) is in neither file.

```sh
.venv/bin/python -m pytest -q                                   # all tests (live tests skipped)
ZORA_LIVE_TESTS=1 .venv/bin/python -m pytest -q -m live         # smoke tests against the real Ollama models
.venv/bin/python -m pytest tests/test_schema.py::test_name -q   # single test
.venv/bin/alembic upgrade head                                  # apply migrations to zora_dev
.venv/bin/alembic revision --autogenerate -m "message"          # new migration
.venv/bin/alembic check                                         # models match migrations
.venv/bin/python -m app.ingestion.plan_facts PATH --dry-run     # validate a plan-facts CSV
.venv/bin/python -m app.ingestion.plan_facts PATH               # load it into zora_dev
```

```sh
.venv/bin/python -m app.ingestion.documents data/sources/help_sources.csv          # fetch, clean, chunk help pages
.venv/bin/python -m app.ingestion.documents data/sources/help_sources.csv --force  # rebuild chunks after a chunking change
```

`data/sources/help_sources.csv` is the approved page list. It accepts only `/in/` Zoho URLs and refuses pricing pages, and pages removed from it are retired from search. The run takes about 3 seconds per page and obeys robots.txt. Raw pages are saved in `data/raw/`, which is gitignored.

```sh
.venv/bin/python -m app.ingestion.embed                                   # embed new or changed chunks (run after documents)
.venv/bin/python -m app.retrieval.search "question" --product "Zoho Books"  # try a search
.venv/bin/python -m app.evaluation.retrieval                              # score search on data/evaluation/retrieval_questions.csv
.venv/bin/python -m app.evaluation.retrieval data/evaluation/coverage_questions.csv --note "what changed"  # score and save to history
```

Each eval run is compared with the last saved run for the same question file, question by question. `--note` saves it to `data/evaluation/history.csv` (totals) and `question_history.csv` (each question's rank), with page and chunk counts, search settings, and a fingerprint of the question file. A changed fingerprint means answer lists were edited, so the scores are not directly comparable. Save a run before and after every change to chunking, embedding, or search.

Embedding and search need Ollama running with `nomic-embed-text`. That model needs `search_document: ` and `search_query: ` prefixes, which `app/retrieval/embeddings.py` adds; never embed without them. Search is hybrid (vectors plus Postgres full-text search, merged by reciprocal rank fusion, keyword list at half weight), allows at most 2 chunks per page, and only searches current, approved, India chunks embedded by the configured model. Search always returns results, so callers must check `has_good_evidence()`, which compares the best meaning similarity with `MIN_SIMILARITY` for the embedding model (0.65 for `nomic-embed-text`, with a small margin). Recalibrate it after changing pages or the model. Re-ranking with small cross-encoders was tested (fastembed, 2026-11-07): it gained 1 of 45 questions at about 1.6 s per search, so it was not adopted. Re-tested on 2026-11-14 with `Xenova/ms-marco-MiniLM-L-6-v2` over 20 candidates: retrieval hit@1 66% → 62% (MRR 0.73 → 0.76, one new miss), coverage hit@5 67% → 73%, answers 15/15 → 13/15 (it ranked the customer portal above Payments Received, and vendor-portal preferences above vendor invoices), at about 1.1–2.4 s per search. Not adopted again; the experiment ran through a scratch wrapper, not product code.

Run the retrieval evaluation before and after any change to chunking or search, and compare all three modes. There are two question files: `retrieval_questions.csv` (30, of which 4 are the user's own) and `coverage_questions.csv` (15, for pages added later). Claude wrote the rest from the page list, so they may favour Zoho's own wording. Questions from consultants are the real test, and tuning to this small set risks overfitting.

When changing `chunking.py`, inspect real chunks, not just tests: Zoho's page markup (`.resource-content-wrap`, `.zfc-help-additional-data`, `.header-label-badge`) has already broken assumptions once. A change to cleaned text counts as a page change and flags any plan facts citing that page.

```sh
.venv/bin/python -m app.agent.run data/samples/sample_notes_1.txt --out report.md   # run the agent on notes (needs Ollama with qwen3:4b)
```

```sh
.venv/bin/python -m app.evaluation.drafts                          # whole drafts on data/evaluation/draft_cases.csv (about 3 minutes)
.venv/bin/python -m app.evaluation.drafts --only "Test 7"          # one case
.venv/bin/python -m app.evaluation.drafts --note "what changed"    # save to draft_history.csv
```

The draft evaluation runs the real pipeline (router included) on fictional notes and passes a case only when the draft suggests exactly the expected product and plan: an extra product, a missing one or a different plan is a miss. Cases can also require notice codes, forbid feature matches, allow a fair alternative (`may_also_plans`) and accept the router stopping notes with no finance need (`accepted_routes`). Expected plans come from the plan facts, never from model knowledge. Drafts made here are not saved to `agent_runs`. Run it before and after any change to prompts, guardrails, plan facts or the model; the model varies, so one changed case is a reason to look, not proof.

```sh
.venv/bin/uvicorn app.web.main:app --host 127.0.0.1 --port 8000   # the app, at http://127.0.0.1:8000/app/
sh scripts/share.sh                                                # share from this Mac via a Cloudflare quick tunnel (prints a https://…trycloudflare.com address)
.venv/bin/python -m app.auth.users add USERNAME "Display Name"     # create a sign-in account (asks for the password)
.venv/bin/python -m app.auth.users list | password USERNAME | disable USERNAME | enable USERNAME
```

Every draft (web or command line) goes through `app/agent/observe.run_and_record`, which saves one `agent_runs` row (migration 0003) and one `zora.agent` log line: timings, models, data versions, counts, notice codes and plan outcomes. It must never store the notes, requirement wording, quotes, questions, or exception messages (only the exception class and failed step); `tests/test_observe.py` checks this. Recording failures are logged and never break a draft. Warnings are `Notice(code, message)`; only codes are recorded, so give every new guardrail its own code and a label in `app/web/stats.py`. `/api/stats` summarises recent runs; `/api/health` returns 503 unless the database, Ollama and both models are available.

Guardrails (`app/agent/guardrails.py`, plain code, no model calls) each emit their own notice code: `possible_personal_data` (emails, Indian phone numbers, GSTIN, PAN; names the kind, never the value), `instruction_like_text`, `model_product_claim` (removes questions and unknowns in which the model states a Zoho product or price fact, and flags such requirement wording), `count_added` (when the notes state exactly one number of users, or of locations, and no requirement carries it, code adds it as a must-have requirement; two different numbers are left to the consultant), `unused_count` (a count of users or locations in the notes that no requirement linked to a feature carries; the report adds a caution under the recommendation), `count_only_product_removed` (a link to a product's Users or Locations is removed when nothing else in the notes needs that product), `count_attached` (code links a stated count of users or locations to each draft product's Users or Locations limit), `catch_all_feature_removed` (a match to a feature that can be stretched to fit anything, such as Custom modules, is removed unless the requirement asks for something custom), `specific_feature_removed` (e-Invoicing is kept only when the requirement says e-invoice, IRN or IRP; "GST invoices" are ordinary invoices), `evidence_example_amounts` (help-page amounts are examples, not Zoho prices), and `stale_plan_facts` and `stale_help_pages` (limits in settings: 90 and 30 days). Each has tests for what it must catch and for ordinary notes it must not flag; add both kinds when changing a pattern.

The React front end is in `frontend/` (Vite, React 19, TypeScript, Tailwind 4, Vitest). Run from `frontend/`:

```sh
npm run dev      # http://127.0.0.1:5173/app/, forwarding /api to the FastAPI server on port 8000
npm test         # Vitest
npm run lint
npm run build    # writes frontend/dist, which FastAPI serves at http://127.0.0.1:8000/app/ (restart uvicorn after building)
```

It calls `/api/drafts` (POST notes, returns the assessment, an answer (`AnswerView.tsx`) or a routed result as JSON from `app/agent/serialize.py`), `/api/stats` and `/api/health`. `src/types.ts` mirrors `serialize.py`; change both together. It must render model and note text only as React text (no `dangerouslySetInnerHTML`), link only `http(s)` URLs via `safeUrl`, and keep notes in component state only (never browser storage); `Report.test.tsx`, `AnswerView.test.tsx` and `DraftPage.test.tsx` check these. The progress steps are estimated from elapsed time, because the server does not report progress yet (that needs the background-job worker from the minimal release).

`app/web/main.py` is now JSON only; `/` redirects to `/app/` (the old server-rendered page was removed on 2026-11-08 and is in git history). Sign-in (`app/auth/`, migration 0004): accounts are created only with `app.auth.users`; passwords are argon2 hashes; the session cookie (`zora_session`, HttpOnly, SameSite=Strict, 12 hours, `COOKIE_SECURE=true` once on HTTPS) holds a random token whose SHA-256 hash is the only thing stored. Every POST must send `X-ZORA-Request: 1` (the app grants no CORS, so other sites cannot add it); repeated failed sign-ins lock the username and the client address for 15 minutes. `/api/drafts`, `/api/stats` and `/api/me` need sign-in; `/api/health` does not and returns booleans only. Each `agent_runs` row records the user who ran it. One draft runs at a time (the model needs most of the 8 GB). Tests inject a fake assessment through `create_app(assess)` and sign in a test user; `tests/test_auth.py` covers the sign-in rules.

Hosting for now is this Mac plus a Cloudflare quick tunnel (no cloud account or card available, 2026-11-08). `scripts/share.sh` runs uvicorn with `COOKIE_SECURE=true` and `TRUST_CLOUDFLARE_HEADER=true` (the lockout then uses `CF-Connecting-IP`, trusted only for requests from this machine), keeps the Mac awake with `caffeinate`, and starts `cloudflared`. The address changes every run, and the app is only up while the Mac is on. Anonymised notes only: production gates (backups, monitoring, staging) are not in place.

Docker packaging (2026-11-15, for moving to AWS; steps in `docs/deployment.md`): the root `Dockerfile` builds one image (React built in a Node stage, then Python 3.12-slim with `requirements.txt`, running as a non-root user; migrations run on every start). `docker-compose.yml` runs `db` (`pgvector/pgvector:pg18`, volume `db-data`), `app`, `proxy` (Caddy, the only published ports; `SITE_ADDRESS=:80` for plain HTTP, a domain for automatic HTTPS) and, with `--profile ollama`, `ollama` (pinned to `ollama/ollama:0.34.4`, the Mac's version that the evaluations used; change it on purpose and re-run the live tests and evaluations). On the Mac, Docker runs in Colima (`colima start --cpu 4 --memory 3 --disk 40`) and uses the Mac's own Ollama through `host.docker.internal`, because Docker on macOS cannot use the GPU. Compose settings live in the root `.env` (from `deploy.env.example`; never committed), separate from `backend/.env`. Uvicorn trusts `X-Forwarded-For` from any address (`--forwarded-allow-ips '*'`), which is safe only because the app port is not published: never publish port 8000 in compose. `deploy/backup.sh` writes `backups/zora-*.dump` (keeps 14) and, when `BACKUP_S3_BUCKET` is set in the root `.env` or the environment, copies it to `s3://BUCKET/zora/` with the AWS CLI (fails loudly, keeping the local copy, if the CLI is missing). This Mac has an AWS CLI with credentials configured, so never test the S3 path with a made-up bucket name; use a stand-in `aws` command and `deploy/restore.sh` replaces the data from a dump, including one made from `zora_dev` with `pg_dump --format=custom --no-owner`. `backups/` and `*.dump` are gitignored: dumps hold users and password hashes. A new database is empty until data is restored or ingested. `.dockerignore` keeps `backend/data/raw`, tests, evaluation data and `.env` files out of the image. CI also validates the compose file and builds the image. The AWS target is an ARM `m7g.xlarge` on Ubuntu with a DuckDNS name and an Elastic IP; its steps are in `docs/deployment.md`. A backup → data loss → restore round trip was tested on 2026-11-15.

The theme colours are tokens in `frontend/src/index.css` (`--color-zoho-*`), inspired by the Zoho logo colours as approximations. Use the colours only: never Zoho's logo, and keep the "Not an official Zoho product" note.

A router (`app/agent/router.py`) runs before the agent. The model answers three yes/no questions (describes a client, asks about Zoho, finance related), code also looks for client words ("client", "they", "staff", ...), and `decide()` picks `client_notes`, `zoho_question` or `off_topic`. Anything that describes a client with a finance need or a question stays client notes; a failed or invalid answer counts as client notes (`router_unavailable`). A `zoho_question` is answered (see "Ask about Zoho" below). `off_topic` returns `pipeline.Routed` (no draft, recorded as `agent_runs.status = 'routed'`, migration 0005), and the screen shows fixed wording with a "Treat as client notes anyway" button (`as_notes`, notice `sent_as_notes`). Score the router with `.venv/bin/python -m app.evaluation.router` on `data/evaluation/router_questions.csv`; wrongly stopped client notes are the serious mistake (20/21 right and 0 stopped on 2026-11-11).

### Ask about Zoho

A question about Zoho Books, Billing or Procurement gets an answer instead of a draft (`app/agent/answer.py`, run by `pipeline.ask`, recorded as `agent_runs.status = 'answered'`, migration 0006). It arrives from the router (`zoho_question`) or from the "Ask a question" button, which sends `as_question`, skips the router and adds notice `sent_as_question`. Questions containing client words ("their own bills") are routed to a draft; the button covers that. The question is never stored or logged; only counts and notice codes are. Try one with `.venv/bin/python -m app.agent.run QUESTION.txt --as-question`.

The same rule as drafts applies: the model writes, code checks and decides.

1. **Plan table (code).** The model picks at most 3 catalogue features (schema-limited to the catalogue). Code keeps a feature only when a word of its name is in the question (`mentions_feature`, which ignores product names, so "Billing" does not match "Metered billing"), then shows every plan's verified fact for it, with source and date (`plan_facts`). Facts older than the limit add `stale_plan_facts`.
2. **Search (`find_sources`).** Hybrid search runs on the full question, filtered to the products it names, taking `MAX_SOURCES` (5) per product, best meaning similarity first. Then the best keyword match ranked `KEYWORD_SLOT_RANK` (3) or better that is not already chosen takes the last slot; it never counts towards the similarity gate. Below `has_good_evidence`, the model is not asked to answer at all. See "Answer retrieval measurements" below for why.
3. **Explanation (model).** The model writes up to 4 sentences from the numbered extracts, each citing extract numbers (`explain`). The schema has no "answered" flag: asked first, the small model said no even when the extracts answered the question.
4. **Sentence checks (code, `check_sentences`).** Every sentence goes through these before it reaches the screen. Each removal has its own notice code:

| Check | Removes | Notice |
|---|---|---|
| Says Zoho lacks something, or that the extracts do not cover it (`claims_absence`) | "Books has no hotel booking feature" | `answer_absence_removed` |
| No valid citation | A sentence without `[n]`, or citing an extract that does not exist | `answer_uncited_removed` |
| Names a plan (`names_a_plan`), an amount, or a trial offer | "Premium includes…", "₹1,499", "free 14-day trial" | `answer_plan_or_price_removed` |
| **Not supported by the extract it cites** (`grounding`) | A made-up answer with a real citation attached | `answer_ungrounded_removed` |

`grounding` compares words, not meaning. Each topic word (a word of 4 or more letters shared by the question and the sentence) must appear in the cited extracts, and at least `MIN_GROUNDED_SHARE` (60%) of the sentence's own content words must appear there. It ignores common words and product names, and matches word forms ("bills" and "bill", "uploading" and "upload"). It was added on 2026-11-14, after the model cited "How Zoho Books Works" for "create an expense entry with the hotel room as the category". On 15 real questions it removed the hotel, website, bank-statement, payment-recording and payment-reminder answers (none was supported by its extract) and kept coupons, proration, budgets, dunning, approvals, the vendor portal, recurring invoices and vendor bill upload. Being strict, it can remove a true sentence worded unlike the page; "no clear answer" is the safer mistake. When changing a check, add tests for what it must remove and for ordinary sentences it must keep (`tests/test_answer.py`), and re-run real questions, because the small model's wording varies.

The screen (`AnswerView.tsx`) shows the AI sentences under "AI summary, check the sources", only the extracts actually cited, a verified plan table per feature, removal notices under "Please check", and a "These are client notes: create a draft" button. Some questions go unanswered because their help pages are not in `help_sources.csv` (bank statement import, payment reminders); the fix is adding pages, not loosening the checks.

Score answers with `.venv/bin/python -m app.evaluation.answers` (add `--only NAME`, or `--note "what changed"` to save to `answer_history.csv`) on `data/evaluation/answer_questions.csv`: each case lists the features the plan table must and must not show, help-page address parts an answer must cite, whether an answer should appear at all (`should_answer`), and notice codes. It also counts the sentences each check removed. It runs the real model with the router skipped, takes about 3–4 minutes, and does not write to `agent_runs`. Save a run before and after any change to search, `find_sources`, the answer prompt or the sentence checks, together with both retrieval files.

#### Answer retrieval measurements (2026-11-14)

Two answer misses had opposite causes. **A**, the budget question: `accountant/budgets.html` was meaning rank 1 (0.83) but had no keyword rank, because product-name words flood the OR keyword query, so it fused to rank 5 and `find_sources` (k=3 then) cut it. **B**, recording a customer payment: the payments-received pages were keyword rank 1–2 but outside the 20 vector candidates. The question's "Zoho Books" pulls it towards pages that repeat the product name (vendor portal 0.844, customer portal 0.829, getting started 0.823; the 20th candidate 0.783), while 7 of the 8 payments-received chunks never say "Zoho Books" (0.60–0.75). Without the name in the question they score 0.71–0.78 (about +0.09), and 4 enter the top 8. The page's "Record Payments Received" chunk is also a 132-character stub (a heading and "you might come across the following cases"); chunks on that page run from 132 to 1,748 characters (Books average 705). Both questions were added to `retrieval_questions.csv` (now 32).

Each change was tested on its own, with all three evals saved. A change was kept only if no eval got worse:

| Change | Retrieval (hybrid hit@1 / hit@5) | Coverage (hit@1 / hit@5) | Answers | Kept |
|---|---|---|---|---|
| Baseline | 66% / 91% | 60% / 67% | 12/15 (Budgets, Payment recording, Metered billing miss) | |
| (1) product names dropped from the keyword query only | 66% / 91% (budgets 5 → 4; keyword hit@1 41% → 44%) | unchanged | 12/15: Metered billing fixed (its page now found), but Payment reminders showed an off-topic answer about payment links, where no answer is right | No: it swaps a safe miss for a wrong answer shown |
| (2) `find_sources` takes 5 per product (was 3) | unchanged | unchanged | 14/15: Budgets, Metered billing and Payment reminders right (about 1 minute slower per full run) | Yes |
| (3) with (2), a top-3 keyword-only hit takes the last extract slot | unchanged | unchanged | **15/15**: Payment recording now cites the Payments Received overview (keyword rank 1) | Yes |
| (4) cross-encoder re-ranking (see the search paragraph above) | 62% / 91% | 67% / 73% | 13/15 | No |

The reminder answer under (1) shows a gap in `grounding`: a sentence can be supported by its extract yet not answer the question ("include a payment link" for automatic reminders), because the check tests the sentence's words, not whether the question's key words are answered. Fix that before trying (1) again. The `answer_questions.csv` note for Payment recording ("a known miss until fixed") is now out of date.

The agent (`app/agent/`) runs fixed steps: `extract` (LLM reads notes into requirements, constrained to a JSON schema whose feature names come only from loaded plan facts; code checks quotes against the notes and drops unknown features), `eligibility` (code only, per the solution document's outcome table; unknown, missing or `needs_review` facts fail closed), `evidence` (search plus `has_good_evidence`), and `report` (plain code, always a draft for consultant review). After `extract`, a `second_look` asks the model again, one need at a time, to match needs left without a feature (notice `second_look_match`); it may only pick features of products the first reading already chose, so one loose match cannot bring a new product into the draft. A stated number is never asked for again, and a plan whose limit is unpublished or not a number is shown as "confirm with Zoho" or "only partly included", not as a question for the client. The report shows a "Choose one" note when two products cover exactly the same needs. `pipeline.py` wires them together. Notes are not stored or logged; only a fingerprint is kept. Until plan facts are loaded, every requirement is reported as not checked. `data/samples/` holds fictional notes only.

```sh
.venv/bin/python -m app.ingestion.feature_descriptions --dry-run   # check data/plan_facts/feature_descriptions.csv
.venv/bin/python -m app.ingestion.feature_descriptions             # load it (after plan facts)
```

`feature_descriptions.csv` explains what each catalogue feature means, so the model maps notes to the right feature (for example, one warehouse is not "Warehouse management"). Descriptions never say which plans include a feature. Its `source` column marks `pricing_page`, `help_page`, or `drafted` (written by Claude; needs review). `unit_synonyms.csv` lets "2 offices" be checked against a "locations" limit. A quantity is kept only if its number is in the requirement's checked quote, and any stated quantity is treated as a hard limit even if the model marked it optional (a 5-user plan cannot serve 8 users). With `qwen3:4b`, prompt changes shift extraction errors around rather than removing them, so judge prompt changes with an extraction evaluation, not one sample.

The CSV format is in `data/plan_facts/plan_facts.template.csv`. Always load the complete file: facts absent from it are flagged `needs_review`. A flag clears only when the fact is reloaded with a newer `verified_at`.

Tests migrate `zora_test` from scratch and downgrade it afterwards, so never point `TEST_DATABASE_URL` at a database with data in it.

Automatic tests never call a real model: they use fakes (`FakeLLM`, `FlatEmbedder`, `httpx.MockTransport`). A test that needs the real Ollama models must be marked `live` (`pytestmark = pytest.mark.live`, see `tests/test_live.py`); the conftest hook skips live tests unless `ZORA_LIVE_TESTS=1`, and always when `CI` is set. Run the live tests after changing `LLM_MODEL`, `EMBEDDING_MODEL` or Ollama. The model evaluations (`app.evaluation.*`) need the real models and data, so they run on the Mac, never in CI.

GitHub Actions (`.github/workflows/ci.yml`) runs on every push. The **backend** job uses a `pgvector/pgvector:pg18` Postgres service, installs `requirements-dev.txt` on Python 3.12, runs `alembic upgrade head` and `alembic check` on `zora_test`, then `pytest -q` with `OLLAMA_URL` pointed at a closed port and `DATABASE_URL` at a database that does not exist, so a test that reached for a real model or the dev database would fail. The **frontend** job runs `npm ci`, `npm run lint`, `npm test` and `npm run build` on Node 20. Keep CI green: check the run after pushing (`gh run list`, `gh run watch`).

## Current first version

Build the "Current first version" section of the solution document: one agent with fixed steps, covering Zoho Books, Zoho Procurement, and Zoho Billing, with no cost calculation. It overrides pricing, ranking, worker, role, and Docker guidance elsewhere until that version is complete. A code check against the plan-feature table is still required.

## What is being built

A decision-support tool for Zoho partner consultants. It turns client meeting notes into structured requirements, then recommends Zoho products and subscription plans with estimated costs, evidence, and caveats. A consultant reviews every recommendation; the system does not replace them.

## Core architecture rule

**The LLM understands and explains. RAG supplies evidence. Structured data and deterministic code decide.**

| Concern | Handled by | Never by |
|---|---|---|
| Parsing client language, writing explanations | LLM | |
| Supporting documentation, feature purpose | RAG | Enforcing constraints |
| Plan eligibility, feature availability, limits | Rules engine over PostgreSQL | LLM or RAG |
| License quantities, prices, totals | Deterministic pricing calculator | LLM |

## Recommendation pipeline

One orchestrated workflow, built as a modular monolith with extraction, retrieval, rules, pricing, and recommendation in separate Python modules (spec §5, §14, §22):

1. **Extract** notes into validated Pydantic schemas, keeping explicit requirements, inferences, assumptions, and unknowns distinct. "Maintains stock" does not imply multi-warehouse or batch tracking.
2. **Validate and clarify.** Ask only questions that can change product selection, plan eligibility, licensing, or price.
3. **Apply rules** to each candidate, producing Pass, Conditional, or Fail.
4. **Retrieve** evidence for surviving candidates with metadata filtering by product, plan, region, and document type.
5. **Price** the surviving candidates from verified records.
6. **Rank** the feasible candidates. Output a minimum viable, a recommended, and an alternative solution, with trade-offs explained in words rather than as a bare score.
7. **Report** with sources, assumptions, and limitations, then wait for reviewer approval.

## Invariants

These are the spec's release gates and the rules most easily broken in implementation:

- Mandatory requirements are a hard constraint, never a weighted score. A failed candidate must not rank as suitable, however cheap it is.
- `unknown` feature availability must never be treated as supported. Availability has eight states, not a boolean: `included`, `limited`, `available_as_addon`, `not_included`, `requires_integration`, `requires_custom_development`, `unknown`, `not_applicable`.
- A false positive (claiming a plan supports a feature it does not) is the most serious failure mode, so evaluate it explicitly.
- Every displayed price needs a region, currency, billing period, pricing unit, and source, and stale or missing prices must be flagged.
- Do not assume per-user pricing; licensing is product-specific. Do not mix monthly and annual prices, assume annual is cheaper, or invent discounts.
- Every product, plan, and pricing claim carries a source URL and verification date. Each recommendation records the data version it used.
- Consultant approval is required before output is treated as a final proposal.

## Data rules

- All product names, plans, features, and prices in the spec are illustrative placeholders. Never seed them as real Zoho facts, and do not state Zoho facts from model knowledge.
- Official Zoho sources are the authority for product, plan, feature, and pricing claims (priority order in spec §18). Keep internal partner knowledge clearly separated from official facts. Third-party blogs must not override official evidence.
- Client notes are commercially sensitive: isolate them by assessment and organization, and avoid logging transcript content.

## Scope discipline

- Build the single end-to-end flow in spec §23 first, using 3–5 manually verified products.
- Live meeting transcription is the last phase (spec §16). Do not start with it.
- Do not add LangGraph, multiple agents, microservices, or event systems unless they solve a demonstrated problem.
- Test pricing with deterministic expected results, and evaluate extraction, retrieval, plan validation, and pricing independently (spec §17).
