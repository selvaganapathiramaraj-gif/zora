# Zoho Product Recommendation Agent
## System Design and Implementation Blueprint

**Document purpose:** A practical system-design specification for building an AI-assisted solution that helps Zoho partners recommend suitable Zoho products, subscription plans, features, and estimated costs during client consultations.

**Document status:** Initial solution blueprint  
**Audience:** Zoho consultants, product implementation teams, AI engineers, and developers  
**Recommended MVP:** Manual requirements entry or post-meeting notes, starting with 3–5 frequently recommended Zoho products

---

## 1. Executive Summary

Zoho partners help clients select software products and subscription plans based on their business processes and requirements. Zoho offers many products, editions, subscription models, feature limits, add-ons, and regional pricing variations. This makes it difficult for consultants to consistently identify the most suitable combination—especially when clients explain their needs through business models and workflows rather than technical feature names.

The proposed solution is a **Zoho Product Recommendation Agent**.

The system will:

1. Understand a client's business model and requirements.
2. Convert natural-language descriptions into structured business and functional requirements.
3. Identify missing information and ask clarifying questions.
4. Retrieve relevant product documentation and plan information.
5. Validate feature availability and plan eligibility using deterministic rules.
6. Compare feasible product and subscription combinations.
7. Calculate estimated costs using verified regional pricing and licensing rules.
8. Generate an explainable recommendation with alternatives, limitations, sources, and questions for consultant review.

### Core design principle

Use the LLM to understand and explain. Use RAG to retrieve supporting evidence. Use structured data and deterministic rules to validate eligibility and calculate prices.

The LLM must not invent feature availability, subscription limits, or prices.

---

## 2. Problem Statement

### Current business challenge

Zoho partners advise clients on which Zoho applications and subscription plans are suitable for their businesses.

The challenge is not simply knowing what products exist. Consultants must understand:

- The client's business model and industry.
- The client's current and future business processes.
- Which Zoho products can support those processes.
- Which subscription editions contain the required features.
- Which licensing model applies.
- Whether integrations, add-ons, or custom development are needed.
- Whether a bundle or a combination of individual products is more suitable.
- The total estimated cost for the required number of users and billing period.

Zoho's product catalogue and subscription structures can make this difficult to evaluate manually during client discussions.

### Example

A product distributor may say:

> We sell products to retailers. We need to track leads, manage our sales team, maintain stock, create invoices, and see monthly sales reports.

This description does not directly identify the right Zoho products or subscription editions. The consultant must translate the business requirements into application capabilities, verify plan restrictions, and calculate the appropriate cost.

### Desired outcome

The system should act as a consultant's decision-support assistant—not as an unquestionable replacement for the consultant.

It should produce a recommendation that is:

- Relevant to the client's actual business processes.
- Verified against current product and subscription information.
- Transparent about assumptions and limitations.
- Cost-aware.
- Explainable and traceable to sources.
- Reviewed by a human before being shared as a final quotation.

---

## 3. Goals and Non-Goals

### Goals

- Reduce the time spent researching Zoho products and subscription plans.
- Improve consistency in product and plan recommendations.
- Identify missing requirements before a proposal is prepared.
- Avoid recommending plans that do not support mandatory features.
- Compare individual applications with suitable bundles.
- Calculate estimated subscription costs accurately from verified data.
- Explain why a product or plan is recommended.
- Maintain a record of the sources and data versions used.

### Non-goals for the first version

- Fully autonomous sales or commercial negotiation.
- Automatically purchasing or activating subscriptions.
- Guaranteeing that every client requirement can be met without custom development.
- Replacing a Zoho implementation consultant.
- Supporting every Zoho product from day one.
- Producing a legally binding quotation without commercial review.
- Making recommendations based only on an LLM's pretrained knowledge.

---

## 4. Users and Main Workflow

### Primary user

A Zoho partner consultant who meets clients, discovers their requirements, and prepares solution recommendations.

### Proposed workflow

1. Consultant creates a client assessment.
2. Consultant enters meeting notes or client requirements.
3. The LLM extracts business context and functional requirements.
4. The system identifies ambiguity and missing information.
5. Consultant answers clarification questions or updates the requirements.
6. The system retrieves relevant product and plan information.
7. The rules engine validates feature availability and constraints.
8. The recommendation engine compares feasible solutions.
9. The pricing calculator estimates subscription costs.
10. The dashboard displays recommendations and supporting evidence.
11. Consultant reviews, edits, and approves the recommendation.
12. The system exports a proposal or assessment report.

