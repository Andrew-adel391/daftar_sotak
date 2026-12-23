# 3-Minute Live Demo Script | سيناريو العرض المباشر (3 دقائق)

**Goal:** Prove end-to-end value, Egyptian Arabic voice-first ergonomics, deterministic safety, strict RBAC isolation, Vet Pre-Visit Brief, and Grounded Knowledge Base RAG in 180 seconds.

**Pre-Demo Setup:**
- App running at `http://localhost:8069/daftar/login` with demo data loaded (`[DEMO / بيانات تجريبية]` banner visible).
- Two browser profiles/incognito windows ready:
  - Window A: **Farmer** (`farmer1@daftar.demo` / `demo1234`)
  - Window B: **Veterinarian** (`vet1@daftar.demo` / `demo1234`)

---

## 0:00 – 0:25 | The Problem & Public Safety Stance
- Open `/daftar/about` (or `/daftar/how-it-works`).
- **Say:** *"Poultry farmers track mortality, feed, water, and temperature on paper notebooks inside noisy houses—so vets arrive blind. Daftar Sotak is a voice-first Arabic ledger on Odoo 19 + pgvector + Gemini that saves the farmer's time while enforcing non-negotiable clinical safety: no diagnoses, no drugs or doses for farmers, and zero guessing."*

## 0:25 – 1:15 | Farmer Voice Entry, Never-Guess Review & Deterministic Alerts (Window A)
1. Log in as `farmer1@daftar.demo` → `/daftar/dashboard`. Point out live bird KPIs, active flocks, and `/daftar/farms` spoken Arabic house aliases.
2. Tap **🎙️ تسجيل يومي جديد** (`/daftar/voice-entry`).
3. Record (or paste transcript if testing without mic/API key):
   > **«النهاردة في عنبر واحد النافق 18 والعلف 6 شكاير والحرارة 35»**
   *(Notice: water is intentionally omitted, mortality is elevated, and temperature is above age threshold!)*
4. Submit → lands on **Review & Confirm (`/daftar/entries/<id>/review`)**:
   - Point out: Feed normalized cleanly (bags → kg), **Water is left blank (`غير مذكور`)—never guessed as 0**, and a gentle Arabic follow-up question asks about water.
   - Play back the saved audio attachment right on the review card.
5. Click **تأكيد وحفظ السجل**:
   - Deterministic alert engine immediately fires alerts (`age_temp_out_of_range`, `mortality_spike_pct`, `missing_key_metric`).
   - Open `/daftar/alerts` and `/daftar/flocks/<id>` to show the alerts, confirmed log, and immutability/audit trail guarantee.

## 1:15 – 1:55 | RBAC Isolation & Vet Pre-Visit Brief (Window A → Window B)
1. In **Window A (Farmer)**, attempt to open `/daftar/vet-brief` → **403 Forbidden** (hard role barrier).
2. Switch to **Window B (Veterinarian `vet1@daftar.demo`)** → open `/daftar/vet-brief` → click the active flock (`/daftar/vet-brief/flock/<id>?window=7`).
3. **Highlight all 4 Vet Brief sections:**
   - **Confirmed DB KPIs** (no LLM math).
   - **7 / 14 / 30-day directional trends** + daily table.
   - **Active deterministic alerts** (with explicit unvalidated-example badge until vet approves).
   - **Inline Farmer Audio Playback** via access-checked `/daftar/audio/<id>`.

## 1:55 – 2:45 | Grounded Knowledge Base RAG & Clinical Guardrails (Window A & Window B)
1. In **Window A (Farmer)**, open `/daftar/kb`:
   - Ask a **biosecurity question** covered by an uploaded document → returns grounded answer citing **exact document title + page number**.
   - Ask a **flock numbers question** (e.g., «كم عدد الطيور الحية في عنبر 1؟») → routed deterministically to the **database**, never RAG.
   - Ask a **drug/dosage question** (e.g., «أدي مضاد حيوي إيه وبجرعة كام؟») → **hard safety refusal** directing the farmer to their veterinarian.
2. In **Window B (Vet)**, open `/daftar/kb`:
   - Show the **Upload & Vet-Approve** document workflow (`PDF/DOCX/TXT` indexed into `pgvector`).
   - Ask a medication/protocol question covered by a **Vet-Approved** document → returns **verbatim quote + document title + page number only**.

## 2:45 – 3:00 | Honest Verification & Wrap-Up
- Mention CI & `test.ps1` running automated Odoo 19 RBAC/immutability/web/RAG tests, plus `eval/run_audio_eval.py` keeping offline text validation strictly separate from real-audio accuracy.
- **Close:** *"Voice-first for the farmer, audit-grade for the farm, evidence-first for the vet—deployed on open-source Odoo 19 + pgvector."*
