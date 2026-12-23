import base64
from datetime import date, timedelta

from odoo import Command
from odoo.tests.common import HttpCase, tagged


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarPart2BPages(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        group_user = cls.env.ref("base.group_user")
        group_farmer = cls.env.ref("daftar_sotak.group_daftar_farmer")
        group_vet = cls.env.ref("daftar_sotak.group_daftar_vet")

        cls.farmer_1 = Users.create(
            {
                "name": "P2B Farmer One",
                "login": "p2b_farmer_1",
                "password": "p2b_password_123",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.farmer_2 = Users.create(
            {
                "name": "P2B Farmer Two",
                "login": "p2b_farmer_2",
                "password": "p2b_password_123",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.vet_1 = Users.create(
            {
                "name": "P2B Vet Assigned",
                "login": "p2b_vet_1",
                "password": "p2b_password_123",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )
        cls.vet_2 = Users.create(
            {
                "name": "P2B Vet Unassigned",
                "login": "p2b_vet_2",
                "password": "p2b_password_123",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )

        cls.farm_1 = cls.env["daftar.farm"].create(
            {
                "name": "مزرعة الأمل P2B",
                "governorate": "الشرقية",
                "owner_id": cls.farmer_1.id,
                "vet_ids": [Command.link(cls.vet_1.id)],
                "bag_weight_kg": 50.0,
            }
        )
        cls.farm_2 = cls.env["daftar.farm"].create(
            {
                "name": "مزرعة الفجر P2B",
                "governorate": "الدقهلية",
                "owner_id": cls.farmer_2.id,
                "bag_weight_kg": 50.0,
            }
        )
        cls.house_1 = cls.env["daftar.house"].create(
            {
                "name": "عنبر 1 الأمل",
                "farm_id": cls.farm_1.id,
                "capacity": 6000,
                "spoken_aliases": "عنبر واحد، العنبر البحري",
            }
        )
        cls.house_2 = cls.env["daftar.house"].create(
            {
                "name": "عنبر 1 الفجر",
                "farm_id": cls.farm_2.id,
                "capacity": 4000,
            }
        )
        cls.flock_1 = cls.env["daftar.flock"].create(
            {
                "name": "دورة الأمل 1",
                "house_id": cls.house_1.id,
                "start_date": date.today() - timedelta(days=14),
                "initial_bird_count": 5000,
                "state": "active",
            }
        )
        cls.flock_2 = cls.env["daftar.flock"].create(
            {
                "name": "دورة الفجر 1",
                "house_id": cls.house_2.id,
                "start_date": date.today() - timedelta(days=7),
                "initial_bird_count": 3000,
                "state": "active",
            }
        )
        cls.log_1 = cls.env["daftar.daily.log"].create(
            {
                "flock_id": cls.flock_1.id,
                "entry_date": date.today(),
                "mortality": 8,
                "mortality_provided": True,
                "feed_qty": 6,
                "feed_unit": "bag",
                "feed_provided": True,
                "water_liters": 650.0,
                "water_provided": True,
                "temperature_c": 27.5,
                "temperature_provided": True,
                "transcript_ar": "عنبر واحد النافق تمانية",
            }
        )
        att = cls.env["ir.attachment"].create(
            {
                "name": "p2b_note.webm",
                "type": "binary",
                "datas": base64.b64encode(b"P2B_AUDIO"),
                "mimetype": "audio/webm",
                "res_model": "daftar.daily.log",
                "res_id": cls.log_1.id,
            }
        )
        cls.log_1.write({"audio_attachment_id": att.id})
        cls.log_1.action_confirm()
        # Trigger an audited edit so audit trail renders on Flock Detail
        cls.log_1.with_context(daftar_edit_reason="تصحيح عد النافق المسائي").write({"mortality": 9})

    def test_01_public_pages_accessible_without_login(self):
        resp_about = self.url_open("/daftar/about")
        self.assertEqual(resp_about.status_code, 200)
        self.assertIn("عن دفتر بصوتك", resp_about.text)

        resp_how = self.url_open("/daftar/how-it-works")
        self.assertEqual(resp_how.status_code, 200)
        self.assertIn("كيف يعمل دفتر بصوتك", resp_how.text)

        resp_contact = self.url_open("/daftar/contact")
        self.assertEqual(resp_contact.status_code, 200)
        self.assertIn("تواصل مع فريق دفتر بصوتك", resp_contact.text)

    def test_02_farms_and_flock_detail_isolation_and_content(self):
        # Farmer 1 sees Farm 1 & Flock 1 (including audio & audit trail), NOT Farm 2 / Flock 2
        self.authenticate("p2b_farmer_1", "p2b_password_123")
        resp_farms = self.url_open("/daftar/farms")
        self.assertEqual(resp_farms.status_code, 200)
        self.assertIn("مزرعة الأمل P2B", resp_farms.text)
        self.assertIn("عنبر واحد، العنبر البحري", resp_farms.text)
        self.assertNotIn("مزرعة الفجر P2B", resp_farms.text)

        resp_flock1 = self.url_open(f"/daftar/flocks/{self.flock_1.id}")
        self.assertEqual(resp_flock1.status_code, 200)
        self.assertIn("دورة الأمل 1", resp_flock1.text)
        self.assertIn("تصحيح عد النافق المسائي", resp_flock1.text)
        self.assertIn(f"/daftar/audio/{self.log_1.audio_attachment_id.id}", resp_flock1.text)

        # Cross-farm isolation: Farmer 1 gets 404 on Farm 2's flock
        resp_flock2 = self.url_open(f"/daftar/flocks/{self.flock_2.id}")
        self.assertEqual(resp_flock2.status_code, 404)

        # Assigned Vet CAN view Farm 1 & Flock 1 and sees Vet Brief shortcut
        self.authenticate("p2b_vet_1", "p2b_password_123")
        resp_vet_farms = self.url_open("/daftar/farms")
        self.assertEqual(resp_vet_farms.status_code, 200)
        self.assertIn("مزرعة الأمل P2B", resp_vet_farms.text)
        self.assertNotIn("مزرعة الفجر P2B", resp_vet_farms.text)

        resp_vet_flock1 = self.url_open(f"/daftar/flocks/{self.flock_1.id}")
        self.assertEqual(resp_vet_flock1.status_code, 200)
        self.assertIn(f"/daftar/vet-brief/flock/{self.flock_1.id}", resp_vet_flock1.text)

        # Unassigned Vet gets 404 on Farm 1's flock
        self.authenticate("p2b_vet_2", "p2b_password_123")
        resp_vet2_flock1 = self.url_open(f"/daftar/flocks/{self.flock_1.id}")
        self.assertEqual(resp_vet2_flock1.status_code, 404)