---

## 5. High-Level Architecture

```mermaid
flowchart TD
    A[Consultant Dashboard] --> B[FastAPI Backend]
    B --> C[Requirement Extraction - LLM]
    C --> D[Structured Requirements]
    D --> E[Requirement Validation]
    E -->|Missing details| F[Clarification Questions]
    F --> A
    E -->|Ready| G[Recommendation Orchestrator]

    G --> H[RAG Retrieval]
    G --> I[Product and Plan Database]
    H --> J[Evidence and Product Context]
    I --> K[Feature and Plan Rules Engine]
    J --> K

    K --> L[Feasible Product and Plan Options]
    L --> M[Recommendation and Ranking]
    M --> N[Pricing Calculator]
    N --> O[Recommendation Report]
    O --> P[Human Consultant Review]
    P --> A

    Q[Official Zoho Sources and Verified Partner Data] --> R[Data Ingestion and Validation]
    R --> I
    R --> S[Document Processing and Embeddings]
    S --> H
```

### Main architectural components

| Component | Responsibility |
|---|---|
| Consultant dashboard | Capture requirements and present recommendations |
| FastAPI backend | Expose APIs and coordinate application services |
| LLM requirement extractor | Convert client language into structured requirements |
| Requirement validator | Identify missing, ambiguous, or conflicting details |
| RAG service | Retrieve supporting product documentation |
| Product database | Store products, plans, features, limits, and pricing |
| Rules engine | Check hard constraints and plan eligibility |
| Recommendation engine | Compare and rank feasible solutions |
| Pricing calculator | Calculate estimated recurring and one-time costs |
| Human review | Approve or correct the recommendation |
| Data ingestion pipeline | Keep product and pricing knowledge current |

---

## 6. Input and Requirement Extraction

### Initial input methods

The MVP should support:

1. Manual requirement entry in a dashboard.
2. Pasting meeting notes.
3. Uploading a transcript or requirements document.

Live meeting transcription should be a later phase. It introduces additional concerns such as microphone permissions, transcription quality, latency, consent, and real-time user experience.

### Information to extract

The LLM should extract structured information such as:

- Business name or anonymized client identifier.
- Industry and business model.
- Products or services sold.
- Business locations and countries.
- Number of employees.
- Number of users by role.
- Existing software and systems.
- Current business processes.
- Required workflows.
- Mandatory features.
- Optional features.
- Reporting requirements.
- Integration requirements.
- Automation requirements.
- Data migration needs.
- Budget.
- Preferred billing frequency.
- Expected business growth.
- Constraints and assumptions.

### Example structured output

```json
{
  "business_context": {
    "industry": "Product distribution",
    "business_model": "B2B distribution to retailers",
    "locations": ["India"]
  },
  "users": {
    "total_employees": 15,
    "sales_users": 5,
    "finance_users": 2,
    "other_users": 8
  },
  "requirements": [
    {
      "name": "Lead management",
      "category": "sales",
      "priority": "mandatory"
    },
    {
      "name": "Inventory management",
      "category": "inventory",
      "priority": "mandatory"
    },
    {
      "name": "Invoice creation",
      "category": "finance",
      "priority": "mandatory"
    },
    {
      "name": "Monthly sales reporting",
      "category": "analytics",
      "priority": "mandatory"
    }
  ],
  "commercial_constraints": {
    "budget_monthly": 15000,
    "currency": "INR",
    "billing_preference": "annual"
  },
  "unknowns": [
    "Number of inventory warehouses",
    "Need for batch or serial number tracking",
    "Existing accounting software"
  ]
}
```

This is an illustrative schema, not a final production contract. Use validated Pydantic models in the backend.

### Important extraction rule

The LLM must distinguish between:

- Explicit client requirements.
- Inferred requirements.
- Assumptions.
- Unknown information.

For example, if a client says they maintain stock, the system should not automatically assume they need multi-warehouse management or batch tracking.

---

## 7. Requirement Validation and Clarification

Before recommending products, validate whether the information is sufficient.

### Example clarification questions

For an inventory requirement:

- How many warehouses do you operate?
- Do you need batch or serial number tracking?
- Do you need barcode scanning?
- Do you manage purchase orders and vendor bills?
- Do you need stock transfers between locations?

For sales:

- Do you need only lead tracking, or a complete sales pipeline?
- Do salespeople need territory-based access?
- Do you need approval workflows?
- Do you need automation based on deal stages?

For finance:

- Do you need accounting or only invoice generation?
- Do you manage multiple GST registrations?
- Do you need recurring invoices?
- Do you need integration with an existing accounting system?

### Validation output

The validation service should return:

- Requirements that are sufficiently clear.
- Requirements needing clarification.
- Conflicting requirements.
- Assumptions made by the system.
- Whether recommendation can proceed.
- Questions ordered by importance.

Do not ask every possible question. Ask the questions that can materially change product selection, plan eligibility, licensing, or price.

---

## 8. Product Knowledge Architecture

A reliable product knowledge system should combine structured data with document retrieval.

### A. Structured database — source of truth

Use PostgreSQL for information that must be queried, filtered, compared, and calculated.

Suggested entities:

| Entity | Important fields |
|---|---|
| Product | ID, name, description, category, official URL |
| Plan | ID, product ID, plan name, billing model |
| Feature | ID, name, description, category |
| Plan feature | Plan ID, feature ID, availability, limits |
| License rule | Plan ID, license type, minimum or maximum users |
| Pricing | Plan ID, region, currency, amount, billing period |
| Add-on | Name, applicable product, pricing unit, conditions |
| Integration | Source product, target product, integration type |
| Source record | URL, source type, verified date, version |
| Requirement mapping | Requirement category, relevant capabilities |

### Example relational model

```mermaid
erDiagram
    PRODUCT ||--o{ PLAN : offers
    PLAN ||--o{ PLAN_FEATURE : includes
    FEATURE ||--o{ PLAN_FEATURE : appears_in
    PLAN ||--o{ PRICING : has
    PLAN ||--o{ LICENSE_RULE : defines
    PRODUCT ||--o{ ADDON : supports
    PRODUCT ||--o{ SOURCE_RECORD : documented_by
```

### Example plan-feature record

```json
{
  "product": "Example Product",
  "plan": "Example Professional Plan",
  "feature": "Advanced Workflow Automation",
  "availability": "included",
  "limit": null,
  "region": "IN",
  "source_url": "https://official-source.example",
  "verified_at": "2026-10-31"
}
```

The example values are placeholders. Never insert them as real Zoho product facts.

### Feature availability should support more than yes/no

Recommended availability states:

- `included`
- `limited`
- `available_as_addon`
- `not_included`
- `requires_integration`
- `requires_custom_development`
- `unknown`
- `not_applicable`

A feature may be included with a usage limit, require an add-on, or depend on another product. The data model must represent these differences.

### B. Document knowledge base — supporting evidence

Use RAG for documents such as:

- Official product documentation.
- Edition comparison pages.
- Feature guides.
- Product limitations.
- API and integration documentation.
- Official pricing pages.
- Verified internal implementation notes.
- Approved partner playbooks.

The document pipeline should:

1. Retrieve or upload an approved source.
2. Store source URL, title, region, product, and retrieval date.
3. Extract text.
4. Clean and normalize content.
5. Chunk documents with useful metadata.
6. Generate embeddings.
7. Store embeddings in a vector database.
8. Preserve links from each chunk to its original source.
9. Reprocess documents when the source changes.

### RAG metadata

Useful metadata includes:

- Product.
- Plan or edition.
- Feature category.
- Region.
- Document type.
- Effective date, if known.
- Retrieved date.
- Source URL.
- Document version.

Use metadata filtering to reduce irrelevant retrieval. For example, an India-specific pricing question should not retrieve a price intended for another country.

### Why both database and RAG?

| Question | Preferred method |
|---|---|
| Is a feature included in a particular plan? | Structured database, with source evidence |
| What is the feature's purpose? | RAG |
| What is the current price in India? | Verified pricing records |
| What are the documented limitations? | RAG plus structured constraints |
| How many licenses are required? | Deterministic licensing logic |
| Why is a product suitable? | LLM explanation grounded in retrieved evidence and validated results |

---

## 9. Rules Engine

The rules engine is one of the most important components.

RAG can retrieve documentation, but it should not be responsible for enforcing business constraints. The rules engine should validate whether a proposed product and plan combination actually satisfies the client's mandatory requirements.

### Example rules

