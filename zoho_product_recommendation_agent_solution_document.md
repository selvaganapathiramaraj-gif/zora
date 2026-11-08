# Zoho Product Recommendation Agent
## Solution Document

**Status:** Draft for team review
**Date:** 2026-11-01
**Based on:**
- `zoho_product_recommendation_agent_system_design.md` (the Blueprint)
- `zoho_product_recommendation_agent_production_sdd.md` (the SDD)

This document turns the two designs into one buildable solution. It records what we will build first, how it fits together, where the two designs disagree or leave gaps, and what must be decided before work starts.

Where the designs conflict, the SDD wins because it is the later and more specific document. The exceptions are listed in section 4, each with its reason.

---

## Current first version (decided 2026-11-01)

This section overrides the rest of the document for the first version. The remaining sections describe the later path.

- **Agent:** one agent running fixed steps in code, using a self-hosted model.
- **Products:** Zoho Books, Zoho Procurement, and Zoho Billing.
- **Output:** recommended products and plans, with reasons, sources, unverified items, and open questions.
- **No cost calculation:** there is no pricing calculator, price records, or scored ranking.
- **Lowest suitable plan:** each product's plan order is stored, and the lowest plan that passes is suggested.
- **Eligibility:** a small code check confirms each mandatory feature against the plan-feature table. The agent never decides this from model knowledge.
- **Application:** FastAPI, one simple page, and PostgreSQL with pgvector, run natively on the development Mac.
- **Removed for now:** background worker, roles, approval workflow, audit logs, Docker, staging, and production setup.

The development Mac (Apple M2, 8 GB RAM) is suitable for this version only, not for the production host.

---

## 1. Solution summary

We will build an internal web application that helps 5–10 Zoho consultants turn client requirements into a recommended set of Zoho products and plans, with estimated cost, evidence, and stated assumptions. A reviewer approves each recommendation before it is treated as final.

One rule shapes the whole solution:

> The LLM understands and explains. RAG supplies evidence. Structured data and deterministic code decide eligibility and price.

The solution is delivered in two steps:

| Release | Purpose | Users |
|---|---|---|
| **Minimal release** | Prove the full flow on 3 verified products | Team members, anonymized scenarios only |
| **Production release** | Meet every gate in SDD §19 | 5–10 consultants, real client notes |

---

## 2. Solution at a glance

```mermaid
flowchart TD
    A[React app] --> B[FastAPI backend]
    B --> C[(PostgreSQL + pgvector)]
    B --> D[Job table]
    D --> E[Worker]
    E --> C
    E --> F[Local model runtime]

    G[Verified catalogue files] --> H[Ingestion]
    I[Approved Zoho documents] --> H
    H --> C
    H --> F
```

| Part | Decision |
|---|---|
| Frontend | React. All eligibility and price logic stays in the backend |
| Backend | Python, FastAPI, and Pydantic, as a modular monolith |
| Database | PostgreSQL with pgvector, with Alembic migrations |
| Background work | A worker reading a PostgreSQL job table. No separate queue service |
| LLM and embeddings | Self-hosted, behind configurable provider interfaces |
| Deployment | Docker Compose on a private host |
| Tests | Pytest, plus a labelled evaluation set |

**Why self-hosted models.** Client notes stay inside our network, which avoids the external-provider approval described in SDD §10.4. The cost is that speed and extraction quality depend on our hardware and chosen model, so both must be measured before we rely on them.

**Why a worker from the start.** Local inference may be slow, and SDD §8.2 calls for persistent job records on long tasks. Building this once avoids reworking the recommendation API later.

---

## 3. How a recommendation is produced

Knowledge ingestion and recommendation are separate workflows. Client requests never trigger re-indexing.

### Knowledge ingestion

1. An admin loads manually verified product, plan, feature, limit, and price records from version-controlled files.
2. Each record is validated against the schema and must have a source and verification date.
3. Approved documents are split by heading using ordinary code. No model is needed for this step.
4. Each chunk is tagged with product, plan, region, document type, and source URL.
5. The local embedding model embeds each chunk, and the embedding model name is stored with it.

### Recommendation

