from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


DEFAULT_UNVALIDATED_DISCLAIMER = (
    "UNVALIDATED EXAMPLE THRESHOLD: Review and calibrate by a licensed veterinarian "
    "before relying on this threshold in production.\n"
    "تنبيه: هذه القيمة مثال تجريبي غير معتمد ويجب مراجعتها واعتمادها بواسطة طبيب بيطري."
)

SEVERITY_RANK = {"info": 1, "warning": 2, "critical": 3}


class DaftarTempThreshold(models.Model):
    _name = "daftar.temp.threshold"
    _description = "Age-Based Temperature Limits (حدود الحرارة حسب عمر القطيع)"
    _order = "farm_id nulls first, age_min_days asc"

    name = fields.Char(string="Label / التسمية", required=True)
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm Override (Blank = Global Default) / تخصيص مزرعة",
        ondelete="cascade",
        index=True,
    )
    age_min_days = fields.Integer(string="Min Age (Days) / من عمر (يوم)", required=True)
    age_max_days = fields.Integer(string="Max Age (Days) / إلى عمر (يوم)", required=True)
    min_temp_c = fields.Float(string="Min Temp (°C) / الحد الأدنى (°م)", required=True)
    max_temp_c = fields.Float(string="Max Temp (°C) / الحد الأقصى (°م)", required=True)
    critical_margin_c = fields.Float(
        string="Critical Deviation Margin (°C) / هامش الخطر (°م)",
        default=2.0,
        required=True,
        help="Deviation beyond min/max by this margin escalates severity to critical.",
    )
    is_unvalidated_example = fields.Boolean(
        string="Unvalidated Example / مثال غير معتمد",
        default=True,
        required=True,
    )
    clinical_disclaimer = fields.Text(
        string="Disclaimer / تنبيه طبي",
        default=DEFAULT_UNVALIDATED_DISCLAIMER,
        readonly=True,
    )
    approved_by_vet_id = fields.Many2one(
        "res.users",
        string="Approved By Vet / اعتماد الطبيب البيطري",
        readonly=True,
    )
    approved_at = fields.Datetime(string="Approved At / تاريخ الاعتماد", readonly=True)
    notes = fields.Text(string="Vet Notes / ملاحظات الطبيب")
    active = fields.Boolean(default=True)

    @api.constrains("age_min_days", "age_max_days", "min_temp_c", "max_temp_c", "critical_margin_c", "farm_id", "active")
    def _check_ranges(self):
        for rec in self:
            if rec.age_min_days < 0 or rec.age_max_days < rec.age_min_days:
                raise ValidationError(
                    _("Invalid age range: age_min_days must be >= 0 and <= age_max_days.")
                )
            if rec.min_temp_c >= rec.max_temp_c:
                raise ValidationError(
                    _("min_temp_c must be strictly lower than max_temp_c.")
                )
            if rec.critical_margin_c < 0:
                raise ValidationError(_("critical_margin_c cannot be negative."))
            if rec.active:
                domain = [
                    ("id", "!=", rec.id),
                    ("active", "=", True),
                    ("farm_id", "=", rec.farm_id.id if rec.farm_id else False),
                    ("age_min_days", "<=", rec.age_max_days),
                    ("age_max_days", ">=", rec.age_min_days),
                ]
                if self.search_count(domain):
                    raise ValidationError(
                        _(
                            "Overlapping age-based temperature range detected for the same farm scope. "
                            "/ يوجد تداخل في الفئات العمرية لحدود الحرارة."
                        )
                    )

    def action_vet_approve(self):
        if not (
            self.env.user.has_group("daftar_sotak.group_daftar_vet")
            or self.env.user.has_group("daftar_sotak.group_daftar_admin")
        ):
            raise AccessError(
                _("Only a veterinarian or administrator can approve temperature limits.")
            )
        self.write(
            {
                "is_unvalidated_example": False,
                "approved_by_vet_id": self.env.user.id,
                "approved_at": fields.Datetime.now(),
            }
        )
        return True

    @api.model
    def get_threshold_for_age(self, age_days, farm_id=False):
        """Return farm-specific age threshold if defined, else fall back to global default."""
        if farm_id:
            farm_rule = self.search(
                [
                    ("active", "=", True),
                    ("farm_id", "=", farm_id),
                    ("age_min_days", "<=", age_days),
                    ("age_max_days", ">=", age_days),
                ],
                limit=1,
            )
            if farm_rule:
                return farm_rule
        return self.search(
            [
                ("active", "=", True),
                ("farm_id", "=", False),
                ("age_min_days", "<=", age_days),
                ("age_max_days", ">=", age_days),
            ],
            limit=1,
        )


