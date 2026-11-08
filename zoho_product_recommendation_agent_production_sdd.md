# Zoho Product Recommendation Agent

## Production System Design Document (SDD)

**Document version:** 1.0\
**Status:** Initial production architecture baseline\
**User model:** Internal consulting team\
**Initial users:** 5--10 consultants\
**Input method:** Manual requirements entry and pasted meeting notes\
**Deployment:** Local/private infrastructure\
**Architecture:** Modular monolith\
**Frontend:** React\
**Backend:** Python + FastAPI\
**Database:** PostgreSQL + pgvector

------------------------------------------------------------------------

## 1. Executive Summary

The Zoho Product Recommendation Agent is an AI-assisted decision-support
application for internal Zoho consultants. It helps consultants
translate client business requirements into suitable Zoho product and
subscription recommendations.

The system will:

1.  Understand client business requirements.
2.  Extract structured functional requirements.
3.  Identify missing or ambiguous information.
4.  Retrieve relevant Zoho product documentation.
5.  Validate product and subscription eligibility.
6.  Compare feasible product and plan combinations.
7.  Calculate estimated subscription costs.
8.  Generate evidence-backed recommendations.
9.  Allow a consultant or reviewer to approve the result.

### Core design principle

Use the LLM to understand and explain. Use RAG to retrieve supporting
evidence. Use structured data and deterministic rules to validate
eligibility and calculate prices.

The LLM must not invent feature availability, subscription limits, or
prices.

### Non-goals for the first release

-   Autonomous subscription purchasing.
-   Automatic Zoho account creation.
-   Live meeting transcription.
-   Public customer portal.
-   Mandatory multi-agent architecture.
-   Automatic commercial negotiation.
-   Recommendations based only on pretrained LLM knowledge.

------------------------------------------------------------------------

## 2. Architecture Decisions

  Decision                 Selected approach
  ------------------------ ------------------------------------------------
  User model               Internal consulting team
  Initial users            5--10 consultants
  Input method             Manual entry and pasted meeting notes
  Frontend                 React
  Backend                  Python + FastAPI
  Data validation          Pydantic
  Main database            PostgreSQL
  Vector search            pgvector
  LLM                      Configurable provider
  Embeddings               Configurable embedding provider
  AI workflow              Python application services
  Workflow orchestration   LangGraph only if justified
  Deployment               Docker Compose on local/private infrastructure
  Authentication           Internal user authentication
  Monitoring               Structured logs and health checks

### Why a modular monolith?

The initial scale does not justify separate microservices for
requirement extraction, RAG, pricing, and recommendation.

A modular monolith provides: - One backend application. - Separate
internal modules for each responsibility. - Clear interfaces between
modules. - One main relational database. - Simpler development,
debugging, testing, and deployment.

Individual modules can be extracted into services later if scale or team
ownership requires it.

------------------------------------------------------------------------

## 3. Business Problem and Goals

### Business problem

Zoho consultants receive business requirements from clients but must
manually determine:

-   Which Zoho products support the client's processes.
-   Which subscription plans contain the required features.
-   Whether integrations or add-ons are necessary.
-   Which licensing model applies.
-   What the estimated subscription cost will be.
-   Which solution provides the best overall fit.

### Business objective

Reduce consultant research effort while improving recommendation
consistency, accuracy, transparency, and traceability.

### Success measures

Measure the application against a baseline: - Time spent preparing a
recommendation. - Accuracy of mandatory requirement extraction. -
Accuracy of plan eligibility checks. - Pricing calculation accuracy. -
Retrieval quality and evidence relevance. - Consultant approval and
correction rates.

Targets should be agreed after collecting baseline measurements; do not
invent performance claims before evaluation.

------------------------------------------------------------------------

## 4. Users and Permissions

Although the application is internal, use role-based access control from
the beginning.

  -----------------------------------------------------------------------
  Role                                Responsibilities
  ----------------------------------- -----------------------------------
  Admin                               Manage users, product data, plans,
                                      pricing, and configuration

  Consultant                          Create assessments, enter
                                      requirements, generate
                                      recommendations

  Reviewer                            Review, edit, approve, or reject
                                      recommendations
  -----------------------------------------------------------------------