1. **Input:** the consultant enters requirements or pastes notes. The original text is preserved.
2. **Extract:** the LLM returns JSON validated by Pydantic. Each item is marked explicit, inferred, assumption, or unknown.
3. **Clarify:** the system asks only questions that could change product, plan, licensing, or price.
4. **Map:** confirmed requirements are mapped to catalogue capabilities.
5. **Check rules:** every candidate plan is checked and marked Pass, Conditional, or Fail.
6. **Retrieve:** evidence is fetched for surviving candidates only, using metadata filters.
7. **Price:** the calculator uses verified records and keeps its inputs and the records used.
8. **Rank:** surviving candidates are ranked, and mandatory coverage remains a hard constraint.
9. **Explain:** the LLM writes the explanation using only the validated results and retrieved evidence.
10. **Guard:** the system checks citations, price records, and source freshness, then flags anything unresolved.
11. **Review:** a reviewer approves or rejects. The result, its evidence, and the data versions are saved atomically.

### Eligibility outcomes

SDD §6.6 is simplified pseudocode, so this table defines the behaviour we will implement for **mandatory** requirements.

| Stored availability | Outcome | Note |
|---|---|---|
| `included` | Pass | |
| `limited` | Pass or Conditional | Pass only when the client's need is known and within the stored limit |
| `available_as_addon` | Conditional | The add-on must be verified and priced |
| `requires_integration` | Conditional | Shown as a dependency |
| `requires_custom_development` | Conditional | Shown as a risk |
| `not_included` | Fail | |
| `not_applicable` | Fail | The plan cannot meet the requirement |
| `unknown`, or no record | Fail | Reported as "unverified" and sent to an admin to verify |

Treating `unknown` as a failure is deliberate. Falsely claiming that a plan supports a feature is the most serious error this system can make, so it must fail closed.

---

## 4. Conflicts and gaps resolved

Going through both designs turned up these issues. Each has a decision so that implementation does not stall on it.

| # | Issue | Decision |
|---|---|---|
| 1 | **Ranking before pricing.** SDD §9 ranks and then prices, but SDD §6.8 and Blueprint §10 price first, and total cost is a ranking criterion. | Price, then rank. |
| 2 | **Retrieval before rules.** SDD §5 and §9 retrieve evidence first, yet the rules engine reads structured data and does not need RAG. Ranking does use evidence confidence. | Run rules, then retrieve for survivors, then price and rank. This also bounds retrieval work. |
| 3 | **Build order.** SDD §18 places the rules engine and pricing at phases 7–8, while SDD §20 says to start from a deterministic workflow. | Build catalogue, rules, and pricing before the LLM work (section 6). This is a deliberate exception to SDD §18. |
| 4 | **Requirement mapping is missing.** The SDD pseudocode matches a requirement name directly to a feature, but client wording rarely equals catalogue wording. The SDD table list omits the Blueprint's requirement mapping entity. | Add `requirement_mappings`. The consultant confirms the mapped capability before rules run. |
| 5 | **Licensing tables are missing.** The Blueprint has license rules and integrations; the SDD table list omits both. | Add `license_rules` and `integrations`. Pricing and rules both need them. |
| 6 | **Bundles are not modelled.** Both designs compare bundles, but neither defines how. | Exclude bundles from the minimal release. Add them with explicit eligibility rules later. |
| 7 | **Reviews are not linked.** The SDD ER diagram links reviews to users only. | Add a foreign key from `reviews` to `recommendations`. |
| 8 | **One status list covers three things.** SDD §12.2 mixes assessment progress, job state, and review decision. | Keep separate status fields for assessment, job, and review. A failed rerun must not erase an approval record. |
| 9 | **Input scope.** The Blueprint includes document upload; the SDD uses manual entry and pasted notes. | Follow the SDD. No uploads in the first production release. |
| 10 | **Tenancy.** The Blueprint isolates by organization; the SDD uses one organization context. | Follow the SDD. Permissions are still enforced per record. |

---

## 5. Scope

