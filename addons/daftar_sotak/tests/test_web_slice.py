import base64
from datetime import date, timedelta

from odoo.tests.common import HttpCase, tagged


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarWebSlice(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        group_farmer = cls.env.ref("daftar_sotak.group_daftar_farmer")
        group_vet = cls.env.ref("daftar_sotak.group_daftar_vet")
        group_base_user = cls.env.ref("base.group_user")

        cls.farmer_1 = cls.env["res.users"].create(
            {
                "name": "Web Farmer One",
                "login": "web_farmer_1",
                "password": "web_password_123",
                "group_ids": [(6, 0, [group_base_user.id, group_farmer.id])],
            }
        )
        cls.farmer_2 = cls.env["res.users"].create(
            {
                "name": "Web Farmer Two",
                "login": "web_farmer_2",
                "password": "web_password_123",
                "group_ids": [(6, 0, [group_base_user.id, group_farmer.id])],
            }
        )
        cls.vet = cls.env["res.users"].create(
            {
                "name": "Web Vet",
                "login": "web_vet",
                "password": "web_password_123",
                "group_ids": [(6, 0, [group_base_user.id, group_vet.id])],
            }
        )

        cls.farm_1 = cls.env["daftar.farm"].create(
            {
                "name": "Web Farm Alpha",
                "owner_id": cls.farmer_1.id,
                "vet_ids": [(6, 0, [cls.vet.id])],
            }
        )
        cls.house_1 = cls.env["daftar.house"].create(
            {"name": "Web House 1", "farm_id": cls.farm_1.id}
        )
        cls.flock_1 = cls.env["daftar.flock"].create(
            {
                "name": "Web Flock 1",
                "house_id": cls.house_1.id,
                "start_date": date.today() - timedelta(days=10),
                "initial_bird_count": 5000,
                "state": "active",
            }
        )
        cls.log_1 = cls.env["daftar.daily.log"].create(
            {
                "flock_id": cls.flock_1.id,
                "entry_date": date.today(),
                "state": "pending_review",
                "entry_source": "voice",
                "mortality": 4,
                "mortality_provided": True,
                "transcript_ar": "النهاردة النافق أربعة",
            }
        )
        att = cls.env["ir.attachment"].create(
            {
                "name": "sample.webm",
                "type": "binary",
                "datas": base64.b64encode(b"AUDIO_STREAM_BYTES_123"),
                "mimetype": "audio/webm",
                "res_model": "daftar.daily.log",
                "res_id": cls.log_1.id,
            }
        )
        cls.log_1.write({"audio_attachment_id": att.id})

    def test_routes_render_and_isolate_across_farmers(self):
        # Unauthenticated /daftar redirects to /daftar/login
        resp = self.url_open("/daftar", allow_redirects=False)
        self.assertIn(resp.status_code, (302, 303))
        self.assertIn("/daftar/login", resp.headers.get("Location", ""))

        # Login page loads cleanly
        resp_login = self.url_open("/daftar/login")
        self.assertEqual(resp_login.status_code, 200)
        self.assertIn("دفتر بصوتك", resp_login.text)

        # Authenticate as farmer_1
        self.authenticate("web_farmer_1", "web_password_123")

        resp_dash = self.url_open("/daftar/dashboard")
        self.assertEqual(resp_dash.status_code, 200)
        self.assertIn("Web Flock 1", resp_dash.text)

        resp_voice = self.url_open("/daftar/voice-entry")
        self.assertEqual(resp_voice.status_code, 200)
        self.assertIn("تسجيل يومي بصوتك", resp_voice.text)

        resp_review = self.url_open(f"/daftar/entries/{self.log_1.id}/review")
        self.assertEqual(resp_review.status_code, 200)
        self.assertIn("النهاردة النافق أربعة", resp_review.text)

        resp_alerts = self.url_open("/daftar/alerts")
        self.assertEqual(resp_alerts.status_code, 200)

        # Owner can stream own audio attachment
        resp_audio = self.url_open(f"/daftar/audio/{self.log_1.audio_attachment_id.id}")
        self.assertEqual(resp_audio.status_code, 200)
        self.assertEqual(resp_audio.content, b"AUDIO_STREAM_BYTES_123")

        # Farmer 2 CANNOT view Farmer 1's review page OR audio attachment
        self.authenticate("web_farmer_2", "web_password_123")
        resp_f2_review = self.url_open(f"/daftar/entries/{self.log_1.id}/review")
        self.assertEqual(resp_f2_review.status_code, 404)

        resp_f2_audio = self.url_open(f"/daftar/audio/{self.log_1.audio_attachment_id.id}")
        self.assertEqual(resp_f2_audio.status_code, 404)

        # Assigned Vet CAN access Farmer 1's review page and audio
        self.authenticate("web_vet", "web_password_123")
        resp_vet_review = self.url_open(f"/daftar/entries/{self.log_1.id}/review")
        self.assertEqual(resp_vet_review.status_code, 200)
        resp_vet_audio = self.url_open(f"/daftar/audio/{self.log_1.audio_attachment_id.id}")
        self.assertEqual(resp_vet_audio.status_code, 200)
        self.assertEqual(resp_vet_audio.content, b"AUDIO_STREAM_BYTES_123")