### Access control matrix

  Capability                   Admin     Consultant         Reviewer
  -------------------------- ------- -------------- ----------------
  Create assessment              Yes            Yes              Yes
  Edit assessment                Yes   Own/assigned          Limited
  View assessments               All   Own/assigned         Assigned
  Manage product catalogue       Yes             No               No
  Update pricing                 Yes             No               No
  Generate recommendations       Yes            Yes              Yes
  Approve recommendations        Yes             No              Yes
  Manage users                   Yes             No               No
  View audit history             Yes   Own activity   Assigned cases

For the initial release, use one organization context. Record the
creator and reviewer of every assessment and recommendation.

------------------------------------------------------------------------

## 5. High-Level Architecture

``` mermaid
flowchart TD
    A[React Consultant Dashboard] --> B[FastAPI Backend]
    B --> C[Authentication and Authorization]
    C --> D[Application Services]

    D --> E[Assessment Service]
    D --> F[Requirement Extraction]
    D --> G[Clarification Service]
    D --> H[RAG Service]
    D --> I[Rules Engine]
    D --> J[Recommendation Engine]
    D --> K[Pricing Calculator]
    D --> L[Report Service]

    E --> M[(PostgreSQL)]
    F --> N[LLM Provider]
    H --> O[Embedding Provider]
    H --> P[(pgvector)]
    I --> M
    J --> M
    K --> M
    L --> M

    Q[Approved Zoho Sources] --> R[Knowledge Ingestion]
    R --> M
    R --> P
```

### Main components

  -----------------------------------------------------------------------
  Component                           Responsibility
  ----------------------------------- -----------------------------------
  React dashboard                     Capture requirements and display
                                      recommendations

  FastAPI backend                     APIs, authentication,
                                      authorization, and coordination

  Requirement extractor               Convert client language into
                                      structured requirements

  Requirement validator               Identify missing, ambiguous, or
                                      conflicting details

  RAG service                         Retrieve supporting product
                                      documentation

  Product database                    Store products, plans, features,
                                      limits, and prices

  Rules engine                        Check hard constraints and plan
                                      eligibility

  Recommendation engine               Compare and rank feasible solutions

  Pricing calculator                  Calculate estimated costs
                                      deterministically

  Human review                        Approve or correct recommendations

  Ingestion pipeline                  Keep product and pricing knowledge
                                      current
  -----------------------------------------------------------------------

### Separate two workflows

**Knowledge ingestion** 1. Collect approved sources. 2. Extract and
validate information. 3. Store structured product and pricing records.
4. Process documents and create embeddings. 5. Make approved information
available to recommendations.

**Recommendation execution** 1. Consultant submits requirements. 2.
System extracts and validates requirements. 3. RAG retrieves evidence.
4. Rules validate eligibility. 5. Recommendation engine compares
feasible options. 6. Pricing calculator calculates costs. 7. Consultant
reviews the report.

Do not download and re-index all product documents for every client
request.

------------------------------------------------------------------------

## 6. Component-Level Design

### 6.1 Frontend --- React

Recommended screens:

  Screen              Purpose
  ------------------- -----------------------------------------
  Login               Internal authentication
  Dashboard           Assessment overview and status
  New assessment      Enter client business information
  Requirements        Review extracted requirements
  Clarification       Answer missing-information questions
  Product catalogue   Browse products, plans, and features
  Recommendation      Compare products and subscription plans
  Pricing             View estimated costs
  Evidence            Review supporting documentation
  Report              Review and approve recommendation
  Admin               Manage users, product data, and pricing

### 6.2 Backend --- FastAPI

The backend owns the business workflow: - Authentication and
authorization. - Request validation. - Assessment management. - LLM
orchestration. - Retrieval coordination. - Business-rule execution. -
Pricing calculations. - Recommendation persistence. - Report
generation. - Audit logging.

The frontend must not calculate subscription prices or independently
decide plan eligibility.

### 6.3 Requirement extraction

Example input:

> We distribute products to retailers. We have 15 employees and 5
> salespeople. We want to manage leads, track stock, create invoices,
> and monitor monthly sales.

Illustrative structured output:

``` json
{
  "industry": "Product distribution",
  "business_model": "B2B",
  "users": {
    "total": 15,
    "sales": 5
  },
  "requirements": [
    {"name": "Lead management", "priority": "mandatory"},
    {"name": "Inventory management", "priority": "mandatory"},
    {"name": "Invoice creation", "priority": "mandatory"},
    {"name": "Monthly sales reporting", "priority": "mandatory"}
  ],
  "unknowns": [
    "Number of warehouses",
    "Stock tracking requirements",
    "Existing accounting software"
  ]
}
```

This is an illustrative schema, not a verified Zoho recommendation.

The LLM must distinguish: - Explicit client requirements. - Inferred
requirements. - Assumptions. - Unknown information.

If a client says they maintain stock, do not automatically assume
multi-warehouse management or batch tracking.

### 6.4 Requirement validation

The validation service should return: - Requirements that are
sufficiently clear. - Requirements needing clarification. - Conflicting
requirements. - Assumptions. - Whether recommendation can proceed. -
Questions ordered by importance.

Ask only questions that can materially change product selection, plan
eligibility, licensing, or price.

### 6.5 RAG service

Responsibilities: 1. Receive a product or feature query. 2. Apply
product, plan, and region metadata filters. 3. Retrieve relevant
document chunks. 4. Rank results. 5. Return supporting text and source
references. 6. Pass evidence to the recommendation workflow.

Suggested initial design: - Document-aware chunking. - Embeddings. -
PostgreSQL pgvector. - Metadata filtering. - Hybrid retrieval when
useful. - Reranking only if evaluation shows a benefit.

RAG should not be the authority for numerical prices or subscription
eligibility.

### 6.6 Rules engine

The rules engine is deterministic application logic.

Example simplified pseudocode:

``` python
def validate_candidate(plan, requirements):
    results = []

    for requirement in requirements:
        feature = find_plan_feature(
            plan.id,
            requirement.name
        )

        if feature is None:
            status = "unknown"
        elif feature.availability == "included":
            status = "passed"
        elif feature.availability == "not_included":
            status = "failed"
        else:
            status = "conditional"

        results.append({
            "requirement": requirement.name,
            "status": status
        })

    return results
```

Production implementation must also handle limits, add-ons,
integrations, licensing conditions, region, and source freshness.

### 6.7 Pricing calculator

The pricing calculator must be independent of the LLM.

It should support: - Monthly and annual billing. - Different licensing
models. - License quantities. - Add-ons. - Regional pricing. -
Currency. - Taxes when verified. - Discounts when explicitly approved. -
Effective dates.

Every calculation should retain its inputs and the exact pricing records
used.

### 6.8 Recommendation engine

The recommendation engine should: 1. Receive structured requirements. 2.
Identify suitable products. 3. Generate possible plan combinations. 4.
Reject candidates failing mandatory requirements. 5. Identify
conditional candidates. 6. Calculate costs. 7. Rank feasible options. 8.
Generate an evidence-grounded explanation.

A cheap but ineligible plan must never win because of a high overall
score.

------------------------------------------------------------------------

## 7. Database Design

PostgreSQL is the main source of truth. Use pgvector in the same
database initially.

### 7.1 Main entities

  Table                     Responsibility
  ------------------------- --------------------------------------
  users                     Internal users and roles
  assessments               Client assessment records
  assessment_inputs         Original submitted notes
  business_context          Industry, business model, location
  requirements              Extracted business requirements
  clarification_questions   Missing information
  clarification_answers     Consultant responses
  products                  Zoho product catalogue
  plans                     Subscription plans
  features                  Product capabilities
  plan_features             Feature availability by plan
  pricing                   Regional subscription prices
  addons                    Optional products and extensions
  documents                 Knowledge source metadata
  document_chunks           Document content and embeddings
  sources                   Source URLs and verification history
  recommendations           Generated recommendation sets
  recommendation_items      Product and plan candidates
  recommendation_evidence   Supporting source references
  reviews                   Consultant/reviewer decisions
  audit_logs                Important application activity

### 7.2 Database ER diagram