class DaftarAlertRuleConfig(models.Model):
    _name = "daftar.alert.rule.config"
    _description = "Alert Rule Threshold Config (إعدادات قواعد التنبيه)"
    _order = "farm_id nulls first, rule_code, severity"

    name = fields.Char(string="Rule Name / اسم القاعدة", required=True)
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm Override (Blank = Global Default) / تخصيص مزرعة",
        ondelete="cascade",
        index=True,
    )
    rule_code = fields.Selection(
        [
            ("bird_count_mismatch", "Bird Count / Mortality Contradiction / تعارض عدد الطيور والنافق"),
            ("duplicate_daily_log", "Duplicate Daily Entry / تكرار سجل نفس اليوم"),
            ("mortality_spike_pct", "Mortality Spike (%) / ارتفاع مفاجئ في النافق (%)"),
            ("water_drop_pct", "Water Intake Drop (%) / انخفاض حاد في استهلاك المياه (%)"),
            ("feed_drop_pct", "Feed Intake Drop (%) / انخفاض حاد في استهلاك العلف (%)"),
            ("missing_key_metric", "Consecutive Missing Metrics / غياب متكرر للقيم الأساسية"),
        ],
        string="Rule Type / نوع القاعدة",
        required=True,
        index=True,
    )
    threshold_value = fields.Float(string="Threshold Value / قيمة الحد", default=0.0)
    comparison_window_days = fields.Integer(
        string="Baseline Window (Days) / فترة المقارنة (أيام)",
        default=3,
        required=True,
    )
    severity = fields.Selection(
        [
            ("info", "Info / معلومة"),
            ("warning", "Warning / تحذير"),
            ("critical", "Critical / حرج"),
        ],
        string="Severity / درجة الخطورة",
        default="warning",
        required=True,
    )
    is_unvalidated_example = fields.Boolean(
        string="Unvalidated Example / مثال غير معتمد",
        default=True,
        required=True,
    )
    clinical_disclaimer = fields.Text(
        string="Disclaimer / تنبيه طبي",
        default=DEFAULT_UNVALIDATED_DISCLAIMER,
        readonly=True,
    )
    approved_by_vet_id = fields.Many2one(
        "res.users",
        string="Approved By Vet / اعتماد الطبيب البيطري",
        readonly=True,
    )
    approved_at = fields.Datetime(string="Approved At / تاريخ الاعتماد", readonly=True)
    active = fields.Boolean(default=True)

    @api.constrains("comparison_window_days")
    def _check_window(self):
        for rec in self:
            if rec.comparison_window_days < 1:
                raise ValidationError(_("comparison_window_days must be at least 1."))

    def action_vet_approve(self):
        if not (
            self.env.user.has_group("daftar_sotak.group_daftar_vet")
            or self.env.user.has_group("daftar_sotak.group_daftar_admin")
        ):
            raise AccessError(
                _("Only a veterinarian or administrator can approve alert thresholds.")
            )
        self.write(
            {
                "is_unvalidated_example": False,
                "approved_by_vet_id": self.env.user.id,
                "approved_at": fields.Datetime.now(),
            }
        )
        return True

    @api.model
    def get_effective_rules(self, rule_code, farm_id=False):
        """Return farm-specific rules for rule_code if any exist, else global defaults, sorted critical-first."""
        rules = self.browse()
        if farm_id:
            rules = self.search(
                [("active", "=", True), ("rule_code", "=", rule_code), ("farm_id", "=", farm_id)]
            )
        if not rules:
            rules = self.search(
                [("active", "=", True), ("rule_code", "=", rule_code), ("farm_id", "=", False)]
            )
        return rules.sorted(
            key=lambda r: (SEVERITY_RANK.get(r.severity, 0), r.threshold_value),
            reverse=True,
        )