- Every mandatory requirement must map to a supported capability.
- A plan must include the required feature or have a verified compatible add-on.
- User limits must not be exceeded.
- The licensing model must be compatible with the client's user structure.
- Region-specific restrictions must be checked.
- Required integrations must be available or explicitly flagged.
- Unknown feature availability must not be treated as supported.
- Pricing must have a valid source and verification date.

### Example rule result

```json
{
  "candidate_plan": "Example Plan",
  "status": "rejected",
  "checks": [
    {
      "requirement": "Lead management",
      "status": "passed"
    },
    {
      "requirement": "Advanced approval workflow",
      "status": "failed",
      "reason": "Required feature not verified for this plan"
    },
    {
      "requirement": "Monthly reporting",
      "status": "passed"
    }
  ]
}
```

### Three possible validation outcomes

- **Pass:** All mandatory requirements are verified.
- **Conditional:** Some requirements depend on an add-on, integration, configuration, or clarification.
- **Fail:** At least one mandatory requirement is not supported.

Do not rank a failed candidate as a fully suitable recommendation.

---

## 10. Recommendation Engine

The recommendation engine should compare possible solutions, not merely return the first matching product.

### Recommendation strategy

1. Convert client requirements into capability requirements.
2. Identify relevant Zoho products.
3. Generate candidate plans.
4. Apply hard constraints.
5. Reject candidates that fail mandatory requirements.
6. Identify conditional candidates and their dependencies.
7. Calculate cost for feasible candidates.
8. Rank candidates using transparent criteria.
9. Generate a human-readable explanation.

### Possible ranking criteria

| Criterion | Meaning |
|---|---|
| Mandatory requirement coverage | Does the solution meet all essential needs? |
| Optional requirement coverage | How many useful optional needs are supported? |
| Total cost | What is the estimated cost over the chosen period? |
| Implementation complexity | How much setup, integration, or customization is needed? |
| Scalability | Can the solution support expected growth? |
| Operational fit | Does it match the client's actual workflows? |
| Evidence confidence | Are product and plan facts supported by current sources? |

Mandatory requirement coverage should be a hard constraint, not merely a weighted score. A low-cost solution that fails an essential requirement should not win simply because its total score is high.

### Three recommendation types

**1. Minimum viable solution**

The lowest-cost verified solution that meets all mandatory requirements.

**2. Recommended solution**

The best overall fit considering requirements, usability, scalability, implementation complexity, and cost.

**3. Alternative solution**

A reasonable alternative, such as a bundle compared with separately purchased products.

The system should explain trade-offs instead of presenting a score without reasoning.

---

## 11. Pricing Calculator

Pricing must be calculated using structured, verified records—not generated by the LLM.

### Pricing inputs

- Product and plan.
- Country or region.
- Currency.
- Billing frequency.
- Number and type of licenses.
- Minimum license requirements.
- Add-ons.
- Usage-based charges.
- One-time implementation costs, if included.
- Taxes, if applicable and supported by the available data.
- Discounts, only when explicitly supplied and verified.

### Example calculation model

```text
Subscription subtotal
    = Sum of (plan price × applicable license quantity)

Add-on subtotal
    = Sum of applicable add-on charges

Estimated recurring total
    = Subscription subtotal + Add-on subtotal

Estimated payable total
    = Recurring total + applicable taxes and one-time charges
```

This is a simplified model. Actual products may use different licensing, usage, billing, or add-on structures. Implement a product-specific pricing strategy rather than assuming every plan is priced per user.

### Pricing record requirements

Each price should include:

- Product and plan.
- Country or region.
- Currency.
- Amount.
- Billing period.
- Pricing unit.
- License conditions.
- Tax inclusion status.
- Source URL.
- Last-verified date.
- Effective date, where available.

### Pricing safeguards

- Do not mix monthly and annual prices.
- Do not assume annual billing is always cheaper without verifying the displayed terms.
- Do not apply one product's license model to another.
- Do not invent discounts.
- Flag prices that are stale or unavailable.
- Show assumptions and exclusions.
- Treat the result as an estimate until commercially verified.

---

## 12. Recommendation Report

The dashboard should show the following.

### Client context

- Business model.
- Industry.
- Locations.
- Number of users.
- Required workflows.
- Budget.
- Billing preference.

### Recommended solution

For each recommended product:

- Product name.
- Selected plan.
- Reason for recommendation.
- Requirements it satisfies.
- Relevant feature evidence.
- License quantity and model.
- Estimated cost.
- Add-ons or integrations.
- Known limitations.