``` mermaid
erDiagram
    USERS ||--o{ ASSESSMENTS : creates
    ASSESSMENTS ||--o{ ASSESSMENT_INPUTS : receives
    ASSESSMENTS ||--o{ REQUIREMENTS : contains
    ASSESSMENTS ||--o{ CLARIFICATION_QUESTIONS : generates
    CLARIFICATION_QUESTIONS ||--o{ CLARIFICATION_ANSWERS : receives
    ASSESSMENTS ||--o{ RECOMMENDATIONS : produces

    PRODUCTS ||--o{ PLANS : offers
    PRODUCTS ||--o{ FEATURES : supports
    PLANS ||--o{ PLAN_FEATURES : includes
    FEATURES ||--o{ PLAN_FEATURES : maps
    PLANS ||--o{ PRICING : priced_by

    RECOMMENDATIONS ||--o{ RECOMMENDATION_ITEMS : contains
    RECOMMENDATION_ITEMS ||--o{ RECOMMENDATION_EVIDENCE : supports
    USERS ||--o{ REVIEWS : performs

    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : contains
    SOURCES ||--o{ DOCUMENTS : identifies
    USERS ||--o{ AUDIT_LOGS : generates
```

### 7.3 Important database rules

**Assessments** - Use UUID primary keys. - Record creator and
timestamps. - Preserve original submitted requirements.

**Requirements** - Requirement name and description. - Priority and
category. - Origin: explicit, inferred, or manually added. - Validation
status. - Consultant confirmation.

**Plans and features**

Do not use a simple Boolean for feature availability. Use controlled
values:

``` text
included
limited
available_as_addon
not_included
requires_integration
requires_custom_development
unknown
not_applicable
```

**Pricing**

Each record should include:

``` text
product_id
plan_id
region
currency
amount
billing_period
pricing_unit
effective_from
effective_to
verified_at
source_id
```

**Recommendations**

Save the knowledge and pricing versions used when the recommendation was
generated. This allows the team to explain why an earlier recommendation
differed from a later one.

### 7.4 Transactions

Save a recommendation atomically: - Recommendation header. - Candidate
products and plans. - Eligibility results. - Pricing breakdown. -
Evidence references.

If a required database operation fails, roll back the transaction.

------------------------------------------------------------------------

## 8. API Design

Use REST APIs with versioning.

Base path: `/api/v1`

  Method   Endpoint                                     Responsibility
  -------- -------------------------------------------- ---------------------------
  POST     `/auth/login`                                Login
  POST     `/auth/logout`                               Logout
  GET      `/users/me`                                  Current user
  POST     `/assessments`                               Create assessment
  GET      `/assessments`                               List assessments
  GET      `/assessments/{id}`                          Assessment details
  PATCH    `/assessments/{id}`                          Update assessment
  POST     `/assessments/{id}/extract`                  Extract requirements
  GET      `/assessments/{id}/requirements`             Get requirements
  PATCH    `/requirements/{id}`                         Correct a requirement
  POST     `/assessments/{id}/clarifications`           Generate questions
  POST     `/assessments/{id}/clarifications/answers`   Submit answers
  POST     `/assessments/{id}/recommend`                Start recommendation
  GET      `/recommendations/{id}`                      Retrieve recommendation
  POST     `/recommendations/{id}/review`               Approve or reject
  GET      `/products`                                  List products
  GET      `/products/{id}/plans`                       List plans
  GET      `/plans/{id}/features`                       Feature availability
  POST     `/pricing/estimate`                          Calculate estimated price
  GET      `/assessments/{id}/report`                   Retrieve report

### 8.1 Consistent response structure

Successful response:

``` json
{
  "success": true,
  "data": {},
  "message": "Assessment created successfully"
}
```

Error response:

``` json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid assessment input"
  }
}
```

Do not expose stack traces, database details, API keys, or internal
provider errors to the frontend.

### 8.2 Long-running AI requests

For short workflows, a bounded synchronous request may be acceptable.

For longer workflows:

``` text
POST /assessments/{id}/recommend
              |
              v
       Create job record
              |
              v
       Background worker
              |
              v
       Execute recommendation
              |
              v
       Save result and status
              |
              v
       Frontend polls job status
```

Use persistent job records rather than relying only on in-memory
background tasks.

