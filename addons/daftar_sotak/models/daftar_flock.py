from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class DaftarFlock(models.Model):
    _name = "daftar.flock"
    _description = "Poultry Flock Cycle (دورة دواجن)"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "start_date desc, id desc"

    name = fields.Char(string="Flock Name / اسم الدورة", required=True, tracking=True)
    house_id = fields.Many2one(
        "daftar.house",
        string="House / العنبر",
        required=True,
        ondelete="restrict",
        index=True,
    )
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        related="house_id.farm_id",
        store=True,
        readonly=True,
        index=True,
    )
    breed = fields.Char(string="Breed / السلالة")
    start_date = fields.Date(
        string="Placement Date / تاريخ التسكين",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    initial_bird_count = fields.Integer(
        string="Initial Bird Count / العدد عند التسكين",
        required=True,
        tracking=True,
    )
    age_days = fields.Integer(
        string="Age (Days) / العمر بالأيام",
        compute="_compute_age_days",
    )
    total_confirmed_mortality = fields.Integer(
        string="Total Confirmed Mortality / إجمالي النافق المؤكد",
        compute="_compute_bird_counts",
        store=True,
    )
    current_bird_count = fields.Integer(
        string="Current Live Birds / العدد الحي الحالي",
        compute="_compute_bird_counts",
        store=True,
    )
    state = fields.Selection(
        [
            ("active", "Active / نشطة"),
            ("closed", "Closed / منتهية"),
        ],
        string="Status / الحالة",
        default="active",
        required=True,
        tracking=True,
    )
    log_ids = fields.One2many("daftar.daily.log", "flock_id", string="Daily Logs / السجلات اليومية")
    alert_ids = fields.One2many("daftar.alert", "flock_id", string="Alerts / التنبيهات")
    is_demo_data = fields.Boolean(string="Synthetic Demo Data / بيانات تجريبية", default=False)

    @api.depends("start_date")
    def _compute_age_days(self):
        today = fields.Date.context_today(self)
        for flock in self:
            flock.age_days = flock.get_age_days_on(today)

    def get_age_days_on(self, target_date):
        self.ensure_one()
        if not self.start_date or not target_date:
            return 0
        delta = (target_date - self.start_date).days
        return max(delta, 0)

    @api.depends(
        "initial_bird_count",
        "log_ids.state",
        "log_ids.mortality",
        "log_ids.mortality_provided",
    )
    def _compute_bird_counts(self):
        for flock in self:
            confirmed_logs = flock.log_ids.filtered(
                lambda l: l.state == "confirmed" and l.mortality_provided
            )
            total_dead = sum(confirmed_logs.mapped("mortality"))
            flock.total_confirmed_mortality = total_dead
            flock.current_bird_count = flock.initial_bird_count - total_dead

    @api.constrains("initial_bird_count")
    def _check_initial_bird_count(self):
        for flock in self:
            if flock.initial_bird_count <= 0:
                raise ValidationError(
                    _("Initial bird count must be greater than zero. / العدد عند التسكين يجب أن يكون أكبر من صفر.")
                )
