import base64
import json

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from ..services.voice_extractor import (
    extract_daily_log_from_audio,
    match_house_from_mention,
)


AUDITED_LOG_FIELDS = (
    "flock_id",
    "entry_date",
    "state",
    "mortality",
    "mortality_provided",
    "feed_qty",
    "feed_provided",
    "feed_unit",
    "water_liters",
    "water_provided",
    "temperature_c",
    "temperature_provided",
    "notes",
)


class DaftarDailyLog(models.Model):
    _name = "daftar.daily.log"
    _description = "Daily Poultry House Log (سجل يومي للعنبر)"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "entry_date desc, id desc"

    name = fields.Char(
        string="Reference / المرجع",
        compute="_compute_name",
        store=True,
    )
    flock_id = fields.Many2one(
        "daftar.flock",
        string="Flock / الدورة",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    house_id = fields.Many2one(
        "daftar.house",
        string="House / العنبر",
        related="flock_id.house_id",
        store=True,
        readonly=True,
        index=True,
    )
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        related="flock_id.farm_id",
        store=True,
        readonly=True,
        index=True,
    )
    entry_date = fields.Date(
        string="Entry Date / تاريخ اليوم",
        required=True,
        default=fields.Date.context_today,
        index=True,
        tracking=True,
    )
    flock_age_days = fields.Integer(
        string="Flock Age (Days) / عمر القطيع (يوم)",
        compute="_compute_flock_age_days",
        store=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draft / مسودة"),
            ("pending_review", "Pending Farmer Review / بانتظار مراجعة المربي"),
            ("confirmed", "Confirmed / مؤكد"),
            ("cancelled", "Cancelled / ملغى"),
        ],
        string="Status / الحالة",
        default="draft",
        required=True,
        index=True,
        tracking=True,
    )
    entry_source = fields.Selection(
        [
            ("voice", "Voice Entry / إدخال صوتي"),
            ("manual", "Manual Entry / إدخال يدوي"),
            ("voice_fallback_manual", "Voice Saved + Manual Entry / صوت محفوظ مع إدخال يدوي"),
        ],
        string="Source / المصدر",
        default="manual",
        required=True,
    )

    # Numeric metrics paired with explicit *_provided flags so missing/unclear values
    # are NEVER confused with explicit zero values.
    mortality = fields.Integer(string="Mortality / النافق", default=0, tracking=True)
    mortality_provided = fields.Boolean(string="Mortality Provided", default=False)

    feed_qty = fields.Float(string="Feed Quantity / كمية العلف", default=0.0, tracking=True)
    feed_provided = fields.Boolean(string="Feed Provided", default=False)
    feed_unit = fields.Selection(
        [
            ("kg", "Kilogram / كجم"),
            ("bag", "Bag / شيكارة"),
            ("ton", "Ton / طن"),
        ],
        string="Feed Unit / وحدة العلف",
        default="kg",
        tracking=True,
    )
    feed_kg_normalized = fields.Float(
        string="Feed (kg) / العلف بالكيلوجرام",
        compute="_compute_feed_kg_normalized",
        store=True,
    )

    water_liters = fields.Float(string="Water (Liters) / المياه (لتر)", default=0.0, tracking=True)
    water_provided = fields.Boolean(string="Water Provided", default=False)

    temperature_c = fields.Float(string="Temperature (°C) / الحرارة (°م)", default=0.0, tracking=True)
    temperature_provided = fields.Boolean(string="Temperature Provided", default=False)

    notes = fields.Text(string="Notes / ملاحظات")

    # Confirmation & audit metadata
    confirmed_by = fields.Many2one("res.users", string="Confirmed By / تأكيد بواسطة", readonly=True)
    confirmed_at = fields.Datetime(string="Confirmed At / وقت التأكيد", readonly=True)
    last_edit_reason = fields.Char(
        string="Last Edit Reason / سبب آخر تعديل",
        help="Required whenever modifying a confirmed daily log.",
    )
    audit_ids = fields.One2many(
        "daftar.daily.log.audit",
        "log_id",
        string="Audit Trail / سجل التدقيق",
        readonly=True,
    )

    # Voice recording & AI extraction artifacts
    audio_attachment_id = fields.Many2one(
        "ir.attachment",
        string="Audio Recording / التسجيل الصوتي",
        ondelete="set null",
    )
    transcript_ar = fields.Text(string="Arabic Transcript / النص المفرغ")
    extraction_raw_json = fields.Text(string="Raw Extraction JSON")
    missing_fields_json = fields.Text(string="Missing Fields JSON")
    followup_questions_ar = fields.Text(string="Follow-up Questions / أسئلة استيضاحية")
    extraction_status = fields.Selection(
        [
            ("manual_only", "Manual Only / يدوي فقط"),
            ("pending", "Pending Extraction / قيد الاستخراج"),
            ("success", "Extracted / تم الاستخراج"),
            ("failed", "API Failed (Manual Fallback) / فشل الاستخراج"),
        ],
        string="Extraction Status / حالة الاستخراج",
        default="manual_only",
        required=True,
    )
    extraction_error = fields.Text(string="Extraction Error")
    alert_ids = fields.One2many("daftar.alert", "daily_log_id", string="Triggered Alerts / التنبيهات")
    is_demo_data = fields.Boolean(string="Synthetic Demo Data / بيانات تجريبية", default=False)

    @api.depends("flock_id.name", "entry_date")
    def _compute_name(self):
        for rec in self:
            flock_name = rec.flock_id.name or _("Flock")
            date_str = fields.Date.to_string(rec.entry_date) if rec.entry_date else ""
            rec.name = f"{flock_name} - {date_str}"

    @api.depends("flock_id.start_date", "entry_date")
    def _compute_flock_age_days(self):
        for rec in self:
            if rec.flock_id and rec.entry_date:
                rec.flock_age_days = rec.flock_id.get_age_days_on(rec.entry_date)
            else:
                rec.flock_age_days = 0

    @api.depends("feed_qty", "feed_provided", "feed_unit", "farm_id.bag_weight_kg")
    def _compute_feed_kg_normalized(self):
        for rec in self:
            if not rec.feed_provided:
                rec.feed_kg_normalized = 0.0
                continue
            unit = rec.feed_unit or "kg"
            if unit == "bag":
                bag_weight = rec.farm_id.bag_weight_kg or 50.0
                rec.feed_kg_normalized = rec.feed_qty * bag_weight
            elif unit == "ton":
                rec.feed_kg_normalized = rec.feed_qty * 1000.0
            else:
                rec.feed_kg_normalized = rec.feed_qty

    @api.constrains("feed_qty", "feed_provided", "water_liters", "water_provided")
    def _check_non_negative_consumables(self):
        for rec in self:
            if rec.feed_provided and rec.feed_qty < 0:
                raise ValidationError(_("Feed quantity cannot be negative. / كمية العلف لا يمكن أن تكون سالبة."))
            if rec.water_provided and rec.water_liters < 0:
                raise ValidationError(_("Water intake cannot be negative. / كمية المياه لا يمكن أن تكون سالبة."))

    @staticmethod
    def _prepare_provided_flags(vals):
        """Ensure *_provided booleans accurately distinguish explicit values (including 0) from omitted fields."""
        mapping = {
            "mortality": "mortality_provided",
            "feed_qty": "feed_provided",
            "water_liters": "water_provided",
            "temperature_c": "temperature_provided",
        }
        updated = dict(vals)
        for field_name, flag_name in mapping.items():
            if field_name in updated and flag_name not in updated:
                if updated[field_name] is None or updated[field_name] is False:
                    updated[field_name] = 0 if field_name == "mortality" else 0.0
                    updated[flag_name] = False
                else:
                    updated[flag_name] = True
            elif field_name in updated and (updated[field_name] is None or updated[field_name] is False):
                updated[field_name] = 0 if field_name == "mortality" else 0.0
                if not updated.get(flag_name):
                    updated[flag_name] = False
        return updated

    def _serialize_field_value(self, field_name):
        self.ensure_one()
        val = self[field_name]
        if isinstance(val, models.BaseModel):
            return val.id if val else False
        if hasattr(val, "isoformat"):
            return val.isoformat()
        return val

    def _snapshot_audited_values(self):
        self.ensure_one()
        return {f: self._serialize_field_value(f) for f in AUDITED_LOG_FIELDS}

    @api.model_create_multi
    def create(self, vals_list):
        prepared = [self._prepare_provided_flags(v) for v in vals_list]
        return super().create(prepared)

    def write(self, vals):
        prepared = self._prepare_provided_flags(vals)
        audited_keys = [k for k in prepared.keys() if k in AUDITED_LOG_FIELDS]

        confirmed_records = self.filtered(lambda r: r.state == "confirmed")
        snapshots = {}
        edit_reason = (
            prepared.get("last_edit_reason")
            or self.env.context.get("daftar_edit_reason")
            or ""
        ).strip()

        if confirmed_records and audited_keys:
            if not edit_reason:
                raise UserError(
                    _(
                        "Confirmed daily logs cannot be modified without an audit reason. "
                        "Provide 'last_edit_reason' or context 'daftar_edit_reason'.\n"
                        "لا يمكن تعديل سجل يومي مؤكد بدون ذكر سبب التعديل."
                    )
                )
            prepared["last_edit_reason"] = edit_reason
            for rec in confirmed_records:
                snapshots[rec.id] = rec._snapshot_audited_values()

        res = super().write(prepared)

        if snapshots:
            audit_model = self.env["daftar.daily.log.audit"].sudo()
            alert_model = self.env["daftar.alert"].sudo()
            for rec in confirmed_records:
                before = snapshots[rec.id]
                after = rec._snapshot_audited_values()
                changed = [k for k in AUDITED_LOG_FIELDS if before.get(k) != after.get(k)]
                if changed:
                    audit_model.create(
                        {
                            "log_id": rec.id,
                            "changed_by": self.env.user.id,
                            "reason": edit_reason,
                            "changed_fields": ", ".join(changed),
                            "old_values_json": json.dumps(
                                {k: before[k] for k in changed}, ensure_ascii=False, sort_keys=True
                            ),
                            "new_values_json": json.dumps(
                                {k: after[k] for k in changed}, ensure_ascii=False, sort_keys=True
                            ),
                        }
                    )
                    rec.message_post(
                        body=_(
                            "Confirmed log updated by %(user)s. Reason: %(reason)s. Changed fields: %(fields)s"
                        )
                        % {
                            "user": self.env.user.display_name,
                            "reason": edit_reason,
                            "fields": ", ".join(changed),
                        }
                    )
                    # Re-evaluate deterministic alerts after an audited edit
                    if not self.env.context.get("daftar_skip_alert_eval"):
                        alert_model.evaluate_daily_log(rec)
        return res

    def unlink(self):
        confirmed = self.filtered(lambda r: r.state == "confirmed")
        if confirmed:
            raise UserError(
                _(
                    "Confirmed daily logs cannot be deleted. Cancel the record with an audit reason instead.\n"
                    "لا يمكن حذف السجلات اليومية المؤكدة. يمكنك إلغاء السجل مع ذكر سبب التعديل."
                )
            )
        return super().unlink()

    def action_confirm(self):
        """Farmer confirms reviewed entry; locks record behind audit trail and evaluates alerts."""
        now = fields.Datetime.now()
        alert_model = self.env["daftar.alert"].sudo()
        for rec in self:
            if rec.state == "confirmed":
                continue
            if rec.state == "cancelled":
                raise UserError(
                    _("Cannot confirm a cancelled daily log. / لا يمكن تأكيد سجل ملغى.")
                )
            rec.write(
                {
                    "state": "confirmed",
                    "confirmed_by": self.env.user.id,
                    "confirmed_at": now,
                }
            )
            if not self.env.context.get("daftar_skip_alert_eval"):
                alert_model.evaluate_daily_log(rec)
        return True

    def action_cancel_with_reason(self, reason):
        """Cancel a confirmed log while recording a mandatory audit entry."""
        if not reason or not reason.strip():
            raise UserError(
                _("A reason is required to cancel a daily log. / يجب ذكر سبب لإلغاء السجل.")
            )
        return self.with_context(daftar_edit_reason=reason.strip()).write({"state": "cancelled"})

    @api.model
    def create_from_voice_submission(
        self,
        flock_id=False,
        entry_date=False,
        audio_bytes=None,
        audio_filename="voice_note.webm",
        audio_mimetype="audio/webm",
        transcript_text=None,
        extractor_override=None,
    ):
        """Save audio attachment, run Gemini extraction (or manual fallback), and create a pending_review log.

        Strictly enforces ORM ir.rule for the current user and NEVER auto-confirms the log.
        """
        Flock = self.env["daftar.flock"]
        House = self.env["daftar.house"]

        accessible_houses = House.search([])
        houses_context = [
            {
                "id": h.id,
                "name": h.name,
                "code": h.code or "",
                "spoken_aliases": h.spoken_aliases or "",
            }
            for h in accessible_houses
        ]

        if extractor_override is not None:
            result = extractor_override(
                audio_bytes=audio_bytes,
                mime_type=audio_mimetype,
                transcript_text=transcript_text,
                houses_context=houses_context,
            )
        else:
            result = extract_daily_log_from_audio(
                audio_bytes=audio_bytes,
                mime_type=audio_mimetype,
                transcript_text=transcript_text,
                houses_context=houses_context,
            )

        data = result.get("data") or {}
        status = result.get("extraction_status", "failed")

        # Resolve target flock respecting user's ir.rule
        target_flock = Flock.browse()
        if flock_id:
            target_flock = Flock.browse(int(flock_id)).exists()
        if not target_flock and data.get("house_mention"):
            matched_house_id = match_house_from_mention(data["house_mention"], houses_context)
            if matched_house_id:
                matched_house = House.browse(matched_house_id)
                if matched_house.active_flock_id:
                    target_flock = matched_house.active_flock_id
        if not target_flock:
            target_flock = Flock.search([("state", "=", "active")], limit=1)
        if not target_flock:
            target_flock = Flock.search([], limit=1)
        if not target_flock:
            raise UserError(
                _("No accessible flock found for your account. Create a farm, house, and flock first. / لا توجد دورة نشطة متاحة لحسابك.")
            )

        resolved_date = entry_date or data.get("entry_date") or fields.Date.context_today(self)

        # Explicitly set *_provided booleans based on non-None extracted values (never guess)
        vals = {
            "flock_id": target_flock.id,
            "entry_date": resolved_date,
            "state": "pending_review",
            "entry_source": "voice" if status == "success" else "voice_fallback_manual",
            "mortality": data["mortality"] if data.get("mortality") is not None else 0,
            "mortality_provided": data.get("mortality") is not None,
            "feed_qty": data["feed_qty"] if data.get("feed_qty") is not None else 0.0,
            "feed_provided": data.get("feed_qty") is not None,
            "feed_unit": data.get("feed_unit") or "kg",
            "water_liters": data["water_liters"] if data.get("water_liters") is not None else 0.0,
            "water_provided": data.get("water_liters") is not None,
            "temperature_c": data["temperature_c"] if data.get("temperature_c") is not None else 0.0,
            "temperature_provided": data.get("temperature_c") is not None,
            "notes": data.get("notes") or "",
            "transcript_ar": data.get("transcript_ar") or (transcript_text or ""),
            "extraction_raw_json": result.get("raw_json") or json.dumps(data, ensure_ascii=False),
            "missing_fields_json": json.dumps(data.get("missing_fields") or [], ensure_ascii=False),
            "followup_questions_ar": "\n".join(data.get("followup_questions_ar") or []),
            "extraction_status": status,
            "extraction_error": result.get("extraction_error") or "",
        }
        log = self.create(vals)

        if audio_bytes:
            attachment = self.env["ir.attachment"].create(
                {
                    "name": audio_filename or f"voice_log_{log.id}.webm",
                    "type": "binary",
                    "datas": base64.b64encode(audio_bytes),
                    "mimetype": audio_mimetype or "audio/webm",
                    "res_model": "daftar.daily.log",
                    "res_id": log.id,
                }
            )
            log.write({"audio_attachment_id": attachment.id})

        return log

    def get_missing_fields_list(self):
        self.ensure_one()
        missing = []
        if not self.mortality_provided:
            missing.append("mortality")
        if not self.feed_provided:
            missing.append("feed_qty")
        if not self.water_provided:
            missing.append("water_liters")
        if not self.temperature_provided:
            missing.append("temperature_c")
        return missing


