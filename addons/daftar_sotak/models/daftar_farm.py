from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class DaftarFarm(models.Model):
    _name = "daftar.farm"
    _description = "Poultry Farm (مزرعة دواجن)"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(string="Farm Name / اسم المزرعة", required=True, tracking=True)
    code = fields.Char(string="Farm Code / كود المزرعة", copy=False)
    governorate = fields.Char(string="Governorate / المحافظة")
    owner_id = fields.Many2one(
        "res.users",
        string="Farmer / المربي",
        required=True,
        default=lambda self: self.env.user,
        tracking=True,
        index=True,
    )
    vet_ids = fields.Many2many(
        "res.users",
        "daftar_farm_vet_rel",
        "farm_id",
        "user_id",
        string="Assigned Veterinarians / الأطباء البيطريون المعينون",
    )
    bag_weight_kg = fields.Float(
        string="Feed Bag Weight (kg) / وزن شيكارة العلف (كجم)",
        default=50.0,
        required=True,
        help="Used to normalize feed entered in bags (شيكارة) to kilograms.",
    )
    house_ids = fields.One2many("daftar.house", "farm_id", string="Houses / العنابر")
    house_count = fields.Integer(compute="_compute_house_count", string="House Count")
    is_demo_data = fields.Boolean(
        string="Synthetic Demo Data / بيانات تجريبية",
        default=False,
        index=True,
    )
    active = fields.Boolean(default=True)

    @api.depends("house_ids")
    def _compute_house_count(self):
        for farm in self:
            farm.house_count = len(farm.house_ids)

    @api.constrains("bag_weight_kg")
    def _check_bag_weight_kg(self):
        for farm in self:
            if farm.bag_weight_kg <= 0:
                raise ValidationError(
                    _("Feed bag weight must be greater than zero. / وزن شيكارة العلف يجب أن يكون أكبر من صفر.")
                )


class DaftarHouse(models.Model):
    _name = "daftar.house"
    _description = "Poultry House (عنبر)"
    _order = "farm_id, name"

    name = fields.Char(string="House Name / اسم العنبر", required=True)
    code = fields.Char(string="House Code / كود العنبر")
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        required=True,
        ondelete="cascade",
        index=True,
    )
    capacity = fields.Integer(string="Bird Capacity / السعة القصوى", default=0)
    spoken_aliases = fields.Char(
        string="Spoken Arabic Aliases / الأسماء المنطوقة",
        help="Comma-separated aliases farmers use in voice notes (e.g., عنبر واحد, العنبر البحري).",
    )
    flock_ids = fields.One2many("daftar.flock", "house_id", string="Flocks / الدورات")
    active_flock_id = fields.Many2one(
        "daftar.flock",
        string="Active Flock / الدورة الحالية",
        compute="_compute_active_flock_id",
    )
    is_demo_data = fields.Boolean(string="Synthetic Demo Data / بيانات تجريبية", default=False)
    active = fields.Boolean(default=True)

    @api.depends("flock_ids.state", "flock_ids.start_date")
    def _compute_active_flock_id(self):
        for house in self:
            active_flocks = house.flock_ids.filtered(lambda f: f.state == "active").sorted(
                key=lambda f: f.start_date or fields.Date.today(), reverse=True
            )
            house.active_flock_id = active_flocks[:1]

    @api.constrains("capacity")
    def _check_capacity(self):
        for house in self:
            if house.capacity < 0:
                raise ValidationError(
                    _("House capacity cannot be negative. / سعة العنبر لا يمكن أن تكون سالبة.")
                )