------------------------------------------------------------------------

## 9. AI Workflow and Orchestration

Implement a controlled Python workflow initially.

``` mermaid
flowchart TD
    A[Manual Business Input] --> B[Pydantic Input Validation]
    B --> C[LLM Requirement Extraction]
    C --> D[Structured Requirement Validation]
    D --> E{Missing Information?}
    E -->|Yes| F[Generate Clarification Questions]
    F --> G[Consultant Answers]
    G --> D
    E -->|No| H[Recommendation Workflow]
    H --> I[Retrieve Product Evidence]
    I --> J[Load Structured Product Data]
    J --> K[Rules Engine]
    K --> L[Eligible Candidates]
    L --> M[Recommendation Ranking]
    M --> N[Deterministic Pricing]
    N --> O[Generate Explanation]
    O --> P[Validate Evidence and Output]
    P --> Q[Human Review]
    Q --> R[Approved Recommendation]
```

### 9.1 LLM responsibilities

Use the LLM for: - Understanding business language. - Extracting
requirements. - Generating clarification questions. - Summarizing
retrieved documentation. - Explaining recommendation trade-offs.

### 9.2 Deterministic responsibilities

Use normal Python code for: - Feature eligibility. - Licensing
constraints. - Price calculations. - Mandatory requirement coverage. -
Candidate rejection. - Currency and billing calculations. -
Required-field validation.

### 9.3 Guardrails

Before presenting a recommendation: - Check mandatory requirements. -
Check source availability and freshness. - Validate price records. -
Validate output structure. - Check citations against retrieved
evidence. - Flag unresolved uncertainty.

Pydantic validates structure; separate business and evidence checks
establish whether a recommendation is supported.

------------------------------------------------------------------------

## 10. Security Design

### 10.1 Authentication

Recommended initial approach: - Individual user accounts. - Password
hashing using Argon2id or another approved implementation. - Short-lived
access sessions. - Secure session handling. - Login rate limiting. -
Logout and session invalidation.

If the company already has an internal identity provider, consider
integrating it.

### 10.2 Authorization

Implement backend role-based access control. Frontend route protection
alone is insufficient.

Every assessment and recommendation request must check whether the
current user has permission to access that record.

### 10.3 Data protection

-   HTTPS on private networks where practical.
-   Encrypt database backups.
-   Protect environment variables and API keys.
-   Avoid unnecessary customer personal information.
-   Restrict access to uploaded documents.
-   Establish retention and deletion rules.
-   Keep sensitive data out of ordinary logs.

### 10.4 LLM provider privacy

Local application deployment does not automatically mean local AI
processing.

If an external LLM API is used, client meeting notes may leave the
private environment. Confirm company approval, define permitted data,
minimize or redact sensitive information, and protect API keys.

If strict local processing is required, use a locally hosted model
through an appropriate inference server.

------------------------------------------------------------------------

## 11. Local Infrastructure and Deployment

### 11.1 Deployment topology

For 5--10 consultants, use a dedicated private server or workstation
accessible over the company's authorized LAN or VPN.

Do not use a developer laptop as the permanent production host.

``` text
Consultant computers
        |
        | Private network / VPN
        v
Private application host
        |
        +-- Reverse proxy / HTTPS
        |
        +-- React frontend
        |
        +-- FastAPI backend
        |
        +-- PostgreSQL + pgvector
        |
        +-- Optional background worker
        |
        +-- Optional local LLM runtime
        |
        +-- Persistent storage and backups
```

### 11.2 Docker Compose services

  Service         Purpose
  --------------- ----------------------------------------------
  frontend        React production build
  backend         FastAPI
  database        PostgreSQL + pgvector
  reverse-proxy   HTTPS and request routing
  worker          Background recommendation and ingestion jobs
  llm-runtime     Optional local inference server

The worker and local inference runtime can be introduced when needed.

### 11.3 Deployment structure

``` text
zoho-agent/
├── frontend/
├── backend/
├── infrastructure/
│   ├── docker-compose.yml
│   ├── nginx/
│   └── database/
├── storage/
│   ├── documents/
│   └── reports/
├── backups/
├── .env
└── README.md
```

