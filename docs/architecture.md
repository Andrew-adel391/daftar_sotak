# Daftar Sotak — System Architecture & Data Model

## System Architecture Diagram

### Mermaid Diagram

```mermaid
flowchart TB
    subgraph Clients["Mobile-First Arabic RTL Web UI (Odoo QWeb)"]
        FUI["Farmer UI\nDashboard • Farms • Voice Entry\nReview • Alerts • KB Q&A"]
        VUI["Vet & Admin UI\nVet Pre-Visit Brief • Trends\nAudio Player • KB Upload/Approve"]
        PUI["Public Info Pages\nAbout • How It Works • Contact"]
    end

    subgraph Odoo["Odoo 19 Community (addons/daftar_sotak)"]
        CTRL["HTTP Controller\ncontrollers/main.py\n(CSRF + Session Auth + Role Guards)"]
        RBAC["Odoo RBAC & Record Isolation\nres.groups.privilege + ir.model.access.csv + ir.rule"]
        MODELS["12 Core ORM Models\nFarm • House • Flock • DailyLog • Audit\nAlert • Rules • TempThreshold • VetBrief • KB"]
        ALERTS["Deterministic Alert Engine\n(Non-LLM • 7 Rules on Confirm/Edit)"]
        VSVC["Voice Extractor Service\nservices/voice_extractor.py\n(Prompt-Injection Guard • Non-Diagnostic Scrubber\nArabic Alias Matcher • Never-Guess Flags)"]
        RAGSVC["Grounded KB RAG Service\nservices/kb_rag.py\n(DB-vs-RAG Router • Farmer Drug Refusal\nVet Approved Quote Gate • Citation Enforcer)"]
    end

    subgraph Storage["PostgreSQL 16 + pgvector"]
        PG[(Relational Farm Ledger\n& Immutable Audit Trail)]
        VEC[(daftar_kb_chunk.embedding\nvector(1536) + HNSW Cosine Index)]
        ATT[(ir.attachment\nAudio Files & KB Docs)]
    end

    subgraph Gemini["Google Gemini API (Graceful Fallback)"]
        GLLM["gemini-4-neon\nStructured Voice JSON &\nStrictly Grounded KB Q&A"]
        GEMB["gemini-embedding-2\n1536-dim Embeddings"]
    end

    FUI & VUI & PUI --> CTRL
    CTRL --> RBAC --> MODELS
    MODELS --> ALERTS
    CTRL --> VSVC
    CTRL --> RAGSVC
    VSVC -. "If API key present\n(else manual fallback)" .-> GLLM
    RAGSVC -. "Embeddings & cited answer" .-> GEMB
    RAGSVC -. "Grounded synthesis" .-> GLLM
    MODELS --> PG
    MODELS --> ATT
    RAGSVC --> VEC
    RAGSVC --> PG
```

### Plain-Text ASCII Architecture Overview

```text
+-----------------------------------------------------------------------+
|  Mobile Browser (Arabic RTL)                                          |
|  Public: /about, /how-it-works, /contact                              |
|  Farmer: /dashboard, /farms, /flocks/<id>, /voice-entry, /review,     |
|          /alerts, /kb, /audio/<id>                                    |
|  Vet:    All assigned-farm views + /vet-brief + KB Upload/Approve     |
+-----------------------------------+-----------------------------------+
                                    | HTTPS / Session + CSRF
                                    v
+-----------------------------------------------------------------------+
|  Odoo 19 Community (addons/daftar_sotak)                              |
|  +-----------------------------+   +-------------------------------+  |
|  | HTTP Controller (main.py)   |-->| ORM + ir.rule Isolation       |  |
|  | Role guards (403/404)       |   | (Farmer / Vet / Admin)        |  |
|  +-------------+---------------+   +---------------+---------------+  |
|                |                                   |                  |
|    +-----------+------------------+                v                  |
|    v                              v        +-----------------------+  |
|  +------------------------+ +------------+ | Deterministic Engine  |  |
|  | voice_extractor.py     | | kb_rag.py  | | - 7 Alert Rules       |  |
|  | - gemini-4-neon JSON   | | - DB Router| | - Audit Diff Writer   |  |
|  | - Arabic alias match   | | - Drug Gate| | - Vet Brief Metrics   |  |
|  | - Clinical scrubber    | | - Citations| +-----------+-----------+  |
|  | - Manual fallback      | | - pgvector |             |              |
|  +-----------+------------+ +-----+------+             |              |
+--------------|--------------------|--------------------|--------------+
               |                    |                    |
               v                    v                    v
   +----------------------+  +---------------------------------------+
   | Google Gemini API    |  | PostgreSQL 16 + pgvector              |
   | - gemini-4-neon      |  | - 12 relational tables                |
   | - gemini-embedding-2 |  | - vector(1536) + HNSW cosine index    |
   +----------------------+  +---------------------------------------+
```

---

## Key Safety & Architectural Invariants