class DaftarAlert(models.Model):
    _name = "daftar.alert"
    _description = "Flock Triage Alert (تنبيه فرز للقطيع)"
    _inherit = ["mail.thread"]
    _order = "create_date desc, id desc"

    title_ar = fields.Char(string="Alert Title / عنوان التنبيه", required=True)
    details_ar = fields.Text(string="Details / التفاصيل")
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        related="flock_id.farm_id",
        store=True,
        readonly=True,
        index=True,
    )
    house_id = fields.Many2one(
        "daftar.house",
        string="House / العنبر",
        related="flock_id.house_id",
        store=True,
        readonly=True,
        index=True,
    )
    flock_id = fields.Many2one(
        "daftar.flock",
        string="Flock / الدورة",
        required=True,
        ondelete="cascade",
        index=True,
    )
    daily_log_id = fields.Many2one(
        "daftar.daily.log",
        string="Daily Log / السجل اليومي",
        ondelete="set null",
        index=True,
    )
    rule_config_id = fields.Many2one(
        "daftar.alert.rule.config",
        string="Rule Config / القاعدة",
        ondelete="set null",
    )
    temp_threshold_id = fields.Many2one(
        "daftar.temp.threshold",
        string="Age Temp Threshold / حد الحرارة للعمر",
        ondelete="set null",
    )
    rule_code = fields.Char(string="Rule Code / كود القاعدة", required=True, index=True)
    severity = fields.Selection(
        [
            ("info", "Info / معلومة"),
            ("warning", "Warning / تحذير"),
            ("critical", "Critical / حرج"),
        ],
        string="Severity / الخطورة",
        default="warning",
        required=True,
        index=True,
    )
    state = fields.Selection(
        [
            ("open", "Open / مفتوح"),
            ("acknowledged", "Acknowledged / تم الاطلاع"),
            ("resolved", "Resolved / تم الحل"),
        ],
        string="Status / الحالة",
        default="open",
        required=True,
        index=True,
        tracking=True,
    )
    measured_value = fields.Float(string="Measured Value / القيمة المسجلة")
    expected_or_baseline_value = fields.Float(string="Baseline or Limit / القيمة المرجعية")
    is_from_unvalidated_rule = fields.Boolean(
        string="From Unvalidated Threshold / من حد غير معتمد",
        default=True,
    )
    acknowledged_by = fields.Many2one("res.users", string="Acknowledged By", readonly=True)
    acknowledged_at = fields.Datetime(string="Acknowledged At", readonly=True)
    resolved_by = fields.Many2one("res.users", string="Resolved By", readonly=True)
    resolved_at = fields.Datetime(string="Resolved At", readonly=True)
    is_demo_data = fields.Boolean(string="Synthetic Demo Data / بيانات تجريبية", default=False)

    def action_acknowledge(self):
        self.write(
            {
                "state": "acknowledged",
                "acknowledged_by": self.env.user.id,
                "acknowledged_at": fields.Datetime.now(),
            }
        )
        return True

    def action_resolve(self):
        self.write(
            {
                "state": "resolved",
                "resolved_by": self.env.user.id,
                "resolved_at": fields.Datetime.now(),
            }
        )
        return True

    # -------------------------------------------------------------------------
    # Stage 3: Deterministic Alert Rules Engine (No LLM, 100% reproducible ORM)
    # -------------------------------------------------------------------------
    @api.model
    def _upsert_log_alert(self, log, rule_code, vals):
        """Create or update an open/acknowledged alert for (daily_log_id, rule_code) idempotently."""
        existing = self.search(
            [
                ("daily_log_id", "=", log.id),
                ("rule_code", "=", rule_code),
                ("state", "in", ["open", "acknowledged"]),
            ],
            limit=1,
        )
        payload = dict(
            vals,
            flock_id=log.flock_id.id,
            daily_log_id=log.id,
            rule_code=rule_code,
            is_demo_data=log.is_demo_data,
        )
        if existing:
            existing.write(payload)
            return existing
        return self.create(payload)

    @api.model
    def evaluate_daily_log(self, log):
        """Run all deterministic alert rules for a confirmed daily log.

        Returns the recordset of alerts triggered/updated for this log.
        Non-diagnostic: never outputs disease names or medication suggestions.
        """
        log.ensure_one()
        if log.state != "confirmed":
            if log.state == "cancelled":
                open_alerts = self.search(
                    [("daily_log_id", "=", log.id), ("state", "in", ["open", "acknowledged"])]
                )
                if open_alerts:
                    open_alerts.action_resolve()
            return self.browse()

        RuleConfig = self.env["daftar.alert.rule.config"]
        TempThreshold = self.env["daftar.temp.threshold"]
        DailyLog = self.env["daftar.daily.log"]

        flock = log.flock_id
        farm = log.farm_id
        triggered = self.browse()
        triggered_codes = set()
        consult_notice = "يرجى مراجعة البيانات واستشارة الطبيب البيطري المختص."

        # 1. Age-Based Temperature Range Rule
        if log.temperature_provided:
            threshold = TempThreshold.get_threshold_for_age(log.flock_age_days, farm.id)
            if threshold:
                temp = log.temperature_c
                margin = threshold.critical_margin_c
                if temp < threshold.min_temp_c or temp > threshold.max_temp_c:
                    if temp < threshold.min_temp_c:
                        is_crit = temp <= (threshold.min_temp_c - margin)
                        direction_ar = "انخفاض"
                        limit_ref = threshold.min_temp_c
                    else:
                        is_crit = temp >= (threshold.max_temp_c + margin)
                        direction_ar = "ارتفاع"
                        limit_ref = threshold.max_temp_c

                    severity = "critical" if is_crit else "warning"
                    badge = " [حد تجريبي غير معتمد]" if threshold.is_unvalidated_example else ""
                    title_ar = f"{direction_ar} حرارة العنبر ({temp:.1f}°م) عن النطاق المناسب لعمر {log.flock_age_days} يوم{badge}"
                    details_ar = (
                        f"درجة الحرارة المسجلة: {temp:.1f}°م لعمر القطيع {log.flock_age_days} يوم. "
                        f"النطاق المرجعي المحدد: {threshold.min_temp_c:.1f}°م إلى {threshold.max_temp_c:.1f}°م. "
                        f"{consult_notice}"
                    )
                    alert = self._upsert_log_alert(
                        log,
                        "age_temp_out_of_range",
                        {
                            "title_ar": title_ar,
                            "details_ar": details_ar,
                            "severity": severity,
                            "temp_threshold_id": threshold.id,
                            "measured_value": temp,
                            "expected_or_baseline_value": limit_ref,
                            "is_from_unvalidated_rule": threshold.is_unvalidated_example,
                        },
                    )
                    triggered |= alert
                    triggered_codes.add("age_temp_out_of_range")

        # 2. Bird Count / Mortality Contradiction Rule
        mismatch_rules = RuleConfig.get_effective_rules("bird_count_mismatch", farm.id)
        if mismatch_rules and log.mortality_provided:
            rule = mismatch_rules[0]
            if log.mortality < 0 or flock.current_bird_count < 0:
                badge = " [قاعدة غير معتمدة]" if rule.is_unvalidated_example else ""
                alert = self._upsert_log_alert(
                    log,
                    "bird_count_mismatch",
                    {
                        "title_ar": f"تعارض في عدد الطيور والنافق{badge}",
                        "details_ar": (
                            f"إجمالي النافق المؤكد ({flock.total_confirmed_mortality}) يتجاوز العدد عند التسكين "
                            f"({flock.initial_bird_count}) أو تم تسجيل قيمة سالبة ({log.mortality}). "
                            f"يرجى مراجعة السجل وتصحيحه مع ذكر سبب التعديل."
                        ),
                        "severity": rule.severity,
                        "rule_config_id": rule.id,
                        "measured_value": float(flock.current_bird_count),
                        "expected_or_baseline_value": float(flock.initial_bird_count),
                        "is_from_unvalidated_rule": rule.is_unvalidated_example,
                    },
                )
                triggered |= alert
                triggered_codes.add("bird_count_mismatch")

        # 3. Duplicate Daily Entry for same Flock + Date
        dup_rules = RuleConfig.get_effective_rules("duplicate_daily_log", farm.id)
        if dup_rules:
            rule = dup_rules[0]
            other_same_day = DailyLog.search_count(
                [
                    ("id", "!=", log.id),
                    ("flock_id", "=", flock.id),
                    ("entry_date", "=", log.entry_date),
                    ("state", "=", "confirmed"),
                ]
            )
            if other_same_day >= int(rule.threshold_value or 1):
                badge = " [قاعدة غير معتمدة]" if rule.is_unvalidated_example else ""
                alert = self._upsert_log_alert(
                    log,
                    "duplicate_daily_log",
                    {
                        "title_ar": f"تكرار سجل يومي لنفس الدورة بتاريخ {log.entry_date}{badge}",
                        "details_ar": (
                            f"يوجد أكثر من سجل مؤكد للدورة {flock.name} بتاريخ {log.entry_date}. "
                            f"يرجى مراجعة السجلات لتجنب احتساب النافق أو الاستهلاك مرتين."
                        ),
                        "severity": rule.severity,
                        "rule_config_id": rule.id,
                        "measured_value": float(other_same_day + 1),
                        "expected_or_baseline_value": 1.0,
                        "is_from_unvalidated_rule": rule.is_unvalidated_example,
                    },
                )
                triggered |= alert
                triggered_codes.add("duplicate_daily_log")

        # 4. Mortality Spike (%) Rule
        mort_rules = RuleConfig.get_effective_rules("mortality_spike_pct", farm.id)
        if mort_rules and log.mortality_provided and log.mortality > 0:
            prior_logs = DailyLog.search(
                [
                    ("id", "!=", log.id),
                    ("flock_id", "=", flock.id),
                    ("state", "=", "confirmed"),
                    ("mortality_provided", "=", True),
                    ("entry_date", "<", log.entry_date),
                ]
            )
            prior_dead = sum(prior_logs.mapped("mortality"))
            base_birds = flock.initial_bird_count - prior_dead
            if base_birds <= 0:
                base_birds = flock.initial_bird_count
            mortality_pct = (log.mortality / float(base_birds)) * 100.0 if base_birds > 0 else 0.0

            matched_rule = None
            for rule in mort_rules:
                if mortality_pct >= rule.threshold_value:
                    matched_rule = rule
                    break
            if matched_rule:
                badge = " [حد تجريبي غير معتمد]" if matched_rule.is_unvalidated_example else ""
                alert = self._upsert_log_alert(
                    log,
                    "mortality_spike_pct",
                    {
                        "title_ar": f"ارتفاع ملحوظ في نسبة النافق اليومي ({mortality_pct:.2f}%){badge}",
                        "details_ar": (
                            f"تم تسجيل نافق {log.mortality} طائر من أصل {base_birds} طائر حي ({mortality_pct:.2f}%), "
                            f"وهو أعلى من حد التنبيه ({matched_rule.threshold_value:.2f}%). {consult_notice}"
                        ),
                        "severity": matched_rule.severity,
                        "rule_config_id": matched_rule.id,
                        "measured_value": round(mortality_pct, 3),
                        "expected_or_baseline_value": matched_rule.threshold_value,
                        "is_from_unvalidated_rule": matched_rule.is_unvalidated_example,
                    },
                )
                triggered |= alert
                triggered_codes.add("mortality_spike_pct")

        # 5. Water Intake Drop (%) vs Prior Baseline Window
        water_rules = RuleConfig.get_effective_rules("water_drop_pct", farm.id)
        if water_rules and log.water_provided:
            window = max(water_rules[0].comparison_window_days, 1)
            prev_water_logs = DailyLog.search(
                [
                    ("id", "!=", log.id),
                    ("flock_id", "=", flock.id),
                    ("state", "=", "confirmed"),
                    ("water_provided", "=", True),
                    ("water_liters", ">", 0.0),
                    ("entry_date", "<", log.entry_date),
                ],
                order="entry_date desc, id desc",
                limit=window,
            )
            if prev_water_logs:
                baseline_water = sum(prev_water_logs.mapped("water_liters")) / len(prev_water_logs)
                if baseline_water > 0:
                    drop_pct = ((baseline_water - log.water_liters) / baseline_water) * 100.0
                    matched_rule = None
                    for rule in water_rules:
                        if drop_pct >= rule.threshold_value:
                            matched_rule = rule
                            break
                    if matched_rule:
                        badge = " [حد تجريبي غير معتمد]" if matched_rule.is_unvalidated_example else ""
                        alert = self._upsert_log_alert(
                            log,
                            "water_drop_pct",
                            {
                                "title_ar": f"انخفاض استهلاك المياه بنسبة {drop_pct:.1f}% عن المتوسط{badge}",
                                "details_ar": (
                                    f"استهلاك المياه اليوم: {log.water_liters:.1f} لتر مقارنة بمتوسط "
                                    f"{baseline_water:.1f} لتر خلال آخر {len(prev_water_logs)} أيام مسجلة "
                                    f"(انخفاض {drop_pct:.1f}% مقابل حد {matched_rule.threshold_value:.1f}%). {consult_notice}"
                                ),
                                "severity": matched_rule.severity,
                                "rule_config_id": matched_rule.id,
                                "measured_value": round(log.water_liters, 2),
                                "expected_or_baseline_value": round(baseline_water, 2),
                                "is_from_unvalidated_rule": matched_rule.is_unvalidated_example,
                            },
                        )
                        triggered |= alert
                        triggered_codes.add("water_drop_pct")

        # 6. Feed Intake Drop (%) vs Prior Baseline Window (Normalized kg)
        feed_rules = RuleConfig.get_effective_rules("feed_drop_pct", farm.id)
        if feed_rules and log.feed_provided:
            window = max(feed_rules[0].comparison_window_days, 1)
            prev_feed_logs = DailyLog.search(
                [
                    ("id", "!=", log.id),
                    ("flock_id", "=", flock.id),
                    ("state", "=", "confirmed"),
                    ("feed_provided", "=", True),
                    ("feed_kg_normalized", ">", 0.0),
                    ("entry_date", "<", log.entry_date),
                ],
                order="entry_date desc, id desc",
                limit=window,
            )
            if prev_feed_logs:
                baseline_feed = sum(prev_feed_logs.mapped("feed_kg_normalized")) / len(prev_feed_logs)
                if baseline_feed > 0:
                    drop_pct = ((baseline_feed - log.feed_kg_normalized) / baseline_feed) * 100.0
                    matched_rule = None
                    for rule in feed_rules:
                        if drop_pct >= rule.threshold_value:
                            matched_rule = rule
                            break
                    if matched_rule:
                        badge = " [حد تجريبي غير معتمد]" if matched_rule.is_unvalidated_example else ""
                        alert = self._upsert_log_alert(
                            log,
                            "feed_drop_pct",
                            {
                                "title_ar": f"انخفاض استهلاك العلف بنسبة {drop_pct:.1f}% عن المتوسط{badge}",
                                "details_ar": (
                                    f"استهلاك العلف اليوم: {log.feed_kg_normalized:.1f} كجم مقارنة بمتوسط "
                                    f"{baseline_feed:.1f} كجم خلال آخر {len(prev_feed_logs)} أيام مسجلة "
                                    f"(انخفاض {drop_pct:.1f}% مقابل حد {matched_rule.threshold_value:.1f}%). {consult_notice}"
                                ),
                                "severity": matched_rule.severity,
                                "rule_config_id": matched_rule.id,
                                "measured_value": round(log.feed_kg_normalized, 2),
                                "expected_or_baseline_value": round(baseline_feed, 2),
                                "is_from_unvalidated_rule": matched_rule.is_unvalidated_example,
                            },
                        )
                        triggered |= alert
                        triggered_codes.add("feed_drop_pct")

        # 7. Consecutive Missing Key Metrics Rule
        missing_rules = RuleConfig.get_effective_rules("missing_key_metric", farm.id)
        if missing_rules:
            rule = missing_rules[0]
            needed_days = max(int(rule.threshold_value or rule.comparison_window_days or 2), 2)
            recent_logs = DailyLog.search(
                [
                    ("flock_id", "=", flock.id),
                    ("state", "=", "confirmed"),
                    ("entry_date", "<=", log.entry_date),
                ],
                order="entry_date desc, id desc",
                limit=needed_days,
            )
            if len(recent_logs) >= needed_days:
                metric_labels = {
                    "mortality_provided": "النافق",
                    "feed_provided": "العلف",
                    "water_provided": "المياه",
                    "temperature_provided": "درجة الحرارة",
                }
                repeated_missing = [
                    label
                    for flag_field, label in metric_labels.items()
                    if all(not r[flag_field] for r in recent_logs)
                ]
                if repeated_missing:
                    badge = " [قاعدة غير معتمدة]" if rule.is_unvalidated_example else ""
                    alert = self._upsert_log_alert(
                        log,
                        "missing_key_metric",
                        {
                            "title_ar": f"غياب متكرر لقيم أساسية ({'، '.join(repeated_missing)}){badge}",
                            "details_ar": (
                                f"لم يتم تسجيل القيم التالية لمدة {needed_days} سجلات مؤكدة متتالية: "
                                f"{'، '.join(repeated_missing)}. يرجى الحرص على تسجيلها لتحسين متابعة القطيع."
                            ),
                            "severity": rule.severity,
                            "rule_config_id": rule.id,
                            "measured_value": float(needed_days),
                            "expected_or_baseline_value": float(needed_days),
                            "is_from_unvalidated_rule": rule.is_unvalidated_example,
                        },
                    )
                    triggered |= alert
                    triggered_codes.add("missing_key_metric")

        # Auto-resolve any previously open alerts for this log whose condition no longer holds after an audited edit
        stale_alerts = self.search(
            [
                ("daily_log_id", "=", log.id),
                ("state", "=", "open"),
                ("rule_code", "not in", list(triggered_codes)),
            ]
        )
        if stale_alerts:
            stale_alerts.action_resolve()

        return triggered