### Comparison

Compare:

- Minimum viable solution.
- Recommended solution.
- Alternative solution.

### Risks and unanswered questions

Show:

- Unverified features.
- Missing requirements.
- Integration dependencies.
- Customization needs.
- Pricing uncertainty.
- Licensing assumptions.

### Evidence

Every important product, plan, and pricing claim should have a source reference and verification date.

### Human review

The consultant should be able to:

- Approve a recommendation.
- Reject a candidate.
- Edit requirements.
- Correct an extraction error.
- Add an implementation note.
- Mark a source as outdated.
- Record the final decision.

---

## 13. Suggested API Design

The following endpoints are a starting point. Adjust them as the implementation evolves.

| Method | Endpoint | Responsibility |
|---|---|---|
| POST | `/assessments` | Create a client assessment |
| POST | `/assessments/{id}/input` | Submit notes or requirements |
| POST | `/assessments/{id}/extract` | Extract structured requirements |
| GET | `/assessments/{id}/requirements` | Retrieve extracted requirements |
| POST | `/assessments/{id}/clarify` | Submit clarification answers |
| POST | `/assessments/{id}/recommend` | Run recommendation workflow |
| GET | `/assessments/{id}/recommendations` | Retrieve candidate recommendations |
| GET | `/products` | List products |
| GET | `/products/{id}/plans` | List plans for a product |
| GET | `/plans/{id}/features` | Retrieve plan feature information |
| POST | `/pricing/estimate` | Calculate estimated pricing |
| POST | `/recommendations/{id}/review` | Record consultant review |
| GET | `/assessments/{id}/report` | Retrieve or export report |

Use authentication and role-based access control. Client information should be isolated between assessments and organizations.

---

## 14. Suggested Technology Stack

| Layer | Suggested technology | Reason |
|---|---|---|
| Frontend | React | Consultant dashboard |
| Backend | Python + FastAPI | API and application services |
| Data validation | Pydantic | Structured input and output |
| Main database | PostgreSQL | Products, plans, features, prices, assessments |
| Vector search | pgvector initially, or another vector database | Document retrieval |
| LLM | OpenAI API or another approved model | Requirement extraction and explanations |
| Embeddings | Suitable embedding model | Semantic document retrieval |
| Workflow orchestration | LangGraph, if needed | Explicit multi-step workflow and state |
| Testing | Pytest | Unit and integration tests |
| Evaluation | Custom test sets; RAGAS where suitable | Retrieval and answer-quality evaluation |
| Deployment | Docker | Consistent packaging and deployment |
| Observability | Structured logs and tracing | Debugging, latency, and failure analysis |

### Architecture recommendation

Start with a modular monolith rather than microservices. Keep requirement extraction, retrieval, rules, pricing, and recommendation logic in separate Python modules. They can be split into services later if scale or team ownership requires it.

Do not introduce LangGraph, multiple agents, or a complex event system unless they solve a demonstrated problem.

---

## 15. Suggested Backend Project Structure

```text
zoho-recommendation-agent/
│
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── assessments.py
│   │   ├── products.py
│   │   ├── recommendations.py
│   │   └── pricing.py
│   │
│   ├── schemas/
│   │   ├── assessment.py
│   │   ├── requirements.py
│   │   ├── product.py
│   │   └── recommendation.py
│   │
│   ├── services/
│   │   ├── requirement_extractor.py
│   │   ├── requirement_validator.py
│   │   ├── retrieval_service.py
│   │   ├── rules_engine.py
│   │   ├── recommendation_engine.py
│   │   └── pricing_calculator.py
│   │
│   ├── repositories/
│   │   ├── product_repository.py
│   │   ├── plan_repository.py
│   │   └── assessment_repository.py
│   │
│   ├── ingestion/
│   │   ├── document_loader.py
│   │   ├── chunker.py
│   │   ├── embedder.py
│   │   └── source_validator.py
│   │
│   ├── workflows/
│   │   └── recommendation_workflow.py
│   │
│   └── core/
│       ├── config.py
│       ├── logging.py
│       └── security.py
│
├── data/
│   ├── sample_products/
│   └── evaluation_cases/
│
├── tests/
│   ├── test_extraction.py
│   ├── test_rules.py
│   ├── test_pricing.py
│   └── test_recommendations.py
│
├── migrations/
├── docker/
├── .env.example
├── requirements.txt
├── Dockerfile
└── README.md
```

