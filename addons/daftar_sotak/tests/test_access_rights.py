from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "daftar_sotak")
class TestDaftarAccessRights(TransactionCase):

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
                "name": "Test Farmer 1",
                "login": "test_farmer_1",
                "email": "farmer1@test.local",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.farmer_2 = Users.create(
            {
                "name": "Test Farmer 2",
                "login": "test_farmer_2",
                "email": "farmer2@test.local",
                "group_ids": [Command.set([group_user.id, group_farmer.id])],
            }
        )
        cls.vet_1 = Users.create(
            {
                "name": "Test Vet 1",
                "login": "test_vet_1",
                "email": "vet1@test.local",
                "group_ids": [Command.set([group_user.id, group_vet.id])],
            }
        )
        cls.admin_user = Users.create(
            {
                "name": "Test Daftar Admin",
                "login": "test_daftar_admin",
                "email": "admin@test.local",
                "group_ids": [Command.set([group_user.id, group_admin.id])],
            }
        )

        cls.farm_1 = cls.env["daftar.farm"].create(
            {
                "name": "Farm 1",
                "owner_id": cls.farmer_1.id,
                "vet_ids": [Command.link(cls.vet_1.id)],
            }
        )
        cls.farm_2 = cls.env["daftar.farm"].create(
            {
                "name": "Farm 2",
                "owner_id": cls.farmer_2.id,
            }
        )

        cls.house_1 = cls.env["daftar.house"].create({"name": "House 1", "farm_id": cls.farm_1.id})
        cls.house_2 = cls.env["daftar.house"].create({"name": "House 2", "farm_id": cls.farm_2.id})

        cls.flock_1 = cls.env["daftar.flock"].create(
            {
                "name": "Flock 1",
                "house_id": cls.house_1.id,
                "initial_bird_count": 5000,
                "start_date": fields.Date.today(),
            }
        )
        cls.flock_2 = cls.env["daftar.flock"].create(
            {
                "name": "Flock 2",
                "house_id": cls.house_2.id,
                "initial_bird_count": 4000,
                "start_date": fields.Date.today(),
            }
        )

        cls.log_1 = cls.env["daftar.daily.log"].create(
            {"flock_id": cls.flock_1.id, "mortality": 5, "mortality_provided": True}
        )
        cls.log_2 = cls.env["daftar.daily.log"].create(
            {"flock_id": cls.flock_2.id, "mortality": 3, "mortality_provided": True}
        )

        cls.kb_global = cls.env["daftar.kb.document"].create(
            {
                "title": "Global Biosecurity SOP",
                "scope": "global",
                "uploaded_by": cls.admin_user.id,
                "is_vet_approved": True,
            }
        )
        cls.kb_farm_1 = cls.env["daftar.kb.document"].create(
            {
                "title": "Farm 1 Vaccination SOP",
                "scope": "farm_specific",
                "farm_id": cls.farm_1.id,
                "uploaded_by": cls.vet_1.id,
                "is_vet_approved": True,
            }
        )
        cls.kb_farm_2 = cls.env["daftar.kb.document"].create(
            {
                "title": "Farm 2 Private SOP",
                "scope": "farm_specific",
                "farm_id": cls.farm_2.id,
                "uploaded_by": cls.admin_user.id,
                "is_vet_approved": True,
            }
        )

    def test_farmer_isolation_farms_flocks_logs(self):
        farms = self.env["daftar.farm"].with_user(self.farmer_1).search([])
        self.assertEqual(farms, self.farm_1)

        with self.assertRaises(AccessError):
            self.farm_2.with_user(self.farmer_1).read(["name"])

        logs = self.env["daftar.daily.log"].with_user(self.farmer_1).search([])
        self.assertEqual(logs, self.log_1)

        with self.assertRaises(AccessError):
            self.log_2.with_user(self.farmer_1).read(["mortality"])

    def test_farmer_kb_readonly_global_and_own_farm_only(self):
        visible_docs = self.env["daftar.kb.document"].with_user(self.farmer_1).search([])
        self.assertIn(self.kb_global, visible_docs)
        self.assertIn(self.kb_farm_1, visible_docs)
        self.assertNotIn(self.kb_farm_2, visible_docs)

        # Farmer cannot read Farm 2 KB doc
        with self.assertRaises(AccessError):
            self.kb_farm_2.with_user(self.farmer_1).read(["title"])

        # Farmer is strictly read-only on KB documents
        with self.assertRaises(AccessError):
            self.kb_farm_1.with_user(self.farmer_1).write({"title": "Tampered"})
        with self.assertRaises(AccessError):
            self.env["daftar.kb.document"].with_user(self.farmer_1).create(
                {"title": "Unauthorized", "scope": "global"}
            )

    def test_farmer_no_access_to_vet_brief_and_readonly_thresholds(self):
        with self.assertRaises(AccessError):
            self.env["daftar.vet.brief"].with_user(self.farmer_1).search([])

        thresholds = self.env["daftar.temp.threshold"].with_user(self.farmer_1).search([])
        self.assertTrue(len(thresholds) > 0)
        with self.assertRaises(AccessError):
            thresholds[0].with_user(self.farmer_1).write({"min_temp_c": 10.0})

    def test_vet_assigned_farms_and_unassigned_isolation(self):
        vet_farms = self.env["daftar.farm"].with_user(self.vet_1).search([])
        self.assertEqual(vet_farms, self.farm_1)

        with self.assertRaises(AccessError):
            self.farm_2.with_user(self.vet_1).read(["name"])

        # Vet can read logs on Farm 1, cannot modify them
        self.assertEqual(self.log_1.with_user(self.vet_1).mortality, 5)
        with self.assertRaises(AccessError):
            self.log_1.with_user(self.vet_1).write({"mortality": 99})

        # Vet can create Vet Brief for Farm 1, but NOT for Farm 2
        brief = self.env["daftar.vet.brief"].with_user(self.vet_1).create({"flock_id": self.flock_1.id})
        self.assertEqual(brief.farm_id, self.farm_1)
        with self.assertRaises(AccessError):
            self.env["daftar.vet.brief"].with_user(self.vet_1).create({"flock_id": self.flock_2.id})

        # Vet can manage KB docs for Farm 1, but NOT for Farm 2
        doc = self.env["daftar.kb.document"].with_user(self.vet_1).create(
            {"title": "Vet Farm 1 Guide", "scope": "farm_specific", "farm_id": self.farm_1.id}
        )
        self.assertEqual(doc.farm_id, self.farm_1)
        with self.assertRaises(AccessError):
            self.env["daftar.kb.document"].with_user(self.vet_1).create(
                {"title": "Vet Unauthorized Farm 2", "scope": "farm_specific", "farm_id": self.farm_2.id}
            )

    def test_admin_sees_all_farms(self):
        admin_farms = self.env["daftar.farm"].with_user(self.admin_user).search([])
        self.assertIn(self.farm_1, admin_farms)
        self.assertIn(self.farm_2, admin_farms)