class DaftarDailyLogAudit(models.Model):
    _name = "daftar.daily.log.audit"
    _description = "Daily Log Immutable Audit Trail (سجل تدقيق السجلات اليومية)"
    _order = "changed_at desc, id desc"

    log_id = fields.Many2one(
        "daftar.daily.log",
        string="Daily Log / السجل اليومي",
        required=True,
        ondelete="cascade",
        index=True,
        readonly=True,
    )
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        related="log_id.farm_id",
        store=True,
        readonly=True,
        index=True,
    )
    changed_by = fields.Many2one(
        "res.users",
        string="Changed By / تم التعديل بواسطة",
        required=True,
        default=lambda self: self.env.user,
        readonly=True,
    )
    changed_at = fields.Datetime(
        string="Changed At / وقت التعديل",
        required=True,
        default=fields.Datetime.now,
        readonly=True,
    )
    reason = fields.Char(string="Reason / السبب", required=True, readonly=True)
    changed_fields = fields.Char(string="Changed Fields / الحقول المعدلة", required=True, readonly=True)
    old_values_json = fields.Text(string="Old Values (JSON)", required=True, readonly=True)
    new_values_json = fields.Text(string="New Values (JSON)", required=True, readonly=True)

    def write(self, vals):
        raise UserError(
            _("Audit trail records are immutable and cannot be modified. / سجلات التدقيق غير قابلة للتعديل.")
        )

    def unlink(self):
        raise UserError(
            _("Audit trail records are immutable and cannot be deleted. / سجلات التدقيق غير قابلة للحذف.")
        )