---

## 16. Build Plan

### Phase 1 — Product and plan knowledge foundation

**Objective:** Build a trustworthy data foundation.

Tasks:

- Select 3–5 Zoho products frequently recommended by the partner team.
- Identify official product and pricing sources.
- Define product, plan, feature, license, and pricing schemas.
- Collect plan-specific feature information.
- Store source URLs and verification dates.
- Add a process to review and update stale information.
- Create sample client scenarios.

**Deliverable:** A PostgreSQL database containing a small, verified product catalogue.

**Exit criteria:** A consultant can query a product and see its plans, feature availability, pricing conditions, and source evidence.

### Phase 2 — Requirement extraction and RAG

**Objective:** Convert business descriptions into usable requirements.

Tasks:

- Create Pydantic requirement schemas.
- Accept manual text and meeting notes.
- Use an LLM to extract structured requirements.
- Separate explicit facts, inferences, assumptions, and unknowns.
- Build document ingestion and chunking.
- Generate embeddings and retrieve relevant documentation.
- Add source citations to retrieved evidence.
- Implement clarification questions.

**Deliverable:** A requirement extraction and evidence retrieval workflow.

**Exit criteria:** Given a test scenario, the system extracts the expected requirements and retrieves relevant, source-backed documentation.

### Phase 3 — Rules, recommendation, and pricing

**Objective:** Produce valid and cost-aware recommendations.

Tasks:

- Implement mandatory feature checks.
- Implement plan and license constraints.
- Handle add-ons and integration dependencies.
- Reject candidates that fail mandatory requirements.
- Calculate costs using structured pricing records.
- Compare separate applications with eligible bundles.
- Rank feasible candidates using transparent criteria.
- Generate an explainable recommendation report.

**Deliverable:** A working recommendation engine.

**Exit criteria:** All mandatory requirements are either verified as supported or explicitly flagged. Pricing calculations pass test cases.

### Phase 4 — Consultant dashboard and review

**Objective:** Make the solution useful in daily partner work.

Tasks:

- Build assessment creation and requirement editing.
- Display missing information and clarification questions.
- Display recommended products and plans.
- Compare alternatives and estimated costs.
- Show sources, assumptions, and confidence indicators.
- Add consultant approval and correction.
- Export an assessment or proposal.

**Deliverable:** An MVP that a consultant can use with real, anonymized client scenarios.

### Phase 5 — Live meeting assistant

**Objective:** Assist consultants during meetings.

Tasks:

- Add speech-to-text integration.
- Obtain appropriate participant consent.
- Stream transcript segments to the backend.
- Incrementally extract new requirements.
- Update missing-information questions.
- Re-run relevant validation when requirements change.
- Display recommendations with clear provisional status.
- Keep final approval with the consultant.

**Deliverable:** A real-time meeting assistant.

---

## 17. Evaluation Strategy

Do not evaluate the project only by whether the LLM gives a convincing answer. Evaluate each component independently.

### A. Requirement extraction

Metrics:

- Field-level accuracy.
- Precision and recall for mandatory requirements.
- Correct identification of unknowns.
- Correct separation of facts and assumptions.

### B. Retrieval quality

Metrics:

- Recall@K.
- Precision@K.
- Mean reciprocal rank, where useful.
- Source relevance.
- Correct region and plan filtering.

### C. Plan validation

Metrics:

- Mandatory feature validation accuracy.
- False-positive rate for unsupported features.
- Correct handling of unknown feature status.
- Correct handling of add-ons and limits.

A false positive—claiming a plan supports a feature when it does not—is particularly serious.

### D. Pricing

Test:

- Monthly versus annual billing.
- Different license quantities.
- Minimum license requirements.
- Add-ons.
- Different regions and currencies.
- Tax inclusion and exclusion.
- Missing or stale prices.

Pricing should be tested with deterministic expected results.

### E. Recommendation usefulness

Ask experienced consultants to review anonymized scenarios and score:

- Requirement fit.
- Product suitability.
- Plan accuracy.
- Cost suitability.
- Explanation quality.
- Practical implementation feasibility.

### Initial release gates

- No unsupported mandatory feature should be represented as verified.
- Every displayed price must have a region, currency, billing period, pricing unit, and source.
- Every recommendation must show its assumptions.
- Uncertain data must be visible.
- Consultant approval is required before the output is treated as a final proposal.

---

## 18. Data Freshness and Source Governance