Database data and uploaded documents must use persistent volumes, not
disposable container storage.

### 11.4 Environment configuration

``` text
APP_ENV=production
DATABASE_URL=...
LLM_PROVIDER=...
LLM_MODEL=...
EMBEDDING_MODEL=...
VECTOR_DIMENSION=...
SECRET_KEY=...
DOCUMENT_STORAGE_PATH=...
```

Do not commit `.env` files or real credentials to Git.

### 11.5 Backup strategy

-   Daily database backups.
-   Regular document storage backups.
-   Encrypted backup copies.
-   Agreed retention policy.
-   Backup copies stored separately from the application host.
-   Periodic restore testing.

A backup is not reliable until restoration has been tested successfully.

------------------------------------------------------------------------

## 12. Failure Handling and Reliability

A production AI application must expect failures.

  -----------------------------------------------------------------------
  Failure                             Expected behavior
  ----------------------------------- -----------------------------------
  LLM unavailable                     Preserve assessment and show retry
                                      option

  Invalid LLM JSON                    Validate, retry with correction,
                                      then fail safely

  Embedding service unavailable       Do not silently skip document
                                      indexing

  No relevant RAG results             Flag insufficient evidence

  Database unavailable                Return controlled service error

  Stale pricing record                Mark price as unverified

  Conflicting feature information     Flag for admin review

  Pricing calculation error           Do not generate final cost

  Workflow interrupted                Resume or safely retry using saved
                                      job state

  Unauthorized access                 Reject request and log security
                                      event
  -----------------------------------------------------------------------

### 12.1 Retry strategy

Use retries only for transient failures.

``` python
MAX_RETRIES = 3

for attempt in range(MAX_RETRIES):
    try:
        result = call_llm()
        break
    except TemporaryProviderError:
        if attempt == MAX_RETRIES - 1:
            raise
```

Production implementation should include: - Exponential backoff. -
Request timeouts. - Retry limits. - Idempotency for repeated
operations. - Provider-specific error classification.

Do not retry invalid business data or permanent authorization failures.

### 12.2 Recommendation statuses

``` text
DRAFT
EXTRACTING
NEEDS_CLARIFICATION
READY_FOR_RECOMMENDATION
PROCESSING
COMPLETED
FAILED
REVIEW_PENDING
APPROVED
REJECTED
```

The frontend must display actual workflow status.

### 12.3 Idempotency

Prevent accidental duplicate recommendation processing. Use an
idempotency key or a unique active-job constraint associated with the
assessment and its requirement version.

------------------------------------------------------------------------

## 13. Data Management and Freshness

Product information is a critical dependency. Outdated data can produce
commercially incorrect recommendations.

### Source priority

1.  Official Zoho product documentation.
2.  Official plan comparison pages.
3.  Official regional pricing.
4.  Official API and integration documentation.
5.  Verified internal partner knowledge.

### Data lifecycle

``` mermaid
flowchart TD
    A[Official Zoho Source] --> B[Collect Information]
    B --> C[Extract Product Data]
    C --> D[Validate Against Source]
    D --> E{Approved?}
    E -->|No| F[Admin Review]
    F --> D
    E -->|Yes| G[Save Structured Records]
    G --> H[Document Processing]
    H --> I[Chunk and Embed]
    I --> J[Store in pgvector]
    J --> K[Available for Recommendations]
    K --> L[Periodic Freshness Review]
    L --> B
```

### Version management

Every important source record should retain: - Source URL and title. -
Retrieved timestamp. - Verification timestamp. - Region. - Product and
plan association. - Version or revision identifier where available. -
Verification status.

Recommendations should retain references to the exact records used.

------------------------------------------------------------------------

## 14. Testing Strategy

Testing must cover normal application behavior and AI-specific behavior.

### 14.1 Testing layers

  Testing type        What to validate
  ------------------- -------------------------------------------
  Unit tests          Pricing, rules, validators, ranking
  API tests           Endpoints, authentication, permissions
  Database tests      Relationships, constraints, transactions
  Integration tests   FastAPI, PostgreSQL, AI provider
  RAG evaluation      Retrieval relevance and source accuracy
  LLM evaluation      Extraction accuracy and structured output
  End-to-end tests    Complete consultant workflow
  Security tests      Unauthorized access and data leakage
  Recovery tests      Backup restoration and failed jobs

