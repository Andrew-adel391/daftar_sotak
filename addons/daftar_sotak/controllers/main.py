import base64
import logging
from urllib.parse import urlencode

from werkzeug.exceptions import Forbidden, NotFound

from odoo import fields, http
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)


def _parse_optional_int(raw_val):
    if raw_val is None:
        return None
    s = str(raw_val).strip()
    if s == "":
        return None
    return int(s)


def _parse_optional_float(raw_val):
    if raw_val is None:
        return None
    s = str(raw_val).strip().replace(",", ".")
    if s == "":
        return None
    return float(s)


def _safe_redirect_path(target, default="/daftar/dashboard"):
    if target and isinstance(target, str) and target.startswith("/daftar"):
        return target
    return default


def _authenticate_session(login, password):
    """Authenticate credentials against Odoo 19 session API cleanly."""
    credential = {"login": login, "password": password, "type": "password"}
    try:
        return request.session.authenticate(request.env, credential)
    except TypeError:
        return request.session.authenticate(request.db, credential)


class DaftarSotakController(http.Controller):
    """Mobile-first Arabic RTL web UI for Daftar Sotak (دفتر بصوتك)."""

    def _base_context(self, active_tab="dashboard"):
        is_logged_in = bool(request.session.uid)
        user = request.env.user if is_logged_in else None
        is_vet_or_admin = bool(
            is_logged_in
            and (
                user.has_group("daftar_sotak.group_daftar_vet")
                or user.has_group("daftar_sotak.group_daftar_admin")
            )
        )
        is_farmer_or_admin = bool(
            is_logged_in
            and (
                user.has_group("daftar_sotak.group_daftar_farmer")
                or user.has_group("daftar_sotak.group_daftar_admin")
            )
        )
        open_alerts_count = 0
        has_demo_data = False
        if is_logged_in:
            open_alerts_count = request.env["daftar.alert"].search_count(
                [("state", "in", ["open", "acknowledged"])]
            )
            has_demo_data = bool(
                request.env["daftar.farm"].search_count([("is_demo_data", "=", True)])
            )
        return {
            "active_tab": active_tab,
            "is_logged_in": is_logged_in,
            "current_user": user,
            "is_vet_or_admin": is_vet_or_admin,
            "is_farmer_or_admin": is_farmer_or_admin,
            "open_alerts_count": open_alerts_count,
            "has_demo_data": has_demo_data,
        }

    # ------------------------------------------------------------------
    # Auth & Entry Routes
    # ------------------------------------------------------------------
    @http.route("/daftar", type="http", auth="public", website=False)
    def daftar_root(self, **kw):
        if request.session.uid:
            return request.redirect("/daftar/dashboard")
        return request.redirect("/daftar/login")

    @http.route("/daftar/login", type="http", auth="public", methods=["GET", "POST"], csrf=True)
    def daftar_login(self, login="", password="", redirect="/daftar/dashboard", **kw):
        if request.httprequest.method == "GET" and request.session.uid:
            return request.redirect(_safe_redirect_path(redirect))

        error_msg = ""
        if request.httprequest.method == "POST":
            login_clean = (login or "").strip()
            if not login_clean or not password:
                error_msg = "يرجى إدخال اسم المستخدم وكلمة المرور."
            else:
                try:
                    _authenticate_session(login_clean, password)
                    return request.redirect(_safe_redirect_path(redirect))
                except AccessDenied:
                    error_msg = "بيانات الدخول غير صحيحة. تأكد من اسم المستخدم وكلمة المرور."
                except Exception as exc:  # noqa: BLE001
                    _logger.warning("Daftar login error: %s", exc)
                    error_msg = "تعذر تسجيل الدخول حالياً. حاول مرة أخرى."

        return request.render(
            "daftar_sotak.page_login",
            {
                "login": login,
                "redirect": _safe_redirect_path(redirect),
                "error_msg": error_msg,
            },
        )

    @http.route("/daftar/logout", type="http", auth="user", methods=["GET", "POST"], csrf=False)
    def daftar_logout(self, **kw):
        request.session.logout(keep_db=True)
        return request.redirect("/daftar/login")

    # ------------------------------------------------------------------
    # Dashboard (/daftar/dashboard)
    # ------------------------------------------------------------------
    @http.route("/daftar/dashboard", type="http", auth="user", methods=["GET"])
    def daftar_dashboard(self, saved_log=None, alerts_count=None, msg=None, **kw):
        ctx = self._base_context("dashboard")

        farms = request.env["daftar.farm"].search([])
        flocks = request.env["daftar.flock"].search([("state", "=", "active")], order="start_date desc, id desc")
        pending_logs = request.env["daftar.daily.log"].search(
            [("state", "in", ["pending_review", "draft"])],
            order="create_date desc, id desc",
            limit=10,
        )
        recent_logs = request.env["daftar.daily.log"].search(
            [("state", "=", "confirmed")],
            order="entry_date desc, id desc",
            limit=10,
        )
        recent_alerts = request.env["daftar.alert"].search(
            [("state", "in", ["open", "acknowledged"])],
            order="create_date desc, id desc",
            limit=8,
        )

        today = fields.Date.context_today(request.env.user)
        today_logged_flock_ids = set(
            request.env["daftar.daily.log"]
            .search([("entry_date", "=", today), ("state", "=", "confirmed")])
            .mapped("flock_id")
            .ids
        )

        total_live_birds = sum(flocks.mapped("current_bird_count"))
        total_mortality = sum(flocks.mapped("total_confirmed_mortality"))
        critical_alerts_count = request.env["daftar.alert"].search_count(
            [("state", "in", ["open", "acknowledged"]), ("severity", "=", "critical")]
        )

        banner_msg = msg or ""
        if saved_log and not banner_msg:
            if alerts_count and str(alerts_count).isdigit() and int(alerts_count) > 0:
                banner_msg = f"تم حفظ وتأكيد السجل اليومي بنجاح، وتم رصد {int(alerts_count)} تنبيه يحتاج للمراجعة."
            else:
                banner_msg = "تم حفظ وتأكيد السجل اليومي بنجاح."

        ctx.update(
            {
                "farms": farms,
                "flocks": flocks,
                "today": today,
                "today_logged_flock_ids": today_logged_flock_ids,
                "pending_logs": pending_logs,
                "recent_logs": recent_logs,
                "recent_alerts": recent_alerts,
                "total_live_birds": total_live_birds,
                "total_mortality": total_mortality,
                "critical_alerts_count": critical_alerts_count,
                "banner_msg": banner_msg,
            }
        )
        return request.render("daftar_sotak.page_dashboard", ctx)

    # ------------------------------------------------------------------
    # Voice Entry (/daftar/voice-entry & /daftar/voice-entry/submit)
    # ------------------------------------------------------------------
    @http.route("/daftar/voice-entry", type="http", auth="user", methods=["GET"])
    def daftar_voice_entry(self, flock_id=None, error=None, **kw):
        ctx = self._base_context("voice")
        flocks = request.env["daftar.flock"].search([("state", "=", "active")], order="id asc")
        if not flocks:
            flocks = request.env["daftar.flock"].search([], order="id asc")
        selected_flock_id = int(flock_id) if (flock_id and str(flock_id).isdigit()) else (flocks[0].id if flocks else 0)
        today = fields.Date.to_string(fields.Date.context_today(request.env.user))
        ctx.update(
            {
                "flocks": flocks,
                "selected_flock_id": selected_flock_id,
                "today": today,
                "error_msg": error or "",
            }
        )
        return request.render("daftar_sotak.page_voice_entry", ctx)

    @http.route("/daftar/voice-entry/submit", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_voice_entry_submit(self, **post):
        mode = (post.get("entry_mode") or "voice").strip()
        flock_id = post.get("flock_id")
        entry_date = post.get("entry_date") or fields.Date.to_string(fields.Date.context_today(request.env.user))
        transcript_text = (post.get("transcript_text") or "").strip()

        DailyLog = request.env["daftar.daily.log"]

        try:
            if mode == "manual_blank":
                # Create a blank pending_review log directly for manual entry without audio
                Flock = request.env["daftar.flock"]
                target_flock = Flock.browse(int(flock_id)).exists() if (flock_id and str(flock_id).isdigit()) else Flock.search([("state", "=", "active")], limit=1)
                if not target_flock:
                    raise UserError("لا توجد دورة نشطة متاحة لحسابك.")
                log = DailyLog.create(
                    {
                        "flock_id": target_flock.id,
                        "entry_date": entry_date,
                        "state": "pending_review",
                        "entry_source": "manual",
                        "extraction_status": "manual_only",
                    }
                )
            else:
                audio_file = request.httprequest.files.get("audio_file")
                audio_bytes = audio_file.read() if audio_file else None
                audio_filename = (audio_file.filename if audio_file and audio_file.filename else "voice_note.webm")
                audio_mimetype = (audio_file.mimetype if audio_file and audio_file.mimetype else "audio/webm")

                if not audio_bytes and not transcript_text:
                    q = urlencode({"error": "يرجى تسجيل صوت أو رفع ملف صوتي أو كتابة ملاحظة أولاً."})
                    return request.redirect(f"/daftar/voice-entry?{q}")

                log = DailyLog.create_from_voice_submission(
                    flock_id=flock_id if (flock_id and str(flock_id).isdigit()) else False,
                    entry_date=entry_date,
                    audio_bytes=audio_bytes,
                    audio_filename=audio_filename,
                    audio_mimetype=audio_mimetype,
                    transcript_text=transcript_text or None,
                )
        except (AccessError, UserError, ValidationError) as exc:
            q = urlencode({"error": str(exc)})
            return request.redirect(f"/daftar/voice-entry?{q}")

        return request.redirect(f"/daftar/entries/{log.id}/review")

    # ------------------------------------------------------------------
    # Review & Confirm (/daftar/entries/<id>/review & /confirm)
    # ------------------------------------------------------------------
    @http.route("/daftar/entries/<int:log_id>/review", type="http", auth="user", methods=["GET"])
    def daftar_entry_review(self, log_id, error=None, **kw):
        log = request.env["daftar.daily.log"].search([("id", "=", log_id)], limit=1)
        if not log:
            raise NotFound("السجل غير موجود أو ليس لديك صلاحية للوصول إليه.")

        ctx = self._base_context("voice")
        flocks = request.env["daftar.flock"].search([("state", "=", "active")], order="id asc")
        if log.flock_id and log.flock_id not in flocks:
            flocks = flocks | log.flock_id

        missing_fields = log.get_missing_fields_list()
        followups = [q.strip() for q in (log.followup_questions_ar or "").splitlines() if q.strip()]

        ctx.update(
            {
                "log": log,
                "flocks": flocks,
                "missing_fields": missing_fields,
                "followups": followups,
                "error_msg": error or "",
            }
        )
        return request.render("daftar_sotak.page_entry_review", ctx)

    @http.route("/daftar/entries/<int:log_id>/confirm", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_entry_confirm(self, log_id, **post):
        log = request.env["daftar.daily.log"].search([("id", "=", log_id)], limit=1)
        if not log:
            raise NotFound("السجل غير موجود أو ليس لديك صلاحية للوصول إليه.")

        try:
            mortality = _parse_optional_int(post.get("mortality"))
            feed_qty = _parse_optional_float(post.get("feed_qty"))
            water_liters = _parse_optional_float(post.get("water_liters"))
            temperature_c = _parse_optional_float(post.get("temperature_c"))
        except ValueError:
            q = urlencode({"error": "يرجى التأكد من إدخال أرقام صحيحة في الحقول الرقمية."})
            return request.redirect(f"/daftar/entries/{log.id}/review?{q}")

        feed_unit = (post.get("feed_unit") or "kg").strip()
        if feed_unit not in ("kg", "bag", "ton"):
            feed_unit = "kg"

        flock_id_raw = post.get("flock_id")
        entry_date = (post.get("entry_date") or "").strip() or fields.Date.to_string(log.entry_date)
        notes = (post.get("notes") or "").strip()
        edit_reason = (post.get("edit_reason") or "").strip()

        vals = {
            "entry_date": entry_date,
            "mortality": mortality if mortality is not None else 0,
            "mortality_provided": mortality is not None,
            "feed_qty": feed_qty if feed_qty is not None else 0.0,
            "feed_provided": feed_qty is not None,
            "feed_unit": feed_unit,
            "water_liters": water_liters if water_liters is not None else 0.0,
            "water_provided": water_liters is not None,
            "temperature_c": temperature_c if temperature_c is not None else 0.0,
            "temperature_provided": temperature_c is not None,
            "notes": notes,
        }
        if flock_id_raw and str(flock_id_raw).isdigit():
            target_flock = request.env["daftar.flock"].search([("id", "=", int(flock_id_raw))], limit=1)
            if target_flock:
                vals["flock_id"] = target_flock.id

        try:
            if log.state == "confirmed":
                if not edit_reason:
                    raise UserError("هذا السجل مؤكد مسبقاً؛ يرجى كتابة سبب التعديل لحفظ التعديلات في سجل التدقيق.")
                log.with_context(daftar_edit_reason=edit_reason).write(vals)
            else:
                log.write(vals)
                log.action_confirm()
        except (AccessError, UserError, ValidationError) as exc:
            q = urlencode({"error": str(exc)})
            return request.redirect(f"/daftar/entries/{log.id}/review?{q}")

        alerts_count = request.env["daftar.alert"].search_count(
            [("daily_log_id", "=", log.id), ("state", "in", ["open", "acknowledged"])]
        )
        return request.redirect(f"/daftar/dashboard?saved_log={log.id}&alerts_count={alerts_count}")

    # ------------------------------------------------------------------
    # Alerts Center (/daftar/alerts)
    # ------------------------------------------------------------------
    @http.route("/daftar/alerts", type="http", auth="user", methods=["GET"])
    def daftar_alerts(self, state="active", severity="all", msg=None, **kw):
        ctx = self._base_context("alerts")
        domain = []
        if state == "active":
            domain.append(("state", "in", ["open", "acknowledged"]))
        elif state in ("open", "acknowledged", "resolved"):
            domain.append(("state", "=", state))

        if severity in ("critical", "warning", "info"):
            domain.append(("severity", "=", severity))

        alerts = request.env["daftar.alert"].search(domain, order="create_date desc, id desc", limit=100)
        ctx.update(
            {
                "alerts": alerts,
                "filter_state": state,
                "filter_severity": severity,
                "banner_msg": msg or "",
            }
        )
        return request.render("daftar_sotak.page_alerts", ctx)

    @http.route("/daftar/alerts/<int:alert_id>/ack", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_alert_ack(self, alert_id, **post):
        alert = request.env["daftar.alert"].search([("id", "=", alert_id)], limit=1)
        if not alert:
            raise NotFound("التنبيه غير موجود.")
        try:
            alert.action_acknowledge()
            q = urlencode({"msg": "تم تحديث حالة التنبيه إلى: تم الاطلاع."})
        except AccessError:
            raise Forbidden("هذه العملية متاحة للطبيب البيطري أو مدير النظام فقط.")
        return request.redirect(f"/daftar/alerts?{q}")

    @http.route("/daftar/alerts/<int:alert_id>/resolve", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_alert_resolve(self, alert_id, **post):
        alert = request.env["daftar.alert"].search([("id", "=", alert_id)], limit=1)
        if not alert:
            raise NotFound("التنبيه غير موجود.")
        try:
            alert.action_resolve()
            q = urlencode({"msg": "تم إغلاق التنبيه بنجاح."})
        except AccessError:
            raise Forbidden("هذه العملية متاحة للطبيب البيطري أو مدير النظام فقط.")
        return request.redirect(f"/daftar/alerts?{q}")

    # ------------------------------------------------------------------
    # Access-Checked Audio Playback (/daftar/audio/<attachment_id>)
    # ------------------------------------------------------------------
    @http.route("/daftar/audio/<int:attachment_id>", type="http", auth="user", methods=["GET"])
    def daftar_audio_stream(self, attachment_id, **kw):
        # Strictly verify the user can read the owning daily log via ORM ir.rule (NO sudo bypass!)
        log = request.env["daftar.daily.log"].search(
            [("audio_attachment_id", "=", attachment_id)],
            limit=1,
        )
        if not log:
            raise NotFound("الملف الصوتي غير موجود أو غير مصرح لك بالوصول إليه.")

        attachment = log.audio_attachment_id.sudo()
        raw_bytes = base64.b64decode(attachment.datas or b"")
        mimetype = attachment.mimetype or "audio/webm"
        headers = [
            ("Content-Type", mimetype),
            ("Content-Length", str(len(raw_bytes))),
            ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "private, max-age=300"),
        ]
        return request.make_response(raw_bytes, headers=headers)

    # ------------------------------------------------------------------
    # Helper: Vet / Admin Guard
    # ------------------------------------------------------------------
    def _require_vet_or_admin(self):
        user = request.env.user
        if not (
            user.has_group("daftar_sotak.group_daftar_vet")
            or user.has_group("daftar_sotak.group_daftar_admin")
        ):
            raise Forbidden("هذه الصفحة متاحة للطبيب البيطري أو مدير النظام فقط.")

    # ------------------------------------------------------------------
    # Vet Pre-Visit Brief (/daftar/vet-brief) — Vet & Admin ONLY
    # ------------------------------------------------------------------
    @http.route("/daftar/vet-brief", type="http", auth="user", methods=["GET"])
    def daftar_vet_brief_index(self, msg=None, **kw):
        self._require_vet_or_admin()
        ctx = self._base_context("vet_brief")
        flocks = request.env["daftar.flock"].search(
            [("state", "=", "active")], order="start_date desc, id desc"
        )
        if not flocks:
            flocks = request.env["daftar.flock"].search([], order="start_date desc, id desc", limit=20)
        recent_briefs = request.env["daftar.vet.brief"].search([], order="generated_at desc, id desc", limit=15)

        alert_counts = {}
        for fl in flocks:
            alert_counts[fl.id] = request.env["daftar.alert"].search_count(
                [("flock_id", "=", fl.id), ("state", "in", ["open", "acknowledged"])]
            )

        ctx.update(
            {
                "flocks": flocks,
                "recent_briefs": recent_briefs,
                "alert_counts": alert_counts,
                "banner_msg": msg or "",
            }
        )
        return request.render("daftar_sotak.page_vet_brief_index", ctx)

    @http.route("/daftar/vet-brief/flock/<int:flock_id>", type="http", auth="user", methods=["GET"])
    def daftar_vet_brief_detail(self, flock_id, window=7, refresh=None, msg=None, **kw):
        self._require_vet_or_admin()
        flock = request.env["daftar.flock"].search([("id", "=", flock_id)], limit=1)
        if not flock:
            raise NotFound("الدورة غير موجودة أو غير مصرح لك بالوصول إليها.")

        try:
            window_days = max(1, min(90, int(window)))
        except (TypeError, ValueError):
            window_days = 7

        Brief = request.env["daftar.vet.brief"]
        brief = Brief.search(
            [("flock_id", "=", flock.id), ("window_days", "=", window_days)],
            order="generated_at desc, id desc",
            limit=1,
        )
        if not brief or str(refresh) == "1":
            brief = Brief.generate_for_flock(flock.id, window_days=window_days)

        payload = brief.get_parsed_metrics()
        ctx = self._base_context("vet_brief")
        ctx.update(
            {
                "flock": flock,
                "brief": brief,
                "payload": payload,
                "kpis": payload.get("kpis", {}),
                "flock_meta": payload.get("flock", {}),
                "trends": payload.get("trends", {}),
                "daily_series": payload.get("daily_series", []),
                "audio_items": payload.get("audio_items", []),
                "window_days": window_days,
                "banner_msg": msg or "",
            }
        )
        return request.render("daftar_sotak.page_vet_brief_detail", ctx)

    @http.route("/daftar/vet-brief/flock/<int:flock_id>/generate", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_vet_brief_generate(self, flock_id, window_days=7, **post):
        self._require_vet_or_admin()
        flock = request.env["daftar.flock"].search([("id", "=", flock_id)], limit=1)
        if not flock:
            raise NotFound("الدورة غير موجودة أو غير مصرح لك بالوصول إليها.")
        try:
            win = max(1, min(90, int(window_days)))
        except (TypeError, ValueError):
            win = 7
        request.env["daftar.vet.brief"].generate_for_flock(flock.id, window_days=win)
        q = urlencode({"window": win, "msg": "تم تحديث ملخص ما قبل الزيارة بأحدث أرقام قاعدة البيانات."})
        return request.redirect(f"/daftar/vet-brief/flock/{flock.id}?{q}")

    # ------------------------------------------------------------------
    # Grounded Knowledge Base Q&A (/daftar/kb)
    # ------------------------------------------------------------------
    def _render_kb_page(self, qa_result=None, question="", selected_farm_id=0, banner_msg="", error_msg=""):
        ctx = self._base_context("kb")
        farms = request.env["daftar.farm"].search([], order="name asc")
        docs = request.env["daftar.kb.document"].search([], order="create_date desc, id desc", limit=50)
        recent_queries = request.env["daftar.kb.query.log"].search(
            [("user_id", "=", request.env.user.id)],
            order="create_date desc, id desc",
            limit=10,
        )
        ctx.update(
            {
                "farms": farms,
                "docs": docs,
                "recent_queries": recent_queries,
                "qa_result": qa_result,
                "question": question,
                "selected_farm_id": selected_farm_id,
                "banner_msg": banner_msg,
                "error_msg": error_msg,
            }
        )
        return request.render("daftar_sotak.page_kb", ctx)

    @http.route("/daftar/kb", type="http", auth="user", methods=["GET"])
    def daftar_kb_page(self, msg=None, error=None, **kw):
        return self._render_kb_page(banner_msg=msg or "", error_msg=error or "")

    @http.route("/daftar/kb/ask", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_kb_ask(self, **post):
        question = (post.get("question") or "").strip()
        farm_raw = (post.get("farm_id") or "").strip()
        farm_id = int(farm_raw) if farm_raw.isdigit() else 0

        if not question:
            return self._render_kb_page(
                selected_farm_id=farm_id,
                error_msg="يرجى كتابة سؤالك أولاً.",
            )

        try:
            result = request.env["daftar.kb.document"].ask_knowledge_base(
                question=question,
                farm_id=farm_id or None,
            )
            return self._render_kb_page(
                qa_result=result,
                question=question,
                selected_farm_id=farm_id,
            )
        except (AccessError, UserError, ValidationError) as exc:
            return self._render_kb_page(
                question=question,
                selected_farm_id=farm_id,
                error_msg=str(exc),
            )

    @http.route("/daftar/kb/upload", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_kb_upload(self, **post):
        self._require_vet_or_admin()
        title = (post.get("title") or "").strip()
        doc_type = (post.get("doc_type") or "sop").strip()
        scope = (post.get("scope") or "farm_specific").strip()
        farm_raw = (post.get("farm_id") or "").strip()
        raw_text = (post.get("raw_text_content") or "").strip()
        is_vet_approved = bool(post.get("is_vet_approved"))

        if not title:
            q = urlencode({"error": "يرجى إدخال عنوان المستند."})
            return request.redirect(f"/daftar/kb?{q}")

        upload_file = request.httprequest.files.get("kb_file")
        file_bytes = upload_file.read() if upload_file else b""
        if not file_bytes and not raw_text:
            q = urlencode({"error": "يرجى رفع ملف (PDF/DOCX/TXT) أو إدخال نص المستند."})
            return request.redirect(f"/daftar/kb?{q}")

        vals = {
            "title": title,
            "doc_type": doc_type,
            "scope": scope if scope in ("global", "farm_specific") else "farm_specific",
            "farm_id": int(farm_raw) if (scope == "farm_specific" and farm_raw.isdigit()) else False,
            "raw_text_content": raw_text or False,
        }
        try:
            doc = request.env["daftar.kb.document"].create(vals)
            if file_bytes:
                att = request.env["ir.attachment"].create(
                    {
                        "name": upload_file.filename or "kb_document.txt",
                        "type": "binary",
                        "datas": base64.b64encode(file_bytes),
                        "mimetype": upload_file.mimetype or "application/octet-stream",
                        "res_model": "daftar.kb.document",
                        "res_id": doc.id,
                    }
                )
                doc.write({"file_attachment_id": att.id})
            if is_vet_approved:
                doc.action_vet_approve_document()
            doc.action_index_document()
            q = urlencode({"msg": f"تم رفع وفهرسة المستند «{doc.title}» ({doc.page_count} صفحة)."})
            return request.redirect(f"/daftar/kb?{q}")
        except (AccessError, UserError, ValidationError) as exc:
            q = urlencode({"error": str(exc)})
            return request.redirect(f"/daftar/kb?{q}")

    @http.route("/daftar/kb/<int:doc_id>/approve", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_kb_approve(self, doc_id, **post):
        self._require_vet_or_admin()
        doc = request.env["daftar.kb.document"].search([("id", "=", doc_id)], limit=1)
        if not doc:
            raise NotFound("المستند غير موجود.")
        doc.action_vet_approve_document()
        q = urlencode({"msg": f"تم اعتماد المستند بيطرياً: {doc.title}"})
        return request.redirect(f"/daftar/kb?{q}")

    @http.route("/daftar/kb/<int:doc_id>/reindex", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_kb_reindex(self, doc_id, **post):
        self._require_vet_or_admin()
        doc = request.env["daftar.kb.document"].search([("id", "=", doc_id)], limit=1)
        if not doc:
            raise NotFound("المستند غير موجود.")
        doc.action_index_document()
        q = urlencode({"msg": f"تمت إعادة فهرسة المستند: {doc.title}"})
        return request.redirect(f"/daftar/kb?{q}")
    # ------------------------------------------------------------------
    # Part 2B: Farms Directory & House Setup (/daftar/farms)
    # ------------------------------------------------------------------
    @http.route("/daftar/farms", type="http", auth="user", methods=["GET"])
    def daftar_farms(self, msg=None, error=None, **kw):
        ctx = self._base_context("farms")
        farms = request.env["daftar.farm"].search([], order="name asc, id asc")
        all_flocks = request.env["daftar.flock"].search([], order="state asc, start_date desc, id desc")

        farm_cards = []
        for farm in farms:
            houses_data = []
            for house in farm.house_ids.sorted(key=lambda h: (h.name or "", h.id)):
                house_flocks = all_flocks.filtered(lambda f: f.house_id.id == house.id)
                active_flock = house.active_flock_id
                open_alerts = 0
                if active_flock:
                    open_alerts = request.env["daftar.alert"].search_count(
                        [("flock_id", "=", active_flock.id), ("state", "in", ["open", "acknowledged"])]
                    )
                houses_data.append(
                    {
                        "house": house,
                        "active_flock": active_flock,
                        "flocks": house_flocks,
                        "open_alerts": open_alerts,
                    }
                )
            farm_flocks = all_flocks.filtered(lambda f: f.farm_id.id == farm.id and f.state == "active")
            farm_cards.append(
                {
                    "farm": farm,
                    "houses": houses_data,
                    "active_flock_count": len(farm_flocks),
                    "live_birds": sum(farm_flocks.mapped("current_bird_count")),
                }
            )

        ctx.update(
            {
                "farms": farms,
                "farm_cards": farm_cards,
                "banner_msg": msg or "",
                "error_msg": error or "",
            }
        )
        return request.render("daftar_sotak.page_farms", ctx)

    @http.route("/daftar/farms/create-house", type="http", auth="user", methods=["POST"], csrf=True)
    def daftar_create_house(self, **post):
        user = request.env.user
        if not (
            user.has_group("daftar_sotak.group_daftar_farmer")
            or user.has_group("daftar_sotak.group_daftar_admin")
        ):
            raise Forbidden("إضافة العنابر متاحة لصاحب المزرعة أو مدير النظام فقط.")

        farm_id_raw = (post.get("farm_id") or "").strip()
        name = (post.get("name") or "").strip()
        spoken_aliases = (post.get("spoken_aliases") or "").strip()
        capacity_raw = (post.get("capacity") or "").strip()

        if not farm_id_raw.isdigit() or not name:
            q = urlencode({"error": "يرجى اختيار المزرعة وإدخال اسم العنبر."})
            return request.redirect(f"/daftar/farms?{q}")

        farm = request.env["daftar.farm"].search([("id", "=", int(farm_id_raw))], limit=1)
        if not farm:
            raise NotFound("المزرعة غير موجودة أو غير مصرح لك بالوصول إليها.")

        try:
            capacity = int(capacity_raw) if capacity_raw else 0
        except ValueError:
            q = urlencode({"error": "سعة العنبر يجب أن تكون رقماً صحيحاً."})
            return request.redirect(f"/daftar/farms?{q}")

        try:
            house = request.env["daftar.house"].create(
                {
                    "farm_id": farm.id,
                    "name": name,
                    "capacity": capacity,
                    "spoken_aliases": spoken_aliases or False,
                }
            )
            q = urlencode({"msg": f"تم إضافة العنبر «{house.name}» في {farm.name} بنجاح."})
            return request.redirect(f"/daftar/farms?{q}")
        except (AccessError, UserError, ValidationError) as exc:
            q = urlencode({"error": str(exc)})
            return request.redirect(f"/daftar/farms?{q}")

    # ------------------------------------------------------------------
    # Part 2B: Flock Detail Page (/daftar/flocks/<int:flock_id>)
    # ------------------------------------------------------------------
    @http.route("/daftar/flocks/<int:flock_id>", type="http", auth="user", methods=["GET"])
    def daftar_flock_detail(self, flock_id, **kw):
        flock = request.env["daftar.flock"].search([("id", "=", flock_id)], limit=1)
        if not flock:
            raise NotFound("الدورة غير موجودة أو غير مصرح لك بالوصول إليها.")

        ctx = self._base_context("farms")
        logs = request.env["daftar.daily.log"].search(
            [("flock_id", "=", flock.id)],
            order="entry_date desc, id desc",
            limit=60,
        )
        confirmed_logs = logs.filtered(lambda l: l.state == "confirmed")
        pending_logs = logs.filtered(lambda l: l.state in ("draft", "pending_review"))
        alerts = request.env["daftar.alert"].search(
            [("flock_id", "=", flock.id)],
            order="create_date desc, id desc",
            limit=30,
        )
        active_alerts = alerts.filtered(lambda a: a.state in ("open", "acknowledged"))
        audit_records = request.env["daftar.daily.log.audit"].search(
            [("log_id.flock_id", "=", flock.id)],
            order="changed_at desc, id desc",
            limit=25,
        )

        cum_mortality_pct = (
            round((flock.total_confirmed_mortality / flock.initial_bird_count) * 100.0, 2)
            if flock.initial_bird_count
            else 0.0
        )

        ctx.update(
            {
                "flock": flock,
                "logs": logs,
                "confirmed_logs": confirmed_logs,
                "pending_logs": pending_logs,
                "alerts": alerts,
                "active_alerts": active_alerts,
                "audit_records": audit_records,
                "cum_mortality_pct": cum_mortality_pct,
            }
        )
        return request.render("daftar_sotak.page_flock_detail", ctx)

    # ------------------------------------------------------------------
    # Part 2B: Public Info Pages (/daftar/about, /how-it-works, /contact)
    # ------------------------------------------------------------------
    @http.route("/daftar/about", type="http", auth="public", methods=["GET"])
    def daftar_about(self, **kw):
        ctx = self._base_context("about")
        return request.render("daftar_sotak.page_about", ctx)

    @http.route("/daftar/how-it-works", type="http", auth="public", methods=["GET"])
    def daftar_how_it_works(self, **kw):
        ctx = self._base_context("how_it_works")
        return request.render("daftar_sotak.page_how_it_works", ctx)

    @http.route("/daftar/contact", type="http", auth="public", methods=["GET", "POST"], csrf=True)
    def daftar_contact(self, **post):
        ctx = self._base_context("contact")
        success_msg = ""
        error_msg = ""
        form_vals = {
            "sender_name": (post.get("sender_name") or "").strip(),
            "sender_role": (post.get("sender_role") or "farmer").strip(),
            "contact_info": (post.get("contact_info") or "").strip(),
            "message": (post.get("message") or "").strip(),
        }
        if request.httprequest.method == "POST":
            if not form_vals["sender_name"] or not form_vals["contact_info"] or not form_vals["message"]:
                error_msg = "يرجى استكمال الاسم ووسيلة التواصل ونص الرسالة."
            else:
                _logger.info(
                    "Daftar Sotak contact inquiry received (role=%s, message_len=%s)",
                    form_vals["sender_role"],
                    len(form_vals["message"]),
                )
                success_msg = "تم استلام رسالتك بنجاح. سيتواصل معك فريق دفتر بصوتك في أقرب وقت."
                form_vals = {
                    "sender_name": "",
                    "sender_role": "farmer",
                    "contact_info": "",
                    "message": "",
                }

        ctx.update(
            {
                "form_vals": form_vals,
                "success_msg": success_msg,
                "error_msg": error_msg,
            }
        )
        return request.render("daftar_sotak.page_contact", ctx)
