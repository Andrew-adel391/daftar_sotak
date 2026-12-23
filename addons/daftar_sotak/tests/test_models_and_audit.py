import json
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.daftar_sotak.models.daftar_kb import get_configured_embedding_dim


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarModelsAndAudit(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        group_user = cls.env.ref("base.group_user")
        group_farmer = cls.env.ref("daftar_sotak.group_daftar_farmer")
        group_vet = cls.env.ref("daftar_sotak.group_daftar_vet")

        cls.farmer = Users.create(
            {
                "name": "Audit Farmer",
                "login": "audit_farmer",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.vet = Users.create(
            {
                "name": "Audit Vet",
                "login": "audit_vet",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )
        cls.farm = cls.env["daftar.farm"].create(
            {
                "name": "Audit Farm",
                "owner_id": cls.farmer.id,
                "vet_ids": [Command.link(cls.vet.id)],
                "bag_weight_kg": 50.0,
            }
        )
        cls.house = cls.env["daftar.house"].create({"name": "House A", "farm_id": cls.farm.id})
        cls.flock = cls.env["daftar.flock"].create(
            {
                "name": "Cycle A",
                "house_id": cls.house.id,
                "initial_bird_count": 1000,
                "start_date": fields.Date.today() - timedelta(days=10),
            }
        )

    def test_nullable_metrics_vs_explicit_zero(self):
        # Missing values stay provided=False
        log_missing = self.env["daftar.daily.log"].create({"flock_id": self.flock.id})
        self.assertFalse(log_missing.mortality_provided)
        self.assertFalse(log_missing.feed_provided)
        self.assertFalse(log_missing.water_provided)
        self.assertFalse(log_missing.temperature_provided)

        # Explicit zero mortality sets mortality_provided=True
        log_zero = self.env["daftar.daily.log"].create({"flock_id": self.flock.id, "mortality": 0})
        self.assertTrue(log_zero.mortality_provided)
        self.assertEqual(log_zero.mortality, 0)

    def test_feed_unit_normalization_and_bird_count_confirmed_only(self):
        log = self.env["daftar.daily.log"].create(
            {
                "flock_id": self.flock.id,
                "mortality": 25,
                "feed_qty": 3.0,
                "feed_unit": "bag",
            }
        )
        self.assertEqual(log.feed_kg_normalized, 150.0)
        # Draft log must NOT change flock live bird count
        self.assertEqual(self.flock.current_bird_count, 1000)

        log.action_confirm()
        self.assertEqual(self.flock.current_bird_count, 975)

        log_ton = self.env["daftar.daily.log"].create(
            {"flock_id": self.flock.id, "feed_qty": 1.2, "feed_unit": "ton"}
        )
        self.assertAlmostEqual(log_ton.feed_kg_normalized, 1200.0)

    def test_confirmed_log_audit_trail_and_immutability(self):
        log = self.env["daftar.daily.log"].with_user(self.farmer).create(
            {
                "flock_id": self.flock.id,
                "mortality": 10,
                "water_liters": 500.0,
            }
        )
        log.action_confirm()
        self.assertEqual(log.state, "confirmed")

        # Editing confirmed log without reason MUST fail
        with self.assertRaises(UserError):
            log.write({"mortality": 15})

        # Deleting confirmed log MUST fail (even for admin/superuser)
        with self.assertRaises(UserError):
            log.sudo().unlink()

        # Editing confirmed log WITH audit reason MUST succeed and record diff
        log.with_context(daftar_edit_reason="Recounted dead birds after morning shift").write(
            {"mortality": 15}
        )
        self.assertEqual(log.mortality, 15)
        self.assertEqual(len(log.audit_ids), 1)
        audit = log.audit_ids[0]
        self.assertEqual(audit.changed_by, self.farmer)
        self.assertEqual(audit.reason, "Recounted dead birds after morning shift")
        self.assertEqual(json.loads(audit.old_values_json), {"mortality": 10})
        self.assertEqual(json.loads(audit.new_values_json), {"mortality": 15})

        # Audit records themselves are append-only (cannot be modified or deleted)
        with self.assertRaises(UserError):
            audit.sudo().write({"reason": "Altered"})
        with self.assertRaises(UserError):
            audit.sudo().unlink()

    def test_age_based_temp_thresholds_and_vet_approval(self):
        # Default global threshold for day 10 should fall in Week 2 (8-14 days)
        t_day10 = self.env["daftar.temp.threshold"].get_threshold_for_age(10, self.farm.id)
        self.assertTrue(t_day10)
        self.assertTrue(t_day10.is_unvalidated_example)
        self.assertEqual(t_day10.age_min_days, 8)
        self.assertEqual(t_day10.age_max_days, 14)

        # Vet creates farm-specific override for days 8-14
        override = self.env["daftar.temp.threshold"].with_user(self.vet).create(
            {
                "name": "Farm Custom Week 2",
                "farm_id": self.farm.id,
                "age_min_days": 8,
                "age_max_days": 14,
                "min_temp_c": 26.5,
                "max_temp_c": 29.5,
            }
        )
        self.assertTrue(override.is_unvalidated_example)
        self.assertEqual(
            self.env["daftar.temp.threshold"].get_threshold_for_age(10, self.farm.id),
            override,
        )

        # Overlapping farm range MUST raise ValidationError
        with self.assertRaises(ValidationError):
            self.env["daftar.temp.threshold"].with_user(self.vet).create(
                {
                    "name": "Overlapping Range",
                    "farm_id": self.farm.id,
                    "age_min_days": 12,
                    "age_max_days": 16,
                    "min_temp_c": 25.0,
                    "max_temp_c": 28.0,
                }
            )

        # Farmer cannot approve threshold
        with self.assertRaises(AccessError):
            override.with_user(self.farmer).action_vet_approve()

        # Vet approves threshold -> is_unvalidated_example flips to False
        override.with_user(self.vet).action_vet_approve()
        self.assertFalse(override.is_unvalidated_example)
        self.assertEqual(override.approved_by_vet_id, self.vet)

    def test_pgvector_column_matches_gemini_embedding_2_dim(self):
        expected_dim = get_configured_embedding_dim()
        self.env.cr.execute(
            """
            SELECT format_type(a.atttypid, a.atttypmod)
            FROM pg_attribute a
            JOIN pg_class c ON a.attrelid = c.oid
            WHERE c.relname = 'daftar_kb_chunk'
              AND a.attname = 'embedding'
              AND NOT a.attisdropped
            """
        )
        row = self.env.cr.fetchone()
        self.assertIsNotNone(row, "pgvector 'embedding' column missing on daftar_kb_chunk")
        self.assertEqual(row[0], f"vector({expected_dim})")