| Capability | Minimal | Production | Later |
|---|---|---|---|
| Assessments, pasted notes, manual entry | Yes | Yes | |
| Extraction, clarification, requirement correction | Yes | Yes | |
| Rules, pricing, ranking, cited explanation | Yes | Yes | |
| Report and reviewer approval | Yes | Yes | |
| Individual login and role checks | Yes | Yes | |
| Catalogue size | 3 products | 3–5 products | More after reliable evaluation |
| Admin screens for catalogue and pricing | No, files only | Yes | |
| HTTPS proxy, backups, restore test | No | Yes | |
| Staging environment, monitoring, audit review | No | Yes | |
| Bundle comparison | No | Decide after minimal release | |
| Live meetings, automated source monitoring, multi-tenancy | No | No | Yes |

Login stays in the minimal release because retrofitting per-record permissions is costly. The minimal release must not hold real client notes, since its data protection is incomplete.

If fewer than two candidates are feasible, the report says so and does not fill the gap with a weaker option.

---

## 6. Delivery plan

| Step | Deliverable | Done when |
|---|---|---|
| 1. Foundation | Repository, Docker Compose, FastAPI, React shell, database, Alembic | The stack starts from one command and health checks pass |
| 2. Schema and access | ER design, tables, login, roles, assessments | Permission tests pass, including access to another user's record |
| 3. Catalogue | Verified records for 3 products | A user can view plans, features, prices, and their sources |
| 4. Rules and pricing | Eligibility and calculator modules | Tests pass with exact expected results, including every row in section 3 |
| 5. Extraction | Model selection, extraction, clarification, correction | Results on the evaluation set are reviewed and accepted by the team |
| 6. Recommendation job | Worker, ranking, and atomic save | Duplicate submission is prevented and an interrupted job can be safely retried |
| 7. RAG | Ingestion, retrieval, and citations | Retrieval metrics are recorded, and a missing-evidence case is flagged correctly |
| 8. Report and review | Comparison, report, and approval | One consultant completes the full flow on an anonymized scenario |
| 9. Production hardening | Remaining SDD §19 gates | Every critical gate passes |

Steps 1–8 complete the minimal release. Step 9 completes the production release.

Compared with SDD §18, catalogue, rules, and pricing move ahead of the LLM work. If extraction proves weak, the tested core still stands, and an incorrect price or eligibility result is the costlier failure.

---

## 7. Evaluation

Create about 10 anonymized scenarios with the consultants before step 5. Each one records the expected requirements, unknowns, eligible plans, and exact price.

| Area | Measure |
|---|---|
| Extraction | Precision and recall on mandatory requirements; correct handling of unknowns |
| Rules | False-positive rate on unsupported features, which must be zero on the evaluation set |
| Pricing | Exact match with expected results |
| Retrieval | Recall@K, and correct product, plan, and region filtering |
| Explanation | Every claim is supported by cited evidence or validated data |
| Usefulness | Consultant corrections, approval rate, and time saved against a measured baseline |

Other numeric targets will be set after baseline measurement. The response times in SDD §16 are proposals, and they need to be retested on the chosen hardware because local inference may not meet them.

---

## 8. Risks

| Risk | Response |
|---|---|
| Local model extracts poorly | Choose the model using the evaluation set. The provider interface allows a change, subject to approval for any external service |
| Hardware is too slow | Measure early in step 5, limit concurrent AI jobs, and use the worker so requests do not time out |
| Catalogue goes stale | Every record has a verification date. Stale prices are marked unverified. An owner must be named |
| Changing embedding model | Requires re-embedding all documents. `VECTOR_DIMENSION` is fixed by the model, so pick it before bulk ingestion |
| Consultants over-trust the output | Show evidence and uncertainty, and require reviewer approval |
| Scope grows before the core works | Keep to section 5 until the minimal release passes |

---

## 9. Decisions needed before starting

| Decision | Needed from | Needed by | Why it matters |
|---|---|---|---|
| Production host machine, including RAM and GPU | Project owner | Before production | Determines which models are practical at production scale |
| Regions and currencies to support | Consulting lead | Step 3 | Pricing records are region-specific |
| Who verifies and owns catalogue data | Consulting lead | Step 3 | Accuracy depends on a named owner |
| Maximum age before a price is stale | Consulting lead | Step 4 | Needed by the freshness checks |
| Who acts as reviewer | Consulting lead | Step 8 | Required for the approval flow |

No real Zoho facts appear in this document. All product, plan, feature, and price data must come from official sources and be verified before use.