Zoho products, editions, features, and prices can change. A recommendation system is only as trustworthy as the data behind it.

### Source priority

1. Official Zoho product documentation.
2. Official Zoho plan comparison pages.
3. Official regional pricing pages.
4. Official API and integration documentation.
5. Verified partner documentation and internal implementation knowledge.

Third-party blogs may help discover topics, but should not override official evidence for plan eligibility or price.

### Data freshness strategy

- Store the date each source was retrieved.
- Store the date each record was last verified.
- Periodically check important source pages for changes.
- Flag records that exceed an agreed freshness threshold.
- Require manual verification when automated extraction detects a change.
- Keep a history of price and feature changes.
- Record which data version was used for each recommendation.

Do not assume that a web page can always be scraped reliably or that a displayed price applies to every region and customer.

---

## 19. Security and Privacy

Client meeting notes may contain commercially sensitive information.

Minimum safeguards:

- Obtain appropriate consent before recording or transcribing meetings.
- Avoid storing unnecessary personal data.
- Use access controls and organization-level data isolation.
- Encrypt data in transit and at rest.
- Protect API keys and secrets.
- Avoid logging sensitive transcript content unnecessarily.
- Define retention and deletion policies.
- Do not use client data to train external models unless explicitly authorized.
- Ensure uploaded documents are handled safely.
- Audit access to assessments and recommendations.

---

## 20. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Outdated Zoho pricing | Store source and verification date; flag stale records |
| Incorrect plan recommendation | Deterministic feature and plan validation |
| LLM invents a feature | Ground explanations in retrieved evidence; validate against database |
| Wrong user/license calculation | Product-specific licensing rules |
| Missing business requirements | Clarification workflow |
| Incorrect regional assumptions | Region-aware product and pricing data |
| Bundle comparison is misleading | Explicitly model bundle eligibility and licensing conditions |
| Overcomplicated agent architecture | Begin with a modular workflow and add agents only when justified |
| Consultant over-trusts output | Human approval and visible evidence |
| Poor retrieval quality | Metadata filtering, evaluation set, and retrieval tuning |

---

## 21. Example End-to-End Scenario

### Client input

A distributor explains:

> We distribute products to retailers. We have 15 employees and 5 salespeople. We want to manage leads, track stock, create invoices, and monitor monthly sales.

### Step 1 — Extract

The LLM extracts:

- Industry: distribution.
- Business model: B2B.
- Sales users: 5.
- Total employees: 15.
- Mandatory needs: lead management, inventory, invoicing, reporting.

### Step 2 — Clarify

The system asks about warehouses, stock tracking requirements, accounting needs, and user access.

### Step 3 — Retrieve

The RAG service retrieves official documentation for relevant products, plan comparisons, and integrations.

### Step 4 — Validate

The rules engine checks each candidate plan against every mandatory feature and relevant licensing condition.

### Step 5 — Compare

The recommendation engine compares:

- Separate application combination.
- Suitable bundle, if licensing conditions permit.
- Alternative feasible combination.

### Step 6 — Price

The pricing calculator uses verified regional price records and the actual license requirements.

### Step 7 — Report

The dashboard presents:

- Recommended solution.
- Minimum viable solution.
- Alternative.
- Feature coverage.
- Estimated recurring cost.
- Assumptions and exclusions.
- Missing information.
- Source evidence.
- Consultant approval status.

**Important:** Product names, editions, and prices in a real report must come from current verified records. This scenario does not assert that any particular Zoho plan is suitable.

---

## 22. Important Design Decisions

| Question | Initial decision | Reason |
|---|---|---|
| Single agent or multi-agent? | One orchestrated workflow | Easier to test and maintain |
| RAG or database? | Both | Documents explain; structured data validates |
| LLM or rules engine for eligibility? | Rules engine | Plan eligibility must be deterministic |
| LLM or code for pricing? | Deterministic calculator | Pricing needs reproducibility |
| Microservices or modular monolith? | Modular monolith | Lower MVP complexity |
| Live meeting or notes first? | Notes/manual input first | Avoid real-time complexity initially |
| All Zoho products or limited catalogue? | Start with 3–5 products | Build and evaluate a reliable foundation |
| Autonomous recommendation or human approval? | Human approval | Consultant remains accountable |

---

## 23. Recommended First Milestone

Do not begin by building the voice assistant or a multi-agent system.

Build one complete, testable flow:

