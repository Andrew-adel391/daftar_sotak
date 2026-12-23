# Daftar Sotak

**Voice-first poultry farm ledger and veterinary triage assistant** built on **Odoo 19 Community**, **PostgreSQL (`pgvector`)**, and **Google Gemini (`gemini-4-neon` & `gemini-embedding-2`)**.

![Odoo 19 Community](https://img.shields.io/badge/Odoo-19.0%20Community-714B67?logo=odoo&logoColor=white)
![PostgreSQL pgvector](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-336791?logo=postgresql&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google%20Gemini-4%20Neon%20%26%20Embedding%202-4285F4?logo=google&logoColor=white)
![License: LGPL-3.0](https://img.shields.io/badge/License-LGPL--3.0-blue.svg)

> **Clinical & Safety Disclaimer**
>
> Daftar Sotak is a farm logging and early-triage assistant only. **Farmers never receive medical diagnoses, drug names, treatment plans, or dosage recommendations.** All default temperature and anomaly thresholds shipped with the module are explicitly flagged as **unvalidated examples** until reviewed and approved by a licensed veterinarian.

---

## Why Daftar Sotak?

Paper notebooks and spreadsheets fail inside poultry houses: logs go missing, numbers are recorded late from memory, and veterinarians arrive on-site without reliable multi-day trends.

Daftar Sotak replaces paper ledgers with a **mobile-first, right-to-left (RTL) Egyptian Arabic web interface** backed by strict Odoo 19 accounting-grade data integrity:

- **Zero-friction voice capture** designed for poultry house workers speaking colloquial Egyptian Arabic.
- **Human-in-the-loop confirmation** so AI extraction never writes unverified numbers into official farm records.
- **Deterministic anomaly detection** computed strictly in Python/SQL—never delegated to an LLM.
- **Role-isolated veterinary workflows** separating farmer logging from clinician triage and citation-grounded technical references.

---

## Core Capabilities

### 1. Voice-First Daily Logging (`/daftar/voice-entry`)
Farmers tap the microphone button (or upload an audio clip) and report daily mortality, feed (in bags, kg, or tons), water consumption, and house temperature.
- Uses `gemini-4-neon` to extract structured JSON while normalizing spoken Egyptian Arabic house aliases and converting bags to kilograms automatically.
- **Never fabricates missing metrics:** unmentioned values stay unset (`*_provided = False`) rather than defaulting to `0`, while explicit zero mortality (e.g., *"no dead birds today"*) is accurately recorded as `0` (`mortality_provided = True`).
- **Offline / API-outage fallback:** if `GEMINI_API_KEY` is unset or unreachable, the audio recording is still preserved and the review screen opens immediately for manual entry.

### 2. Review, Confirmation & Immutable Audit Trail (`/daftar/entries/<id>/review`)
- Every extracted log starts in **Draft** status and highlights missing metrics with targeted follow-up prompts.
- Once confirmed by the farmer, **deletion is blocked** (`unlink` raises an error).
- Any post-confirmation edit requires a mandatory reason and writes an immutable before/after record to `daftar.daily.log.audit`.

### 3. Deterministic Alert Engine (`/daftar/alerts`)
Seven rule-based, non-LLM checks execute automatically upon log confirmation or audited edit:
1. Age-based temperature out of range
2. Bird count / live population inconsistency
3. Duplicate daily log for the same flock and date
4. Mortality spike vs. rolling baseline
5. Water consumption drop
6. Feed intake drop
7. Missing core daily measurements

### 4. Vet-Only Pre-Visit Brief (`/daftar/vet-brief`)
- Accessible **only to Veterinarians and Admins** (`403 Forbidden` for Farmers).
- Aggregates confirmed database KPIs, 7 / 14 / 30-day flock trends, active alerts, and direct playback of farmer voice recordings through an `ir.rule`-protected audio streaming endpoint (`/daftar/audio/<attachment_id>`).

### 5. Grounded Knowledge Base (`/daftar/kb`)
- Semantic search powered by **PostgreSQL `pgvector`** (native HNSW cosine index) and **`gemini-embedding-2`** over uploaded PDF, DOCX, and TXT documents.
- **Strict grounding & citations:** answers strictly from documents within the caller's access scope and cites **document title and page number**, or explicitly refuses when no supporting text exists.
- **Query routing & clinical guardrails:** flock metric questions are routed exclusively to the database; medication/dosage queries are refused for Farmers and surfaced to Veterinarians only as verbatim excerpts from vet-approved documents (`is_vet_approved = True`).

### 6. Farm Directory, Flock History & Public Pages
- **Farms & Houses (`/daftar/farms`)**: Manage farms, houses, spoken Arabic aliases, and add houses (Farmers/Admins only; `403` for Vets).
- **Flock Detail (`/daftar/flocks/<id>`)**: Full flock timeline with KPIs, active alerts, daily logs with audio playback, and immutable audit trail.
- **Public Pages (`/daftar/about`, `/daftar/how-it-works`, `/daftar/contact`)**: Public onboarding, workflow overview, and CSRF-protected contact form.

---

## Architecture & Tech Stack

| Layer | Technology |
| :--- | :--- |
| **ERP & Web Framework** | Odoo 19 Community (`base`, `mail`, `web`), QWeb mobile RTL templates |
| **Database & Vector Store** | PostgreSQL 16 + `pgvector` (`vector(1536)` + cosine HNSW index) |
| **Voice Extraction (LLM)** | Google Gemini (`gemini-4-neon`) via `google-genai` SDK + Pydantic validation |
| **Embeddings (RAG)** | Google Gemini (`gemini-embedding-2`, 1536 dimensions) + lexical fallback |
| **Document Parsing** | `pypdf` (PDF), `python-docx` (DOCX), UTF-8 plain text |
| **Security / RBAC** | 3-tier Odoo `ir.rule` + `ir.model.access.csv` (Farmer, Veterinarian, Admin) |
| **Containerization & CI** | Docker Compose (`odoo:19.0` + `pgvector/pgvector:pg16`), GitHub Actions, `test.ps1` |

### Repository Layout

```text
daftar_sotak_repo/
├── addons/daftar_sotak/
│   ├── controllers/         # HTTP routes, RBAC enforcement, protected audio streaming
│   ├── data/                # Default alert rules (unvalidated examples) & labeled demo data
│   ├── models/              # 12 Odoo models (farms, flocks, daily logs, audit, alerts, vet brief, KB)
│   ├── security/            # Security groups, record rules (ir.rule), and model ACLs
│   ├── services/            # Gemini voice extractor, prompt-injection sanitizer, pgvector RAG
│   ├── static/src/          # Mobile-first RTL CSS & browser MediaRecorder JS
│   ├── tests/               # 6 Odoo 19 unit & HttpCase integration test modules
│   └── views/               # Odoo backend views, menus, and QWeb mobile templates
├── config/odoo.conf         # Odoo runtime configuration
├── docker/postgres/         # Automatic pgvector extension init script
├── docs/                    # Architecture, user guide, deployment, demo script, roadmap
├── eval/                    # Offline text validation & real-audio evaluation harness
├── .github/workflows/ci.yml # Automated syntax, XML/CSV, eval & Odoo 19 Docker test pipeline
├── Dockerfile               # Odoo 19 image with Python AI/RAG dependencies
├── docker-compose.yml       # Local stack (PostgreSQL pgvector + Odoo 19)
├── requirements.txt         # Python dependencies
└── test.ps1                 # One-command Windows Docker Desktop test runner
```

---

## Web Routes & Permissions

| Route | Allowed Roles | Description |
| :--- | :--- | :--- |
| `/daftar` | Public | Redirects authenticated users to `/daftar/dashboard`, otherwise `/daftar/login`. |
| `/daftar/login`, `/daftar/logout` | Public / Auth | Session authentication. |
| `/daftar/about`, `/daftar/how-it-works`, `/daftar/contact` | Public | Product overview, 4-step workflow, role matrix, and onboarding inquiry form. |
| `/daftar/dashboard` | Farmer, Vet, Admin (scoped) | Flock KPIs, pending draft reviews, active alerts, and confirmed logs. |
| `/daftar/farms` | Farmer, Vet, Admin (scoped) | Farms, houses, spoken Arabic aliases, and active flock links. |
| `/daftar/farms/create-house` | **Farmer, Admin** | Create a new house under an owned farm (`403` for Vets). |
| `/daftar/flocks/<flock_id>` | Farmer, Vet, Admin (scoped) | Flock KPIs, active alerts, daily logs with audio, and audit history. |
| `/daftar/voice-entry` | Farmer, Vet, Admin (scoped) | Browser voice recording, audio upload, transcript entry, or blank manual form. |
| `/daftar/entries/<log_id>/review` | Farmer, Vet, Admin (scoped) | Inspect extracted values, answer missing-field prompts, confirm, or submit audited edits. |
| `/daftar/alerts` | Farmer, Vet, Admin (scoped) | Filter alerts; Vets and Admins can acknowledge and resolve alerts. |
| `/daftar/audio/<attachment_id>` | Scoped via `ir.rule` | Streams audio only if the caller has read access to the owning `daftar.daily.log`. |
| `/daftar/vet-brief`, `/daftar/vet-brief/flock/<id>` | **Vet, Admin only** | Confirmed DB KPIs, 7/14/30-day trends, active alerts, and audio playback (`403` for Farmers). |
| `/daftar/kb` | Farmer, Vet, Admin (scoped) | Citation-grounded document Q&A; Vet/Admin upload, vet-approval, and reindexing. |

---

## Quick Start (Docker Compose)

### Prerequisites
- Docker Engine & Docker Compose v2 (or Docker Desktop on Windows/macOS)
- *(Optional)* A [Google Gemini API key](https://aistudio.google.com/) for live voice extraction and vector embeddings (the app and full test suite also work offline with manual fallback)

### 1. Configure Environment Variables
```bash
cp .env.example .env
```
Open `.env` and set `GEMINI_API_KEY` (leave blank for offline/manual testing) along with your preferred database credentials.

### 2. Build and Launch Services
```bash
docker compose up --build -d
```

### 3. Initialize the Database with Demo Data
```bash
docker compose exec odoo odoo -c /etc/odoo/odoo.conf \
  -d daftar_sotak -i daftar_sotak --with-demo --stop-after-init
docker compose restart odoo
```

### 4. Log In
Open **`http://localhost:8069/daftar/login`** in your browser:

| Role | Username | Password |
| :--- | :--- | :--- |
| **Demo Farmer 1** | `farmer1@daftar.demo` | `demo1234` |
| **Demo Farmer 2** | `farmer2@daftar.demo` | `demo1234` |
| **Demo Veterinarian** | `vet1@daftar.demo` | `demo1234` |

*(All demo farms, flocks, and logs are explicitly labeled as synthetic demo data.)*

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | *(empty)* | Google Gemini API key. If empty, voice logs fall back to manual entry and KB uses lexical search. |
| `GEMINI_MODEL` | `gemini-4-neon` | Gemini model used for structured Egyptian Arabic voice extraction. |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-2` | Embedding model used for `pgvector` knowledge-base indexing. |
| `GEMINI_EMBEDDING_DIM` | `1536` | Vector dimension (`1536` fits within pgvector's 2000-dim HNSW float32 index limit). |
| `GEMINI_TIMEOUT_SECONDS` | `30` | HTTP timeout for Gemini API requests. |
| `POSTGRES_DB` | `daftar_sotak` | PostgreSQL database name. |
| `POSTGRES_USER` | `odoo` | PostgreSQL role name. |
| `POSTGRES_PASSWORD` | `change_me_strong_db_password` | PostgreSQL password (change before production deployment). |
| `ODOO_PORT` | `8069` | Host port exposed for Odoo HTTP traffic. |

---

## Testing & Evaluation

### 1. Windows Docker Desktop (Full End-to-End Suite)
```powershell
.\test.ps1
```
Builds the Odoo 19 image, starts `pgvector`, recreates a clean `daftar_sotak_test` database, runs Python/XML static checks and offline text evaluation, executes all Odoo 19 unit and HTTP tests (`--test-tags=/daftar_sotak --with-demo`), writes full logs to `test_log.txt`, and fails loudly if zero tests execute or any test fails.

### 2. Linux / macOS Docker Test Run
```bash
docker compose build odoo
docker compose up -d db
docker compose run --rm -e GEMINI_API_KEY="" odoo odoo \
  -c /etc/odoo/odoo.conf \
  -d daftar_sotak_test -i daftar_sotak --with-demo \
  --test-tags=/daftar_sotak --stop-after-init --log-level=test
```

### 3. Voice Extraction Evaluation Harness (`eval/run_audio_eval.py`)
- **Offline text & sanitization suite** (validates deterministic parsing, prompt-injection scrubbing, and negative-value rejection—reported separately and never counted as real audio accuracy):
  ```bash
  python3 eval/run_audio_eval.py --offline
  ```
- **Real audio accuracy evaluation** (requires `GEMINI_API_KEY` and a local manifest of real recordings):
  ```bash
  cp eval/audio_manifest.example.json eval/my_audio_manifest.json
  python3 eval/run_audio_eval.py --audio-manifest eval/my_audio_manifest.json
  ```

### 4. Continuous Integration (GitHub Actions)
`.github/workflows/ci.yml` automatically runs two jobs on every push and pull request:
1. **`static-checks`** — Python bytecode compilation, XML/CSV validation, and offline evaluation harness.
2. **`odoo-tests`** — Full Docker image build against `odoo:19.0` + `pgvector/pgvector:pg16` service container running the complete `/daftar_sotak` Odoo 19 test suite.

---

## Documentation

- [Architecture & Data Model (`docs/architecture.md`)](docs/architecture.md)
- [User Guide — Farmer, Vet & Admin (`docs/user_guide.md`)](docs/user_guide.md)
- [Deployment & Production Guide (`docs/deployment_guide.md`)](docs/deployment_guide.md)
- [3-Minute Live Demo Script (`docs/demo_script_3min.md`)](docs/demo_script_3min.md)
- [Roadmap & Delivery Status (`docs/roadmap.md`)](docs/roadmap.md)
- [Part 1 Checklist (`docs/stage1_checklist.md`)](docs/stage1_checklist.md)

---

## License

This project is licensed under the **GNU Lesser General Public License v3.0 (LGPL-3.0)** — see the [`LICENSE`](LICENSE) file for details.