### 14.2 Important scenarios

**A. Complete requirements:** Extraction succeeds and recommendation can
proceed.

**B. Missing requirements:** Inventory is requested but warehouse
details are absent. The system asks a clarification question.

**C. Unsupported feature:** A mandatory feature is unavailable in a
candidate plan. The rules engine rejects that candidate.

**D. Outdated price:** Pricing exceeds the agreed freshness threshold.
The system flags the estimate.

**E. No relevant documentation:** The system reports insufficient
evidence rather than generating an unsupported claim.

**F. Repeated submission:** Duplicate recommendation processing is
prevented or handled idempotently.

### 14.3 AI evaluation metrics

  Component                Metrics
  ------------------------ ------------------------------------------
  Requirement extraction   Field-level accuracy, precision, recall
  Clarification            Missing-information detection accuracy
  RAG                      Recall@K, Precision@K, MRR
  Recommendation           Mandatory requirement coverage
  Pricing                  Exact calculation accuracy
  Explanation              Evidence support and factual consistency

The most important release criterion is that the system must not claim
an unsupported feature is available in a recommended plan.

------------------------------------------------------------------------

## 15. Observability and Monitoring

Track the following.

### Application metrics

-   API response time.
-   API error rate.
-   Database connectivity.
-   Active jobs.
-   Failed jobs.

### AI metrics

-   LLM response time.
-   Token consumption.
-   Provider errors.
-   Structured-output validation failures.
-   Retrieval latency.
-   Retrieval quality.

### Business metrics

-   Assessments created.
-   Recommendations generated.
-   Recommendations approved or rejected.
-   Average assessment completion time.
-   Consultant corrections.
-   Frequency of unverified product information.

### Structured logging

``` json
{
  "request_id": "req-1001",
  "assessment_id": "assessment-1001",
  "service": "recommendation",
  "status": "completed",
  "duration_ms": 4200
}
```

These values are illustrative. Do not log full client transcripts,
passwords, API keys, or confidential documents.

------------------------------------------------------------------------

## 16. Performance and Capacity Planning

The initial target is 5--10 internal users. Large-scale distributed
infrastructure is unnecessary.

The following are proposed engineering targets, not measured results.

  Operation                        Initial target
  ---------------------------- ------------------
  Dashboard API                      Under 500 ms
  Assessment creation              Under 1 second
  Structured database lookup         Under 300 ms
  Requirement extraction         Under 15 seconds
  Retrieval operation             Under 3 seconds
  Complete recommendation        Under 60 seconds

LLM operations vary with model, hardware, provider, and prompt size.

For longer tasks, use background processing.

### Initial scaling approach

-   One backend application.
-   One PostgreSQL instance.
-   One background worker when needed.
-   Limited concurrent AI requests.
-   Database connection pooling.
-   Appropriate indexes.
-   Bounded document retrieval.

Scale based on measurements.

------------------------------------------------------------------------

## 17. Production Deployment Process

Use three environments.

### Development

-   Developer machine.
-   Sample data.
-   Mock providers.
-   Fast iteration.

### Staging

-   Production-like Docker setup.
-   Test database.
-   Anonymized scenarios.
-   Integration and acceptance tests.

### Production

-   Private application host.
-   Approved users.
-   Verified product catalogue.
-   Protected database and backups.

### Release pipeline

``` text
Developer pushes code
        |
        v
Git repository
        |
        v
Automated tests
        |
        v
Build Docker images
        |
        v
Deploy to staging
        |
        v
Integration and acceptance tests
        |
        v
Admin approves release
        |
        v
Deploy to production
        |
        v
Health checks and monitoring
```

For the first release, deployment can be performed manually using a
controlled release script. CI/CD automation can follow once the workflow
is stable.

### Database migrations

Use Alembic.

Before deployment: 1. Back up the production database. 2. Review pending
migrations. 3. Test migrations on staging. 4. Apply production
migrations. 5. Run application health checks. 6. Verify critical
workflows.

Application rollback does not automatically make database rollback safe.

------------------------------------------------------------------------

