# Daftar Sotak — Delivery Status & Roadmap

## Completed & Verified Scope

### Part 1 — Core Working Slice (Complete)
- Odoo 19 Community + PostgreSQL 16 (`pgvector`) Docker Compose stack & GitHub Actions CI.
- 12 core ORM models with native `vector(1536)` + HNSW cosine index.
- Strict 3-role RBAC (`Farmer`, `Veterinarian`, `System Admin`) via `res.groups.privilege`, `ir.model.access.csv`, and `ir.rule`.
- Explicit `*_provided` flags (missing != 0), immutable confirmed logs, and append-only audit trail (`daftar.daily.log.audit`).
- `gemini-4-neon` Egyptian Arabic voice extraction with prompt-injection guard, non-diagnostic clinical scrubber, house alias matching, and automatic manual fallback.
- 7 deterministic, non-LLM alert rules triggered automatically on confirm & audited edits.
- Mobile-first Arabic RTL core UI + access-checked audio streaming (`/daftar/audio/<id>`).
- Evaluation harness (`eval/run_audio_eval.py`) separating `--offline` text validation from `--audio-manifest` real-audio accuracy.

### Part 2A — Vet Pre-Visit Brief & Grounded KB RAG (Complete)
- Vet/Admin-only Pre-Visit Brief (`/daftar/vet-brief`, `/daftar/vet-brief/flock/<id>?window=7|14|30`) combining DB KPIs, trends, alerts, and inline access-checked audio playback.
- Grounded Knowledge Base (`/daftar/kb`) with PDF/DOCX/TXT page-anchored indexing, `gemini-embedding-2` + `pgvector` retrieval, mandatory document title + page citations, DB-vs-RAG query separation, hard farmer drug/dose refusal, and vet-only verbatim quotes from `is_vet_approved` documents.

### Part 2B — Complete Web Pages & Documentation Suite (Complete)
- Farms & Houses directory (`/daftar/farms`) with spoken Arabic aliases and Farmer/Admin house creation (`/daftar/farms/create-house`).
- Flock Detail page (`/daftar/flocks/<id>`) with KPIs, active alerts, chronological logs, inline audio playback, and immutable audit trail.
- Public Arabic informational pages (`/daftar/about`, `/daftar/how-it-works`, `/daftar/contact`).
- Bilingual `README.md`, Architecture Diagram (`docs/architecture.md`), User Guide, Deployment Guide, 3-Minute Demo Script, and `test_part2b_pages.py`.

---

## Honest Post-MVP Roadmap

### Phase 3 — Field Validation & Real-Audio Benchmark
- Collect a balanced dataset of real farm-environment Egyptian Arabic recordings (background ventilation fans, varied accents, unit mixes) and publish real-audio accuracy metrics using `eval/run_audio_eval.py --audio-manifest`.
- Conduct licensed veterinary review to validate breed-specific temperature curves (Cobb, Ross, Arbor Acres, Sasso) and replace default unvalidated thresholds.

### Phase 4 — Offline-First PWA & Low-Connectivity Sync
- Add Service Worker + IndexedDB queue so farmers in zero-signal barns can record voice notes offline and auto-sync when 3G/4G returns.
- Optional WhatsApp Business / voice-note webhook ingestion tied strictly to verified farmer phone numbers and the same Review & Confirm workflow.

### Phase 5 — Operational Analytics & Lab Integrations
- Automated FCR (Feed Conversion Ratio) and water-to-feed ratio trend charts once weekly bird-weight logs are added.
- Structured attachment support for veterinary lab reports (serology / post-mortem PDFs) indexed directly into farm-scoped Knowledge Base documents.
- Multi-language UI toggle (Egyptian Arabic / Modern Standard Arabic / English) for integrated poultry companies.