1. **Zero Guessing (`*_provided` Booleans):** Missing or unclear values in voice notes are stored with `mortality_provided=False` (or `feed_provided=False`, etc.) and never coerced to `0`.
2. **Human-in-the-Loop Confirmation & Immutability:** Voice extraction always creates a `pending_review` draft. Confirmed logs cannot be deleted (`unlink` blocked) and edits require a non-empty audit reason written to the append-only `daftar.daily.log.audit` table.
3. **Deterministic Alerts Only:** All 7 anomaly rules execute in Python against confirmed DB fields — never via an LLM — and flag whether the triggering rule/threshold is still an unvalidated example (`is_from_unvalidated_rule`).
4. **Access-Checked Audio Streaming:** `/daftar/audio/<attachment_id>` verifies read access on the owning `daftar.daily.log` via Odoo ORM `ir.rule` (never `sudo()` before checking authorization).
5. **Strict RAG Separation & Clinical Guardrails:**
   - Flock counts, mortality, feed, water, and temperature questions are routed directly to deterministic ORM queries (never hallucinated from RAG chunks).
   - Document Q&A only answers from chunks visible under the caller's `ir.rule` scope (`global` + owned/assigned `farm_specific`), requiring **document title + page number** citations or an explicit refusal.
   - Drug, medication, treatment, and dosage queries are **always refused for Farmers** and returned to **Vets only as verbatim quotes from documents marked `is_vet_approved = True`**.

---

## Verified Platform Conventions

- **Odoo 19.0 Community (`odoo:19.0`)**:
  - Uses `res.groups.privilege` (`privilege_id` on `res.groups`) instead of the removed `category_id`.
  - Uses `group_ids` on `res.users` (replacing `groups_id`).
  - Uses `<list>` XML views (replacing `<tree>`).
  - Uses `ir.model.access.csv` + `ir.rule` (`groups` with `Command.link`) for RBAC and row-level isolation.
- **PostgreSQL + pgvector (`pgvector/pgvector:pg16`)**:
  - `daftar_kb_chunk.embedding` uses `vector(GEMINI_EMBEDDING_DIM)` (default `1536`) matching `gemini-embedding-2` `output_dimensionality`.
  - Automatically indexed via HNSW cosine similarity (`vector_cosine_ops`) when dimension <= 2000.
- **Gemini API**:
  - Extraction & grounded Q&A model: `GEMINI_MODEL=gemini-4-neon`.
  - Embedding model: `GEMINI_EMBEDDING_MODEL=gemini-embedding-2` (`output_dimensionality=1536`).

---

## Core Data Model (12 Models)

1. `daftar.farm` — Farm ownership (`owner_id`), assigned vets (`vet_ids`), bag weight (`bag_weight_kg`).
2. `daftar.house` — Poultry house (`farm_id`, `capacity`, `spoken_aliases`).
3. `daftar.flock` — Production cycle (`start_date`, `age_days`, `initial_bird_count`, `current_bird_count` derived strictly from `confirmed` logs).
4. `daftar.daily.log` — Daily entry with explicit `*_provided` booleans so `0` is never confused with missing/empty; audio attachment, transcript, raw extraction JSON, and enforced audit trail on confirmed records.
5. `daftar.daily.log.audit` — Append-only audit table logging `old_values_json`, `new_values_json`, `reason`, `changed_by`, `changed_at`.
6. `daftar.temp.threshold` — Age-based temperature limit table (`age_min_days`..`age_max_days`, `min_temp_c`, `max_temp_c`), optional farm override, marked `is_unvalidated_example=True` until vet approval.
7. `daftar.alert.rule.config` — Vet-editable deterministic thresholds, marked `is_unvalidated_example=True` until vet approval.
8. `daftar.alert` — Triggered alerts linked to farm, house, flock, daily log, and rule/threshold.
9. `daftar.vet.brief` — Pre-visit brief container backed by DB queries (Vet & Admin only).
10. `daftar.kb.document` — Scoped Knowledge Base (`global` + `farm_specific`) with `is_vet_approved` flag for vet-only cited drug/dose gating.
11. `daftar.kb.chunk` — Page-anchored text chunks + native pgvector `embedding vector(1536)`.
12. `daftar.kb.query.log` — Audit log of RAG Q&A, citations, refusals, and role-gating flags.

---

## Role & Access Matrix

| Model | Farmer | Veterinarian | Admin |
| :--- | :--- | :--- | :--- |
| `daftar.farm` | R/W/C own farms | R assigned farms | CRUD all |
| `daftar.house` / `daftar.flock` | R/W/C own farms | R assigned farms | CRUD all |
| `daftar.daily.log` | R/W/C own farms (no unlink confirmed; audit required on confirmed edit) | R assigned farms | CRUD all (no unlink confirmed; audit required on confirmed edit) |
| `daftar.daily.log.audit` | R own farms (append-only) | R assigned farms (append-only) | R all (append-only) |
| `daftar.temp.threshold` / `daftar.alert.rule.config` | R global + own farms | CRUD global + assigned farms + Approve | CRUD all + Approve |
| `daftar.alert` | R own farms | R/W assigned farms | CRUD all |
| `daftar.vet.brief` | No access (`403`) | R/W/C assigned farms | CRUD all |
| `daftar.kb.document` / `daftar.kb.chunk` | R global + own farms (read-only) | R global + assigned; W/C/U own global & assigned farms | CRUD all |
| `daftar.kb.query.log` | R/C own queries | R/C own queries | CRUD all |
