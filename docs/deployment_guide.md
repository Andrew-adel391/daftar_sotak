# Deployment & Operations Guide | دليل النشر والتشغيل

## 1. Prerequisites

- Docker Engine 24+ and Docker Compose v2 (`docker compose`).
- Minimum 2 vCPU / 4 GB RAM (4 GB+ recommended when running Odoo 19 + PostgreSQL `pgvector` together).
- Optional for live AI features: a valid Google Gemini API key (`GEMINI_API_KEY`). Without it, all farm logging, manual fallback, deterministic alerts, Vet Pre-Visit Brief, and keyword-grounded KB fallback still operate cleanly.

---

## 2. Local / Staging Deployment (Docker Compose)

1. **Configure Environment Variables:**
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and set strong values for:
   - `POSTGRES_PASSWORD`
   - `ODOO_ADMIN_PASSWD`
   - `GEMINI_API_KEY` (leave blank for offline/manual mode)
   - `GEMINI_MODEL=gemini-4-neon`
   - `GEMINI_EMBEDDING_MODEL=gemini-embedding-2`
   - `GEMINI_EMBEDDING_DIM=1536`

2. **Build and Launch Services:**
   ```bash
   docker compose up --build -d
   ```
   Verify PostgreSQL `pgvector` health:
   ```bash
   docker compose ps
   docker compose exec db psql -U odoo -d daftar_sotak -c "\dx vector"
   ```

3. **Initialize Database:**
   - **With demo data (staging / showcase):**
     ```bash
     docker compose exec odoo odoo -c /etc/odoo/odoo.conf -d daftar_sotak -i daftar_sotak --with-demo --stop-after-init
     ```
   - **Clean production database (NO synthetic demo records):**
     ```bash
     docker compose exec odoo odoo -c /etc/odoo/odoo.conf -d daftar_sotak -i daftar_sotak --without-demo=all --stop-after-init
     ```
   Restart Odoo afterward:
   ```bash
   docker compose restart odoo
   ```

4. **Upgrade Module After Code Updates:**
   ```bash
   docker compose exec odoo odoo -c /etc/odoo/odoo.conf -d daftar_sotak -u daftar_sotak --stop-after-init
   docker compose restart odoo
   ```

---

## 3. Running Automated Verification

### Windows (Docker Desktop)
```powershell
.\test.ps1
```
Pass `-SkipBuild` if the Docker image is already up to date:
```powershell
.\test.ps1 -SkipBuild
```
Full output is written to `test_log.txt`. The script fails if exit code != 0, 0 tests ran, or any test failed/errored.

### Linux / macOS / CI
GitHub Actions workflow `.github/workflows/ci.yml` runs automatically on pushes and PRs:
1. `static-checks`: `compileall`, XML & CSV validation, and `eval/run_audio_eval.py --offline`.
2. `odoo-tests`: Builds `Dockerfile`, spins up `pgvector/pgvector:pg16`, installs `daftar_sotak --with-demo`, and executes `--test-tags=/daftar_sotak`.

---

## 4. Production Hardening Checklist

1. **HTTPS / Reverse Proxy (Mandatory for Browser Microphone Access):**
   - Browsers require a **secure context (HTTPS)** to enable `navigator.mediaDevices.getUserMedia` (in-browser voice recording) on non-localhost domains.
   - Terminate TLS in Nginx or Caddy, forward `X-Forwarded-Proto: https` and `X-Forwarded-For`, and enable `proxy_mode = True` in `config/odoo.conf`.
   - Set `client_max_body_size 25M;` in Nginx to support audio notes and PDF/DOCX uploads.
2. **Disable Dev Reload & Database Manager Exposure:**
   - Remove `--dev=xml` from the production `docker-compose.yml` command.
   - Set `list_db = False` in `config/odoo.conf` and use a strong `admin_passwd`.
3. **Secrets & Key Rotation:**
   - Never commit `.env` to Git (enforced by `.gitignore`).
   - Rotate `GEMINI_API_KEY` via secret manager / `.env` and restart only the `odoo` service (`docker compose up -d odoo`).
4. **PostgreSQL + pgvector Backups:**
   - Schedule daily logical backups (`pg_dump -Fc`) plus filestore backups of `daftar_odoo_data` (which holds `ir.attachment` audio files and KB documents):
     ```bash
     docker compose exec -T db pg_dump -U odoo -Fc daftar_sotak > backup_$(date +%F).dump
     ```
   - Verify HNSW index health on `daftar_kb_chunk.embedding` (`vector(1536)`, `vector_cosine_ops`).
5. **Veterinary Governance Before Go-Live:**
   - Have a licensed veterinarian review and approve (`is_unvalidated_example = False`) the temperature thresholds (`daftar.temp.threshold`) and alert rules (`daftar.alert.rule.config`) for your target breeds and climate zone.