```text
Client business description
        ↓
LLM requirement extraction
        ↓
Structured requirements
        ↓
Clarification and validation
        ↓
Retrieve product and plan information
        ↓
Rules-based feature eligibility
        ↓
Compare feasible plans
        ↓
Calculate estimated price
        ↓
Explain recommendation with evidence
        ↓
Consultant approval
```

Use only 3–5 products initially, and manually verify the product and plan data.

This first milestone will demonstrate the core business value of the idea.

---

## 24. Learning Areas and Technical Gaps to Track

Use this section to compare the project with your AI engineering learning roadmap.

| Topic | Where it is used | Priority |
|---|---|---|
| Python fundamentals | Backend services and business logic | High |
| FastAPI | APIs and workflow endpoints | High |
| Pydantic | Requirement and response schemas | High |
| SQL and PostgreSQL | Product and pricing database | High |
| LLM structured output | Requirement extraction | High |
| Prompt engineering | Extraction and explanation | High |
| Embeddings | Document indexing | High |
| RAG and metadata filtering | Product documentation retrieval | High |
| Chunking and reranking | Retrieval quality | Medium |
| Rules engine design | Plan and feature validation | High |
| Recommendation/ranking algorithms | Comparing feasible solutions | High |
| LangGraph | Stateful workflow orchestration | Medium |
| Evaluation | Testing extraction, retrieval, and recommendations | High |
| Docker | Packaging and deployment | Medium |
| Authentication and security | Protecting client data | Medium |
| Speech-to-text | Future live meeting assistant | Later |
| Real-time streaming | Future live recommendations | Later |
| Observability | Production monitoring | Medium |

### Suggested learning order

1. Python, Pydantic, and FastAPI.
2. SQL and relational data modelling.
3. LLM structured outputs and requirement extraction.
4. RAG, embeddings, chunking, and metadata filters.
5. Rules engine and deterministic pricing.
6. Recommendation ranking and explainability.
7. Evaluation and testing.
8. LangGraph orchestration, if useful.
9. Docker and deployment.
10. Speech-to-text and real-time systems.

---

## 25. Definition of Done for the MVP

The MVP is ready for controlled consultant testing when:

- [ ] A consultant can create a client assessment.
- [ ] The system accepts notes or manually entered requirements.
- [ ] The LLM extracts structured requirements.
- [ ] Explicit requirements and assumptions are distinguished.
- [ ] Missing information generates clarification questions.
- [ ] The product catalogue contains verified records for the selected products.
- [ ] Plan-specific features and limits are stored.
- [ ] Each important record has source and verification metadata.
- [ ] RAG retrieves relevant supporting documentation.
- [ ] The rules engine validates mandatory feature eligibility.
- [ ] Ineligible candidates are rejected or clearly flagged.
- [ ] Pricing uses deterministic, tested calculations.
- [ ] The system compares at least two feasible options when available.
- [ ] The report explains the recommendation and its trade-offs.
- [ ] Uncertainty and outdated data are visible.
- [ ] A consultant can review and approve the result.
- [ ] Evaluation scenarios cover extraction, retrieval, eligibility, and pricing.

---

## 26. Final Recommendation

The strongest version of this project is not simply a chatbot that knows Zoho products.

It is a **business requirement analysis and software subscription decision-support system**.

Its real value comes from connecting four capabilities:

1. Understanding the client's business.
2. Mapping business requirements to software capabilities.
3. Verifying product and subscription eligibility.
4. Comparing solutions and calculating costs with evidence.

Start with a small, accurate catalogue and a deterministic recommendation workflow. Expand the product coverage only after the system performs reliably on real-world test scenarios.

The long-term vision can be a live meeting assistant that helps a Zoho consultant make better decisions while speaking with a client.

---

## Reference and Data Collection Checklist

Before implementing real Zoho recommendations, collect and verify:

- Official Zoho product catalogue.
- Official product feature comparison pages.
- Official regional pricing pages.
- Plan-specific user and usage limits.
- Add-on pricing and eligibility.
- Bundle licensing rules.
- Integration capabilities and restrictions.
- API availability and limits.
- Product-specific terms and regional conditions.
- Internal partner implementation knowledge, clearly separated from official product facts.

**Source policy:** Use official Zoho sources as the authority for product, plan, feature, and pricing claims. Store source URLs and verification dates with the data. Treat all example values in this document as illustrative until independently verified.
