# Adding a new product to ZORA (example: Zoho Inventory)

ZORA covers Zoho Books, Zoho Billing and Zoho Procurement (India). This guide shows the steps to add another product, using **Zoho Inventory** as the example.

**The rule behind every step:** data that **decides** a plan is checked by a person. Data that only **explains** is prepared automatically.

## 1. The whole flow

```mermaid
flowchart TD
    A([Decide to add Zoho Inventory]) --> B["Step 1: Code<br/>open the gate, update wording"]
    B --> C["Step 2: Help pages<br/>automatic, for explaining"]
    B --> D["Step 3: Plan facts<br/>manual, for deciding"]
    C --> E["Step 4: Test"]
    D --> E
    E --> F{All tests give<br/>the expected answers?}
    F -- Yes --> G([Release: Inventory is live])
    F -- No --> H["Fix: facts, descriptions,<br/>router wording or page list"]
    H --> E

    classDef manual fill:#fde7c8,stroke:#c77700,color:#000
    classDef auto fill:#d4f0dc,stroke:#2e7d32,color:#000
    classDef code fill:#dce8fb,stroke:#1f5fbf,color:#000
    class B code
    class C auto
    class D manual
```

Colours: blue = code change, green = automatic, orange = done by a person.

## 2. Step 1: Code (once, about 1 hour)

```mermaid
flowchart TD
    S([Start]) --> A["Add 'Zoho Inventory' to ALLOWED_PRODUCTS<br/>backend/app/ingestion/plan_facts.py"]
    A --> N["This one line lets Inventory into<br/>plan facts AND help pages"]
    N --> R["Update the router prompt<br/>backend/app/agent/router.py"]
    R --> W{"Does 'finance related' cover<br/>stock and warehouses?"}
    W -- No --> X["Widen it, or Inventory notes<br/>may be stopped as off-topic"]
    X --> R2
    W -- Yes --> R2["Update the AI's instructions<br/>backend/app/agent/extract.py"]
    R2 --> U["Update screen wording:<br/>brand line, notes hint,<br/>off-topic message, stats label"]
    U --> E([Code ready])
```

The router currently asks whether the text is "finance related" (accounting, invoicing, billing, purchasing). Notes such as "they track stock in 3 warehouses" could be judged off-topic and stopped. Widen this question and re-test the router before release.

**Already works for any product, with no change needed:** the AI's feature list, the plan check, the user and location count rules, the "Choose one" note, search filters, the report and the screen cards.

## 3. Step 2: Help pages (automatic, about 30 minutes plus a 3-minute run)

```mermaid
flowchart TD
    A["A person adds Inventory help links to<br/>data/sources/help_sources.csv"] --> B["Run: python -m app.ingestion.documents<br/>data/sources/help_sources.csv"]
    B --> C{"Zoho India /in/ link,<br/>not a pricing page?"}
    C -- No --> X["Refused"]
    C -- Yes --> D["Fetch the page<br/>obeys robots.txt, 3 s between pages"]
    D --> E["Save a raw copy in data/raw/<br/>never pushed to git"]
    E --> F["Clean: keep the article,<br/>remove menus, buttons, images"]
    F --> G["Chunk: pieces of about 450 units,<br/>60 overlap"]
    G --> H["Store in the database<br/>product, region IN, link, date"]
    H --> I["Run: python -m app.ingestion.embed"]
    I --> J["Each piece becomes a vector<br/>nomic-embed-text"]
    J --> K["A person checks a few real chunks<br/>and adds search test questions"]
    K --> L([Searchable: shown as 'Zoho help articles'])
```

Help articles only explain. They never decide a plan.

## 4. Step 3: Plan facts (manual on purpose, about 2 to 4 hours)

```mermaid
flowchart TD
    A["Copy feature names from Zoho Inventory's<br/>India comparison page"] --> B["Save as<br/>data/plan_facts/reference/inventory_feature_names.txt"]
    B --> C["Code makes empty rows:<br/>every plan × every feature"]
    C --> D["A person fills each row from the Zoho page:<br/>included, not_included, limited + number, ..."]
    D --> E["Add the rows to plan_facts.csv"]
    E --> F["Dry run: python -m app.ingestion.plan_facts<br/>data/plan_facts/plan_facts.csv --dry-run"]
    F --> G{"Every row valid?<br/>product, value, link, date"}
    G -- No --> D
    G -- Yes --> H["Load the WHOLE file<br/>missing facts get 'needs review'"]
    H --> I["Write what each feature means in<br/>feature_descriptions.csv, then load it"]
    I --> J([Inventory features appear<br/>in the AI's list and the plan check])
```

Plan facts are never filled by a program. A misread page would become a false "fits", which is the most serious mistake this system can make.

## 5. Step 4: Test (about 1 hour)

```mermaid
flowchart TD
    A["Write 3 to 5 made-up Inventory client notes<br/>with the expected plan"] --> B["Run them on the app"]
    B --> C["Add Inventory notes to the router test set<br/>run: python -m app.evaluation.router"]
    C --> D["Re-run Tests 1-8 and A-C<br/>for Books, Billing and Procurement"]
    D --> E["Run all automatic tests<br/>pytest and npm test"]
    E --> F{"Everything as expected,<br/>no client notes stopped?"}
    F -- Yes --> G([Ready to release])
    F -- No --> H([Fix and test again])
```

## 6. Effort summary

| Part | Who | Time |
|---|---|---|
| Code and wording | Developer | about 1 hour |
| Choosing help pages | Person | about 30 minutes |
| Fetching and embedding | Program | about 3 minutes |
| **Plan facts** | **Person** | **2 to 4 hours** |
| Testing | Person and program | about 1 hour |

## 7. What could be automated later

| Idea | Benefit | Safe? |
|---|---|---|
| A script that makes the empty plan-fact rows | Saves typing | Yes: it creates no answers |
| A weekly check that re-reads Zoho's comparison pages and **warns** about differences | Catches Zoho changes early | Yes: a person still updates the facts |
| Re-fetching help pages on a schedule | Keeps articles fresh (30-day limit) | Yes |
| A program **filling** plan facts from the page | Faster | **No**: a misread page becomes a false "fits" |