## 18. Implementation Roadmap

  Phase   Deliverable                                         Priority
  ------- --------------------------------------------------- ----------
  1       Project setup, Docker, FastAPI, React, PostgreSQL   Critical
  2       Authentication, roles, assessment database          Critical
  3       Product catalogue and plan-feature schema           Critical
  4       Pydantic requirement extraction                     High
  5       Clarification workflow                              High
  6       Document ingestion and RAG                          High
  7       Rules engine and pricing                            Critical
  8       Recommendation and ranking                          Critical
  9       Dashboard and reports                               High
  10      Testing, security, and monitoring                   Critical
  11      Staging and production deployment                   Critical

### First milestone

A consultant can enter one business scenario and receive structured
requirements with missing information identified.

Do not build the entire recommendation engine before this workflow works
reliably.

------------------------------------------------------------------------

## 19. Production Readiness Checklist

### Business and functionality

-   [ ] Assessment creation and editing works.
-   [ ] Requirement extraction is validated.
-   [ ] Clarification workflow works.
-   [ ] Recommendations show evidence and alternatives.
-   [ ] Consultant approval is recorded.

### Data and AI

-   [ ] Initial 3--5 products have verified catalogue records.
-   [ ] Plan-feature mapping is validated.
-   [ ] Regional pricing is verified.
-   [ ] RAG evaluation dataset passes agreed thresholds.
-   [ ] Unsupported claims are blocked or flagged.

### Security

-   [ ] Individual login accounts work.
-   [ ] Backend role-based authorization is enforced.
-   [ ] Secrets are protected.
-   [ ] Sensitive data is excluded from logs.
-   [ ] Database and backups are protected.

### Infrastructure

-   [ ] Docker deployment is repeatable.
-   [ ] Database persistence is verified.
-   [ ] Health checks are implemented.
-   [ ] Backups and restoration are tested.
-   [ ] Staging and production configurations are separated.

### Operations

-   [ ] Error logs and request IDs are available.
-   [ ] Failed jobs can be investigated.
-   [ ] AI usage and costs are monitored.
-   [ ] Release and rollback procedures are documented.
-   [ ] User and admin operating guides are available.

A production release requires all critical security, data integrity,
pricing, and recommendation validation gates to pass.

------------------------------------------------------------------------

## 20. Final Architecture Recommendation

The strongest version of this project is not simply a chatbot that knows
Zoho products.

It is a **business requirement analysis and software subscription
decision-support system**.

Its value comes from connecting four capabilities:

1.  Understanding the client's business.
2.  Mapping business requirements to software capabilities.
3.  Verifying product and subscription eligibility.
4.  Comparing solutions and calculating costs with evidence.

Start with a small, accurate catalogue and a deterministic
recommendation workflow. Expand product coverage only after the system
performs reliably on real-world test scenarios.

### Recommended first technical deliverable

Build these two things first:

1.  Database ER diagram and schema.
2.  FastAPI backend project structure.

These establish the foundation for the rest of the application.

------------------------------------------------------------------------

## 21. Technical Decisions to Confirm Before Implementation

  -----------------------------------------------------------------------
  Decision                            Recommendation
  ----------------------------------- -----------------------------------
  AI hosting                          Approved API provider, or local
                                      inference if data must remain
                                      private

  Vector database                     PostgreSQL + pgvector

  Workflow                            Python service orchestration
                                      initially

  Deployment host                     Dedicated private machine

  Database migrations                 Alembic

  Testing                             Pytest

  Containerization                    Docker Compose

  Architecture                        Modular monolith
  -----------------------------------------------------------------------

**Important:** Local application deployment and local LLM inference are
separate decisions. Docker can run locally while the LLM is accessed
through an external API. Confirm organizational approval before sending
client information to an external provider.

------------------------------------------------------------------------

## 22. Future Expansion

After the first production release is stable, consider:

-   Live meeting transcription.
-   Incremental requirement extraction.
-   Real-time clarification questions.
-   More Zoho products.
-   Automated source change detection.
-   Advanced recommendation ranking.
-   Multi-tenant SaaS architecture.
-   Integration with CRM and proposal systems.

These are future capabilities, not requirements for the first release.
