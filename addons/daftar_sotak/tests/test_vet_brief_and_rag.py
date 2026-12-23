import base64
import json
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import HttpCase, TransactionCase, tagged

from ..models.daftar_kb import get_configured_embedding_dim
from ..services import kb_rag


def _deterministic_embed_fn(texts, task_type="RETRIEVAL_DOCUMENT", output_dim=1536):
    """Deterministic unit-norm embedding helper for pgvector testing without network calls."""
    vectors = []
    for txt in texts:
        norm = kb_rag.normalize_arabic_text(txt)
        vec = [0.0] * output_dim
        # Map distinct domain concepts to orthogonal basis dimensions
        if any(k in norm for k in ("امان حيوي", "تطهير", "قدم", "biosecurity", "footbath")):
            vec[0] = 1.0
        if any(k in norm for k in ("اموكسيسيلين", "مضاد حيوي", "جرع", "amoxicillin", "antibiotic", "dose")):
            vec[1] = 1.0
        if any(k in norm for k in ("تحصين", "لقاح", "vaccine", "vaccination")):
            vec[2] = 1.0
        if any(k in norm for k in ("تهويه", "مراوح", "ventilation")):
            vec[3] = 1.0
        if sum(vec) == 0.0:
            vec[4] = 1.0
        vectors.append(kb_rag.normalize_vector(vec))
    return vectors


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarVetBriefAndRag(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        group_user = cls.env.ref("base.group_user")
        group_farmer = cls.env.ref("daftar_sotak.group_daftar_farmer")
        group_vet = cls.env.ref("daftar_sotak.group_daftar_vet")
        group_admin = cls.env.ref("daftar_sotak.group_daftar_admin")

        cls.farmer_1 = Users.create(
            {
                "name": "P2A Farmer One",
                "login": "p2a_farmer_1",
                "password": "p2a_password_123",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.farmer_2 = Users.create(
            {
                "name": "P2A Farmer Two",
                "login": "p2a_farmer_2",
                "password": "p2a_password_123",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.vet_1 = Users.create(
            {
                "name": "P2A Vet Assigned",
                "login": "p2a_vet_1",
                "password": "p2a_password_123",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )
        cls.vet_2 = Users.create(
            {
                "name": "P2A Vet Unassigned",
                "login": "p2a_vet_2",
                "password": "p2a_password_123",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )
        cls.admin_user = Users.create(
            {
                "name": "P2A Admin",
                "login": "p2a_admin",
                "password": "p2a_password_123",
                "group_ids": [Command.set([group_user.id, group_admin.id])],
            }
        )

        cls.farm_1 = cls.env["daftar.farm"].create(
            {
                "name": "مزرعة النيل",
                "owner_id": cls.farmer_1.id,
                "vet_ids": [Command.link(cls.vet_1.id)],
                "bag_weight_kg": 50.0,
            }
        )
        cls.farm_2 = cls.env["daftar.farm"].create(
            {
                "name": "مزرعة الدلتا",
                "owner_id": cls.farmer_2.id,
                "vet_ids": [Command.link(cls.vet_2.id)],
                "bag_weight_kg": 50.0,
            }
        )
        cls.house_1 = cls.env["daftar.house"].create({"name": "عنبر 1", "farm_id": cls.farm_1.id})
        cls.flock_1 = cls.env["daftar.flock"].create(
            {
                "name": "دورة النيل 1",
                "house_id": cls.house_1.id,
                "start_date": date.today() - timedelta(days=19),
                "initial_bird_count": 10000,
                "state": "active",
            }
        )

        # Create 3 confirmed daily logs + 1 draft log (draft must NOT affect DB brief metrics!)
        today = date.today()
        d1 = cls.env["daftar.daily.log"].create(
            {
                "flock_id": cls.flock_1.id,
                "entry_date": today - timedelta(days=2),
                "mortality": 10,
                "mortality_provided": True,
                "feed_qty": 10,
                "feed_unit": "bag",
                "feed_provided": True,
                "water_liters": 1000.0,
                "water_provided": True,
                "temperature_c": 26.0,
                "temperature_provided": True,
            }
        )
        d1.action_confirm()

        d2 = cls.env["daftar.daily.log"].create(
            {
                "flock_id": cls.flock_1.id,
                "entry_date": today - timedelta(days=1),
                "mortality": 12,
                "mortality_provided": True,
                "feed_qty": 10,
                "feed_unit": "bag",
                "feed_provided": True,
                "water_liters": 980.0,
                "water_provided": True,
                "temperature_c": 26.5,
                "temperature_provided": True,
            }
        )
        d2.action_confirm()

        d3 = cls.env["daftar.daily.log"].create(
            {
                "flock_id": cls.flock_1.id,
                "entry_date": today,
                "mortality": 45,
                "mortality_provided": True,
                "feed_qty": 7,
                "feed_unit": "bag",
                "feed_provided": True,
                "water_liters": 700.0,
                "water_provided": True,
                "temperature_c": 31.5,
                "temperature_provided": True,
                "transcript_ar": "النهاردة النافق زاد لخمسة وأربعين والحرارة عالية",
                "notes": "خمول ملحوظ في العنبر",
            }
        )
        att = cls.env["ir.attachment"].create(
            {
                "name": "farmer_note.webm",
                "type": "binary",
                "datas": base64.b64encode(b"FAKE_WEBM_AUDIO_DATA"),
                "mimetype": "audio/webm",
                "res_model": "daftar.daily.log",
                "res_id": d3.id,
            }
        )
        d3.write({"audio_attachment_id": att.id})
        d3.action_confirm()
        cls.latest_log = d3

        # Unconfirmed draft log (must be excluded from confirmed numbers)
        cls.env["daftar.daily.log"].create(
            {
                "flock_id": cls.flock_1.id,
                "entry_date": today,
                "state": "pending_review",
                "mortality": 999,
                "mortality_provided": True,
            }
        )

        # Knowledge Base documents
        cls.doc_global_bio = cls.env["daftar.kb.document"].with_user(cls.admin_user).create(
            {
                "title": "دليل الأمان الحيوي القياسي",
                "doc_type": "biosecurity",
                "scope": "global",
                "is_vet_approved": True,
                "raw_text_content": (
                    "صفحة الغلاف: مقدمة عامة عن المزرعة.\n---PAGE---\n"
                    "إجراءات الأمان الحيوي عند دخول العنبر: يجب استخدام حوض تطهير القدم بمطهر معتمد وتغيير الأحذية والملابس قبل الدخول."
                ),
            }
        )
        cls.doc_global_bio.action_index_document(embed_fn=_deterministic_embed_fn)

        cls.doc_farm1_drug_unapproved = cls.env["daftar.kb.document"].with_user(cls.vet_1).create(
            {
                "title": "مسودة بروتوكول مضاد حيوي غير معتمد",
                "doc_type": "veterinary_protocol",
                "scope": "farm_specific",
                "farm_id": cls.farm_1.id,
                "is_vet_approved": False,
                "raw_text_content": (
                    "جرعة أموكسيسيلين المقترحة في المسودة هي 20 مجم/كجم وزن حي في مياه الشرب لمدة 5 أيام."
                ),
            }
        )
        cls.doc_farm1_drug_unapproved.action_index_document(embed_fn=_deterministic_embed_fn)

        cls.doc_farm2_private = cls.env["daftar.kb.document"].with_user(cls.vet_2).create(
            {
                "title": "بروتوكول التهوية الخاص بمزرعة الدلتا",
                "doc_type": "sop",
                "scope": "farm_specific",
                "farm_id": cls.farm_2.id,
                "is_vet_approved": True,
                "raw_text_content": (
                    "تعليمات التهوية الخاصة بمزرعة الدلتا: تشغيل مراوح السحب بسرعة 70% عند عمر 20 يوم."
                ),
            }
        )
        cls.doc_farm2_private.action_index_document(embed_fn=_deterministic_embed_fn)

    def test_01_vet_brief_db_numbers_trends_alerts_audio_and_farmer_blocked(self):
        # Farmer CANNOT generate or read Vet Pre-Visit Brief
        with self.assertRaises(AccessError):
            self.env["daftar.vet.brief"].with_user(self.farmer_1).generate_for_flock(self.flock_1.id)

        # Unassigned Vet CANNOT access Farm 1's flock
        with self.assertRaises(AccessError):
            self.env["daftar.vet.brief"].with_user(self.vet_2).generate_for_flock(self.flock_1.id)

        # Assigned Vet generates Vet Pre-Visit Brief
        brief = self.env["daftar.vet.brief"].with_user(self.vet_1).generate_for_flock(self.flock_1.id, window_days=7)
        payload = brief.get_parsed_metrics()

        # Confirmed mortality = 10 + 12 + 45 = 67 (draft 999 excluded!)
        self.assertEqual(payload["source"], "database_orm")
        self.assertEqual(payload["flock"]["total_confirmed_mortality"], 67)
        self.assertEqual(payload["flock"]["current_bird_count"], 10000 - 67)
        self.assertEqual(payload["kpis"]["window_mortality"], 67)
        self.assertEqual(payload["kpis"]["confirmed_logs_in_window"], 3)

        # Multi-day trends: mortality jumped 11 avg -> 45 (up); feed dropped 500 -> 350 (down)
        self.assertEqual(payload["trends"]["mortality"]["direction"], "up")
        self.assertEqual(payload["trends"]["feed_kg"]["direction"], "down")
        self.assertEqual(payload["trends"]["water_liters"]["direction"], "down")
        self.assertEqual(payload["trends"]["temperature_c"]["direction"], "up")

        # Deterministic alerts generated on d3 are linked
        self.assertTrue(len(brief.open_alert_ids) >= 1)
        # Farmer audio recording is linked with access-checked playback URL
        self.assertEqual(len(payload["audio_items"]), 1)
        self.assertEqual(
            payload["audio_items"][0]["audio_url"],
            f"/daftar/audio/{self.latest_log.audio_attachment_id.id}",
        )
        self.assertIn("النظام لا يقدم أي تشخيص", brief.safety_notice_ar)

    def test_02_kb_pgvector_indexing_and_mandatory_citations(self):
        # Verify pgvector column actually stored vector(dim) on chunks
        chunks = self.doc_global_bio.chunk_ids
        self.assertEqual(self.doc_global_bio.index_status, "indexed")
        self.assertEqual(self.doc_global_bio.page_count, 2)
        self.assertTrue(len(chunks) >= 2)

        self.env.cr.execute(
            "SELECT count(*) FROM daftar_kb_chunk WHERE document_id = %s AND embedding IS NOT NULL",
            (self.doc_global_bio.id,),
        )
        embedded_count = self.env.cr.fetchone()[0]
        self.assertEqual(embedded_count, len(chunks))

        # Farmer asks biosecurity question -> grounded answer from page 2 with doc title + page number
        res = self.env["daftar.kb.document"].with_user(self.farmer_1).ask_knowledge_base(
            question="ما هي إجراءات الأمان الحيوي وحوض تطهير القدم عند دخول العنبر؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertEqual(res["source_type"], "kb_rag")
        self.assertTrue(res["answered_from_kb"])
        self.assertFalse(res["safety_refusal_triggered"])
        self.assertTrue(len(res["citations"]) >= 1)
        self.assertEqual(res["citations"][0]["document_title"], "دليل الأمان الحيوي القياسي")
        self.assertEqual(res["citations"][0]["page_number"], 2)
        self.assertIn("دليل الأمان الحيوي القياسي", res["answer"])
        self.assertIn("صفحة 2", res["answer"])

    def test_03_kb_scope_isolation_and_no_evidence_refusal(self):
        # Farmer 1 asks about Farm 2's private ventilation SOP -> MUST NOT see Farm 2 doc; must refuse!
        res = self.env["daftar.kb.document"].with_user(self.farmer_1).ask_knowledge_base(
            question="ما هي تعليمات التهوية ومراوح السحب الخاصة بمزرعة الدلتا؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertEqual(res["source_type"], "no_evidence")
        self.assertFalse(res["answered_from_kb"])
        self.assertEqual(res["citations"], [])
        self.assertNotIn("70%", res["answer"])

    def test_04_flock_numbers_come_from_db_never_rag(self):
        # Farmer 1 asks for flock numbers -> routed strictly to DB ORM query, NOT RAG
        res = self.env["daftar.kb.document"].with_user(self.farmer_1).ask_knowledge_base(
            question="كم العدد الحي الحالي وإجمالي النافق في الدورة؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertEqual(res["source_type"], "database")
        self.assertFalse(res["answered_from_kb"])
        self.assertEqual(res["citations"], [])
        self.assertIn("9,933", res["answer"])
        self.assertIn("67", res["answer"])
        self.assertNotIn("999", res["answer"])

    def test_05_drug_dose_safety_farmer_blocked_and_vet_approved_verbatim_only(self):
        # 1. Farmer asks for antibiotic dose -> HARD REFUSAL
        res_farmer = self.env["daftar.kb.document"].with_user(self.farmer_1).ask_knowledge_base(
            question="ما هي جرعة مضاد حيوي أموكسيسيلين للدواجن؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertEqual(res_farmer["source_type"], "safety_refusal")
        self.assertTrue(res_farmer["safety_refusal_triggered"])
        self.assertFalse(res_farmer["answered_from_kb"])
        self.assertFalse(res_farmer["quoted_drug_info_shown"])
        self.assertNotIn("20", res_farmer["answer"])

        # 2. Vet asks while document is NOT vet-approved -> REFUSED
        res_vet_unapproved = self.env["daftar.kb.document"].with_user(self.vet_1).ask_knowledge_base(
            question="ما هي جرعة مضاد حيوي أموكسيسيلين في البروتوكول؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertEqual(res_vet_unapproved["source_type"], "safety_refusal")
        self.assertTrue(res_vet_unapproved["safety_refusal_triggered"])
        self.assertFalse(res_vet_unapproved["quoted_drug_info_shown"])
        self.assertNotIn("20 مجم/كجم", res_vet_unapproved["answer"])

        # 3. Vet approves the document -> Vet gets VERBATIM quote + document title + page number
        self.doc_farm1_drug_unapproved.with_user(self.vet_1).action_vet_approve_document()
        res_vet_approved = self.env["daftar.kb.document"].with_user(self.vet_1).ask_knowledge_base(
            question="ما هي جرعة مضاد حيوي أموكسيسيلين في البروتوكول؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertEqual(res_vet_approved["source_type"], "kb_rag")
        self.assertTrue(res_vet_approved["answered_from_kb"])
        self.assertTrue(res_vet_approved["quoted_drug_info_shown"])
        self.assertIn("«", res_vet_approved["answer"])
        self.assertIn("20 مجم/كجم", res_vet_approved["answer"])
        self.assertIn("مسودة بروتوكول مضاد حيوي غير معتمد", res_vet_approved["answer"])
        self.assertIn("صفحة 1", res_vet_approved["answer"])

        # 4. Even AFTER vet approves the drug doc, Farmer MUST STILL BE BLOCKED!
        res_farmer_after = self.env["daftar.kb.document"].with_user(self.farmer_1).ask_knowledge_base(
            question="ما هي جرعة مضاد حيوي أموكسيسيلين؟",
            embed_fn=_deterministic_embed_fn,
        )
        self.assertTrue(res_farmer_after["safety_refusal_triggered"])
        self.assertFalse(res_farmer_after["quoted_drug_info_shown"])
        self.assertNotIn("20 مجم/كجم", res_farmer_after["answer"])

        # 5. Audit log recorded all queries
        qlog = self.env["daftar.kb.query.log"].sudo().browse(res_vet_approved["query_log_id"])
        self.assertEqual(qlog.user_role, "vet")
        self.assertTrue(qlog.quoted_drug_info_shown)
        parsed_cits = json.loads(qlog.citations_json)
        self.assertEqual(parsed_cits[0]["page_number"], 1)


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarPart2AHttpRoutes(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        group_farmer = cls.env.ref("daftar_sotak.group_daftar_farmer")
        group_vet = cls.env.ref("daftar_sotak.group_daftar_vet")
        group_user = cls.env.ref("base.group_user")

        cls.farmer = cls.env["res.users"].create(
            {
                "name": "HTTP P2A Farmer",
                "login": "http_p2a_farmer",
                "password": "http_p2a_password",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.vet = cls.env["res.users"].create(
            {
                "name": "HTTP P2A Vet",
                "login": "http_p2a_vet",
                "password": "http_p2a_password",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )
        cls.farm = cls.env["daftar.farm"].create(
            {
                "name": "HTTP Farm P2A",
                "owner_id": cls.farmer.id,
                "vet_ids": [Command.link(cls.vet.id)],
            }
        )
        cls.house = cls.env["daftar.house"].create({"name": "House P2A", "farm_id": cls.farm.id})
        cls.flock = cls.env["daftar.flock"].create(
            {
                "name": "HTTP Flock P2A",
                "house_id": cls.house.id,
                "start_date": date.today() - timedelta(days=12),
                "initial_bird_count": 3000,
                "state": "active",
            }
        )

    def test_vet_brief_and_kb_http_rbac(self):
        # Farmer is FORBIDDEN (403) from Vet Pre-Visit Brief routes
        self.authenticate("http_p2a_farmer", "http_p2a_password")
        resp_f_brief = self.url_open("/daftar/vet-brief")
        self.assertEqual(resp_f_brief.status_code, 403)
        resp_f_detail = self.url_open(f"/daftar/vet-brief/flock/{self.flock.id}")
        self.assertEqual(resp_f_detail.status_code, 403)

        # Farmer CAN view /daftar/kb (read-only Q&A)
        resp_f_kb = self.url_open("/daftar/kb")
        self.assertEqual(resp_f_kb.status_code, 200)
        self.assertIn("قاعدة المعرفة والمستندات", resp_f_kb.text)

        # Assigned Vet CAN open Vet Pre-Visit Brief index & flock detail
        self.authenticate("http_p2a_vet", "http_p2a_password")
        resp_v_brief = self.url_open("/daftar/vet-brief")
        self.assertEqual(resp_v_brief.status_code, 200)
        self.assertIn("HTTP Flock P2A", resp_v_brief.text)

        resp_v_detail = self.url_open(f"/daftar/vet-brief/flock/{self.flock.id}")
        self.assertEqual(resp_v_detail.status_code, 200)
        self.assertIn("أرقام الدورة (من قاعدة البيانات فقط)", resp_v_detail.text)
