from datetime import date, timedelta

from odoo.tests.common import TransactionCase, tagged

from ..services.voice_extractor import (
    match_house_from_mention,
    parse_raw_json_response,
)


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarVoiceAndAlerts(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        group_farmer = cls.env.ref("daftar_sotak.group_daftar_farmer")
        group_vet = cls.env.ref("daftar_sotak.group_daftar_vet")
        group_base_user = cls.env.ref("base.group_user")

        cls.farmer = cls.env["res.users"].create(
            {
                "name": "Voice Alert Farmer",
                "login": "va_farmer",
                "password": "va_password_123",
                "group_ids": [(6, 0, [group_base_user.id, group_farmer.id])],
            }
        )
        cls.vet = cls.env["res.users"].create(
            {
                "name": "Voice Alert Vet",
                "login": "va_vet",
                "password": "va_password_123",
                "group_ids": [(6, 0, [group_base_user.id, group_vet.id])],
            }
        )

        cls.farm = cls.env["daftar.farm"].create(
            {
                "name": "Alert Engine Farm",
                "owner_id": cls.farmer.id,
                "vet_ids": [(6, 0, [cls.vet.id])],
                "bag_weight_kg": 50.0,
            }
        )
        cls.house_1 = cls.env["daftar.house"].create(
            {
                "name": "عنبر 1 البحري",
                "code": "H1",
                "spoken_aliases": "عنبر واحد, العنبر البحري, الأول",
                "farm_id": cls.farm.id,
                "capacity": 10000,
            }
        )
        cls.flock = cls.env["daftar.flock"].create(
            {
                "name": "Flock Engine 1",
                "house_id": cls.house_1.id,
                "start_date": date.today() - timedelta(days=19),  # Day 20 -> Week 3 (24..28 C)
                "initial_bird_count": 10000,
                "state": "active",
            }
        )

    def test_voice_never_guesses_and_preserves_zero(self):
        """Missing fields stay None (*_provided=False) while explicit zero stays 0 (*_provided=True)."""
        raw_json = """
        {
            "transcript_ar": "النهاردة في العنبر البحري مفيش نافق خالص والعلف 10 شكاير",
            "house_mention": "العنبر البحري",
            "mortality": 0,
            "feed_qty": 10,
            "feed_unit": "bag",
            "water_liters": null,
            "temperature_c": null,
            "notes": "الفراخ نشيطة",
            "missing_fields": [],
            "followup_questions_ar": []
        }
        """
        sanitized = parse_raw_json_response(raw_json)
        self.assertEqual(sanitized["mortality"], 0)
        self.assertEqual(sanitized["feed_qty"], 10.0)
        self.assertEqual(sanitized["feed_unit"], "bag")
        self.assertIsNone(sanitized["water_liters"])
        self.assertIsNone(sanitized["temperature_c"])
        self.assertIn("water_liters", sanitized["missing_fields"])
        self.assertIn("temperature_c", sanitized["missing_fields"])
        self.assertNotIn("mortality", sanitized["missing_fields"])

        # House alias matcher resolves Egyptian Arabic alias
        matched = match_house_from_mention(
            "العنبر البحري",
            [{"id": self.house_1.id, "name": self.house_1.name, "code": "H1", "spoken_aliases": self.house_1.spoken_aliases}],
        )
        self.assertEqual(matched, self.house_1.id)

        # Create pending_review log via voice submission (must NEVER auto-confirm)
        def fake_extractor(**kwargs):
            return {
                "extraction_status": "success",
                "extraction_error": "",
                "data": sanitized,
                "raw_json": raw_json,
            }

        log = self.env["daftar.daily.log"].with_user(self.farmer).create_from_voice_submission(
            audio_bytes=b"FAKE_WEBM_AUDIO_BYTES",
            audio_filename="day20.webm",
            audio_mimetype="audio/webm",
            extractor_override=fake_extractor,
        )
        self.assertEqual(log.state, "pending_review")
        self.assertEqual(log.flock_id, self.flock)
        self.assertTrue(log.audio_attachment_id)
        self.assertTrue(log.mortality_provided)
        self.assertEqual(log.mortality, 0)
        self.assertTrue(log.feed_provided)
        self.assertAlmostEqual(log.feed_kg_normalized, 500.0)
        self.assertFalse(log.water_provided)
        self.assertFalse(log.temperature_provided)

    def test_voice_api_failure_saves_audio_and_allows_manual_fallback(self):
        """When Gemini fails/is unconfigured, audio is still saved and farmer can fill & confirm."""
        def failing_extractor(**kwargs):
            return {
                "extraction_status": "failed",
                "extraction_error": "Simulated Gemini timeout",
                "data": {
                    "transcript_ar": "",
                    "mortality": None,
                    "feed_qty": None,
                    "feed_unit": None,
                    "water_liters": None,
                    "temperature_c": None,
                    "missing_fields": ["mortality", "feed_qty", "water_liters", "temperature_c"],
                    "followup_questions_ar": ["كام عدد النافق؟"],
                },
                "raw_json": "",
            }

        log = self.env["daftar.daily.log"].with_user(self.farmer).create_from_voice_submission(
            flock_id=self.flock.id,
            audio_bytes=b"REAL_AUDIO_BACKUP",
            extractor_override=failing_extractor,
        )
        self.assertEqual(log.state, "pending_review")
        self.assertEqual(log.entry_source, "voice_fallback_manual")
        self.assertEqual(log.extraction_status, "failed")
        self.assertTrue(log.audio_attachment_id)
        self.assertFalse(log.mortality_provided)

        # Farmer enters manually and confirms
        log.with_user(self.farmer).write(
            {
                "mortality": 5,
                "mortality_provided": True,
                "feed_qty": 12,
                "feed_provided": True,
                "feed_unit": "bag",
                "water_liters": 1200.0,
                "water_provided": True,
                "temperature_c": 26.0,
                "temperature_provided": True,
            }
        )
        log.with_user(self.farmer).action_confirm()
        self.assertEqual(log.state, "confirmed")

    def test_deterministic_alert_rules_engine(self):
        """Verify age-temp, mortality spike, water drop, feed drop, and duplicate log rules."""
        today = date.today()
        # Day -2 and Day -1 normal baseline logs (Week 3: 24..28 C)
        for offset in (2, 1):
            base_log = self.env["daftar.daily.log"].with_user(self.farmer).create(
                {
                    "flock_id": self.flock.id,
                    "entry_date": today - timedelta(days=offset),
                    "mortality": 10,
                    "feed_qty": 20.0,
                    "feed_unit": "bag",  # 1000 kg
                    "water_liters": 2000.0,
                    "temperature_c": 26.0,
                }
            )
            base_log.with_user(self.farmer).action_confirm()

        # Baseline logs should not trigger any alerts
        baseline_alerts = self.env["daftar.alert"].search([("flock_id", "=", self.flock.id)])
        self.assertFalse(baseline_alerts)

        # Today: spike mortality (150 / 9980 = 1.50% -> critical), water drop 40% (1200 vs 2000 -> critical),
        # feed drop 30% (700kg vs 1000kg -> warning), temp 31.5 C (Week 3 max 28 + 2 margin = 30 -> critical)
        spike_log = self.env["daftar.daily.log"].with_user(self.farmer).create(
            {
                "flock_id": self.flock.id,
                "entry_date": today,
                "mortality": 150,
                "feed_qty": 14.0,
                "feed_unit": "bag",  # 700 kg (30% drop)
                "water_liters": 1200.0,  # 40% drop
                "temperature_c": 31.5,  # > 28 + 2 = 30 -> critical
            }
        )
        spike_log.with_user(self.farmer).action_confirm()

        alerts = self.env["daftar.alert"].search([("daily_log_id", "=", spike_log.id)])
        by_code = {a.rule_code: a for a in alerts}
        self.assertIn("age_temp_out_of_range", by_code)
        self.assertEqual(by_code["age_temp_out_of_range"].severity, "critical")
        self.assertTrue(by_code["age_temp_out_of_range"].is_from_unvalidated_rule)

        self.assertIn("mortality_spike_pct", by_code)
        self.assertEqual(by_code["mortality_spike_pct"].severity, "critical")

        self.assertIn("water_drop_pct", by_code)
        self.assertEqual(by_code["water_drop_pct"].severity, "critical")

        self.assertIn("feed_drop_pct", by_code)
        self.assertEqual(by_code["feed_drop_pct"].severity, "warning")

        # Duplicate confirmed log on the same day triggers duplicate_daily_log
        dup_log = self.env["daftar.daily.log"].with_user(self.farmer).create(
            {
                "flock_id": self.flock.id,
                "entry_date": today,
                "mortality": 5,
                "feed_qty": 20.0,
                "feed_unit": "bag",
                "water_liters": 2000.0,
                "temperature_c": 26.0,
            }
        )
        dup_log.with_user(self.farmer).action_confirm()
        dup_alerts = self.env["daftar.alert"].search(
            [("daily_log_id", "=", dup_log.id), ("rule_code", "=", "duplicate_daily_log")]
        )
        self.assertEqual(len(dup_alerts), 1)
        self.assertEqual(dup_alerts.severity, "warning")

    def test_bird_count_mismatch_and_consecutive_missing_rules(self):
        """Excessive mortality triggers bird_count_mismatch; consecutive missing metrics trigger missing_key_metric."""
        today = date.today()
        small_flock = self.env["daftar.flock"].create(
            {
                "name": "Small Test Flock",
                "house_id": self.house_1.id,
                "start_date": today - timedelta(days=5),
                "initial_bird_count": 100,
                "state": "active",
            }
        )
        log1 = self.env["daftar.daily.log"].with_user(self.farmer).create(
            {
                "flock_id": small_flock.id,
                "entry_date": today - timedelta(days=1),
                "mortality": 2,
                "mortality_provided": True,
                "water_provided": False,
                "feed_provided": False,
                "temperature_provided": False,
            }
        )
        log1.with_user(self.farmer).action_confirm()

        log2 = self.env["daftar.daily.log"].with_user(self.farmer).create(
            {
                "flock_id": small_flock.id,
                "entry_date": today,
                "mortality": 120,  # exceeds initial 100 -> current_bird_count < 0
                "mortality_provided": True,
                "water_provided": False,
                "feed_provided": False,
                "temperature_provided": False,
            }
        )
        log2.with_user(self.farmer).action_confirm()

        codes = set(
            self.env["daftar.alert"].search([("daily_log_id", "=", log2.id)]).mapped("rule_code")
        )
        self.assertIn("bird_count_mismatch", codes)
        self.assertIn("missing_key_metric", codes)
