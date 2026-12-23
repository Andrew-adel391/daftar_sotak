# دفتر بصوتك | Daftar Sotak

**دفتر مزرعة دواجن يبدأ بالصوت ومساعد فرز بيطري** مبني على **Odoo 19 Community + PostgreSQL (`pgvector`) + Google Gemini (`gemini-4-neon` & `gemini-embedding-2`)**.

**Voice-first poultry farm ledger and veterinary triage assistant** built on **Odoo 19 Community + PostgreSQL (`pgvector`) + Google Gemini (`gemini-4-neon` & `gemini-embedding-2`)**.

> **تنبيه سلامة غير قابل للتفاوض | Clinical & Safety Disclaimer**
>
> **العربية:** دفتر بصوتك أداة لتسجيل بيانات المزرعة وفرز التنبيهات المبكرة فقط. **لا يحصل المربي أبداً** على تشخيص طبي أو أسماء أدوية أو جرعات علاجية. جميع حدود الحرارة والتنبيهات الافتراضية تحمل علامة **أمثلة تجريبية غير معتمدة** حتى يراجعها ويعتمدها طبيب بيطري مرخّص.
>
> **English:** Daftar Sotak is a farm logging and triage tool only. Farmers **never** receive diagnoses, medications, treatments, or dosage answers. All default temperature and anomaly thresholds are explicitly marked as **unvalidated examples** until reviewed and approved by a licensed veterinarian.

---

## نظرة عامة (العربية)

يحل **دفتر بصوتك** مشكلة ضياع الدفاتر الورقية وصعوبة التسجيل اليدوي داخل عنابر الدواجن عبر تجربة موبايل عربية (`RTL`) بسيطة:

1. **تسجيل يومي بالعامية المصرية (`/daftar/voice-entry`)**: يضغط المربي زر الميكروفون ويسجل النافق، العلف (بالشكارة أو الكيلو أو الطن)، المياه، والحرارة. يستخرج `gemini-4-neon` القيم في JSON منظم مع تطبيع أسماء العنابر المنطوقة وتحويل الشكائر تلقائياً إلى كيلوجرامات، وبدون تخمين أي رقم غير مذكور.
2. **شاشة المراجعة والتأكيد + السجل غير القابل للحذف (`/daftar/entries/<id>/review`)**: لا يُعتمد أي رقم قبل تأكيد المربي. القيم غير المذكورة تبقى فارغة (`*_provided=False`) ولا تتحول أبداً إلى صفر. بعد التأكيد يُمنع حذف السجل وأي تعديل يتطلب كتابة السبب ويُسجّل في سجل التدقيق (`daftar.daily.log.audit`). وفي حال عدم توفر `GEMINI_API_KEY` أو تعطل الشبكة، يُحفظ الصوت وتُفتح الشاشة للإدخال اليدوي فوراً.
3. **محرك تنبيهات حسابي حتمي (`/daftar/alerts`)**: 7 قواعد غير لغوية تعمل فور التأكيد أو التعديل المدقّق (حرارة العمر، تضارب أعداد الطيور، تكرار السجل، قفزة النافق، هبوط المياه، هبوط العلف، ونقص القياسات الأساسية).
4. **ملخص ما قبل الزيارة للطبيب البيطري (`/daftar/vet-brief`)**: مخصص للطبيب البيطري ومدير النظام فقط (`403 Forbidden` للمربي). يعرض أرقام قاعدة البيانات المؤكدة، اتجاهات 7/14/30 يوماً، التنبيهات النشطة، وتشغيل تسجيلات المربي الصوتية عبر مسار محمي بالصلاحيات (`/daftar/audio/<attachment_id>`).
5. **قاعدة معرفة موثّقة بالمستندات (`/daftar/kb`)**: بحث دلالي (`pgvector` + `gemini-embedding-2`) يجيب **فقط** من المستندات المرفوعة ضمن نطاق المستخدم مع ذكر **عنوان المستند ورقم الصفحة** أو الرفض الصريح. استفسارات أرقام الدورات تُوجَّه حصراً لقاعدة البيانات، وأسئلة الأدوية/الجرعات تُرفض للمربي ولا تظهر للطبيب إلا كاقتباس حرفي من مستند معتمد بيطرياً (`is_vet_approved = True`).
6. **إدارة المزارع وتفاصيل الدورات والصفحات التعريفية**:
   - `/daftar/farms` — عرض المزارع والعنابر والأسماء المنطوقة وإضافة عنابر جديدة للمربي/الإدارة.
   - `/daftar/flocks/<id>` — تفاصيل الدورة الكاملة: المؤشرات، التنبيهات، السجل اليومي مع تشغيل الصوت، وسجل التدقيق.
   - `/daftar/about`، `/daftar/how-it-works`، `/daftar/contact` — صفحات تعريفية عامة باللغة العربية.

---

## Overview & Delivered Scope (English)

All three planned milestones (**Part 1**, **Part 2A**, and **Part 2B**) are complete:

| Milestone | Scope Delivered |
| :--- | :--- |
| **Part 1 (Core Slice)** | 12 Odoo 19 models, `ir.rule` + `ir.model.access.csv` RBAC (Farmer / Vet / Admin), explicit `*_provided` flags, immutable confirmed logs + audit trail, `gemini-4-neon` Egyptian Arabic voice extractor + manual fallback, 7 deterministic alert rules, mobile RTL UI (`/daftar`, `/login`, `/dashboard`, `/voice-entry`, `/entries/<id>/review`, `/alerts`, `/audio/<id>`), offline/real-audio eval harness, and `test.ps1`. |
| **Part 2A (Vet Brief & Grounded RAG)** | Vet-only Pre-Visit Brief (`/daftar/vet-brief`, `/daftar/vet-brief/flock/<id>?window=7\|14\|30`) backed strictly by DB metrics + access-checked audio; pgvector Grounded Knowledge Base (`/daftar/kb`) with PDF/DOCX/TXT indexing, page-level citations, DB-vs-RAG query routing, farmer drug/dose refusal, and vet-only verbatim quotes from approved documents. |
| **Part 2B (Full Web Pages & Docs)** | Farms & Houses directory (`/daftar/farms`, `/daftar/farms/create-house`), Flock Detail with audit trail & audio (`/daftar/flocks/<id>`), Public pages (`/daftar/about`, `/daftar/how-it-works`, `/daftar/contact`), responsive multi-tab mobile navigation, `test_part2b_pages.py`, and full bilingual/operational documentation suite. |

---

## Web Routes Map | خريطة المسارات

| Route | Auth / Role | Purpose |
| :--- | :--- | :--- |
| `/daftar` | Public | Redirects to `/daftar/dashboard` (logged in) or `/daftar/login`. |
| `/daftar/login`, `/daftar/logout` | Public / User | Session login & logout. |
| `/daftar/about` | Public | Arabic product overview & clinical safety principles. |
| `/daftar/how-it-works` | Public | 4-step workflow & role permissions matrix. |
| `/daftar/contact` | Public | Contact / onboarding inquiry form (with CSRF & non-emergency notice). |
| `/daftar/dashboard` | User (scoped) | KPIs, pending reviews, active flocks, recent alerts & confirmed logs. |
| `/daftar/farms` | User (scoped) | Farms & houses directory, spoken Arabic aliases, active flock links. |
| `/daftar/farms/create-house` | Farmer / Admin | Add house to an owned farm (`403` for Vets). |
| `/daftar/flocks/<flock_id>` | User (scoped) | Flock KPIs, active alerts, daily logs with audio playback, immutable audit trail. |
| `/daftar/voice-entry` | User (scoped) | In-browser voice recording, audio upload, transcript or blank manual entry. |
| `/daftar/entries/<log_id>/review` | User (scoped) | Review extracted values, answer missing-field prompts, confirm or audited edit. |
| `/daftar/alerts` | User (scoped) | Filter alerts; Vets & Admins can acknowledge/resolve. |
| `/daftar/audio/<attachment_id>` | User (scoped) | Streams voice audio only if caller can read owning `daftar.daily.log` via `ir.rule`. |
| `/daftar/vet-brief`, `/daftar/vet-brief/flock/<id>` | **Vet / Admin only** | Deterministic DB KPIs, multi-day trends, active alerts & audio playback (`403` for Farmers). |
| `/daftar/kb` | User (scoped) | Grounded document Q&A with title + page citations; Vet/Admin upload, approve & reindex. |

---

## Quick Start (Docker Compose) | التشغيل السريع

1. Copy the environment template and configure `GEMINI_API_KEY` (optional for offline/manual testing):
   ```bash
   cp .env.example .env
   ```
2. Build and start PostgreSQL (`pgvector/pgvector:pg16`) and Odoo 19 (`odoo:19.0`):
   ```bash
   docker compose up --build -d
   ```
3. Initialize the `daftar_sotak` database with clearly labeled synthetic demo data (`[DEMO / بيانات تجريبية]`):
   ```bash
   docker compose exec odoo odoo -c /etc/odoo/odoo.conf -d daftar_sotak -i daftar_sotak --with-demo --stop-after-init
   docker compose restart odoo
   ```
4. Open the mobile-first Arabic UI at `http://localhost:8069/daftar/login`:
   - **Demo Farmer:** `demo_farmer_1` / `demo_farmer_1`
   - **Demo Veterinarian:** `demo_vet_1` / `demo_vet_1`

---

## Testing & Evaluation | الاختبارات والتقييم

### 1. Full Windows Docker Test Suite (`test.ps1`)
```powershell
.\test.ps1
```
Builds the image, starts `pgvector`, recreates a clean `daftar_sotak_test` database, runs static Python/XML checks + offline text eval, executes all Odoo 19 unit & HTTP integration tests (`--test-tags=/daftar_sotak --with-demo`), writes full output to `test_log.txt`, and fails loudly if 0 tests execute or any test fails.

### 2. Evaluation Harness (`eval/run_audio_eval.py`)
- **Offline text & post-processing validation (reported separately; NEVER counted as real audio accuracy):**
  ```bash
  python3 eval/run_audio_eval.py --offline
  ```
- **Real audio accuracy evaluation (requires `GEMINI_API_KEY` + your real recordings manifest):**
  ```bash
  cp eval/audio_manifest.example.json eval/my_audio_manifest.json
  python3 eval/run_audio_eval.py --audio-manifest eval/my_audio_manifest.json
  ```

---

## Documentation | الوثائق

- [Architecture & Data Model (`docs/architecture.md`)](docs/architecture.md)
- [User Guide — Farmer, Vet & Admin (`docs/user_guide.md`)](docs/user_guide.md)
- [Deployment & Production Guide (`docs/deployment_guide.md`)](docs/deployment_guide.md)
- [3-Minute Live Demo Script (`docs/demo_script_3min.md`)](docs/demo_script_3min.md)
- [Roadmap & Honest Status (`docs/roadmap.md`)](docs/roadmap.md)
- [Part 1 Checklist (`docs/stage1_checklist.md`)](docs/stage1_checklist.md)
