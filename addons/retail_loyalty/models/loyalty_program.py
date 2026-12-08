from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL


class LoyaltyProgram(models.Model):
    _inherit = "loyalty.program"

    retail_managed = fields.Boolean(string="Розничная программа", copy=False)
    retail_account_version = fields.Integer(copy=False)
    retail_rule_ids = fields.One2many(
        "retail.loyalty.rule.version",
        "program_id",
        string="Версии розничных правил",
        groups="point_of_sale.group_pos_manager",
    )

    @api.constrains("retail_managed", "program_type", "active", "company_id", "currency_id")
    def _check_retail_program(self):
        for program in self.filtered("retail_managed"):
            if (
                program.active
                or program.program_type != "loyalty"
                or not program.company_id
                or program.currency_id != program.company_id.currency_id
            ):
                raise ValidationError(_(
                    "Для розничной программы укажите компанию и её валюту. "
                    "Программа должна иметь тип «Карта лояльности» и управляться через кассу."
                ))

    def write(self, vals):
        if self.filtered("retail_managed") and (
            vals.get("retail_managed") is False
            or {"company_id", "currency_id", "program_type"} & vals.keys()
        ):
            raise ValidationError(_("Компания, валюта и тип розничной программы определяются при создании."))
        return super().write(vals)

    def _retail_rule_at(self, at):
        self.ensure_one()
        if not self.retail_managed:
            return self.env["retail.loyalty.rule.version"]
        rule = self.env["retail.loyalty.rule.version"].search([
            ("program_id", "=", self.id),
            ("effective_from", "<=", at),
        ], order="effective_from desc", limit=1)
        if rule.effective_until and rule.effective_until <= fields.Datetime.to_datetime(at):
            return self.env["retail.loyalty.rule.version"]
        return rule

    def _retail_find_card(self, partner, create=False):
        self.ensure_one()
        cards = self.env["loyalty.card"].sudo()
        domain = [("program_id", "=", self.id), ("partner_id", "=", partner.id)]
        card = cards.search(domain, limit=1)
        if card or not create:
            return card
        # A concurrent first purchase must retry with a snapshot that can see the new card.
        self.env.cr.execute(SQL(
            "UPDATE loyalty_program SET retail_account_version = retail_account_version + 1 WHERE id = %s",
            self.id,
        ))
        return cards.search(domain, limit=1) or cards.with_context(loyalty_no_mail=True).create({
            "program_id": self.id,
            "partner_id": partner.id,
        })


class RetailLoyaltyRuleVersion(models.Model):
    _name = "retail.loyalty.rule.version"
    _description = "Версия правил розничной лояльности"
    _order = "effective_from desc, id desc"
    _rec_name = "effective_from"

    program_id = fields.Many2one("loyalty.program", required=True, index=True, ondelete="restrict")
    company_id = fields.Many2one(related="program_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="program_id.currency_id")
    effective_from = fields.Datetime(string="Действует с", required=True)
    effective_until = fields.Datetime(string="Действует до")
    earning_rate = fields.Float(string="Баллов за единицу валюты", required=True, digits=(12, 4))
    point_value = fields.Monetary(string="Скидка за балл", required=True)
    minimum_points = fields.Integer(string="Минимум баллов для скидки", required=True, default=1)
    segment_min_purchases = fields.Integer(string="Покупок для предложения", required=True, default=2)
    segment_days = fields.Integer(string="Период сегмента, дней", required=True, default=90)
    segment_discount_percent = fields.Float(string="Скидка для сегмента, %", digits=(5, 2))
    segment_max_uses = fields.Integer(string="Общий лимит применений")
    segment_reservation_version = fields.Integer(copy=False)

    _unique_effective_from = models.Constraint(
        "UNIQUE(program_id, effective_from)",
        "У программы уже есть версия с этой датой начала.",
    )
    _valid_amounts = models.Constraint(
        "CHECK(earning_rate >= 0 AND point_value > 0 AND minimum_points > 0)",
        "Ставка начисления должна быть неотрицательной, стоимость балла и порог положительными.",
    )
    _valid_period = models.Constraint(
        "CHECK(effective_until IS NULL OR effective_until > effective_from)",
        "Дата окончания должна быть позже даты начала.",
    )
    _valid_segment_settings = models.Constraint(
        "CHECK(segment_min_purchases > 0 AND segment_days > 0 "
        "AND segment_discount_percent BETWEEN 0 AND 100 AND segment_max_uses >= 0)",
        "Порог и период должны быть положительными. Скидка должна быть от 0 до 100%, а лимит неотрицательным.",
    )

    @api.constrains("program_id")
    def _check_program(self):
        if any(not rule.program_id.retail_managed or not rule.company_id for rule in self):
            raise ValidationError(_("Версии можно создавать только для розничных программ."))

    def write(self, vals):
        if any(rule.effective_from <= fields.Datetime.now() for rule in self):
            raise ValidationError(_("Создайте новую версию, чтобы изменить действующие или прошлые правила."))
        return super().write(vals)

    def _retail_lock_offer(self):
        self.ensure_one()
        self.env.cr.execute(SQL(
            "UPDATE retail_loyalty_rule_version SET segment_reservation_version = segment_reservation_version + 1 "
            "WHERE id = %s",
            self.id,
        ))

    @api.ondelete(at_uninstall=False)
    def _unlink_only_future_rules(self):
        if any(rule.effective_from <= fields.Datetime.now() for rule in self):
            raise ValidationError(_("Действующие и прошлые версии правил сохраняются для истории."))
