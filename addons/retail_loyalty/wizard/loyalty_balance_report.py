from collections import defaultdict
from datetime import datetime, time, timedelta

from pytz import UTC, timezone

from odoo import _, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import float_round


class RetailLoyaltyBalanceReport(models.TransientModel):
    _name = "retail.loyalty.balance.report"
    _description = "Сводка розничных баллов на дату"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    program_id = fields.Many2one("loyalty.program", string="Программа", required=True,
                                 context={"active_test": False})
    as_of = fields.Date(string="Дата отчёта", required=True, default=fields.Date.context_today)
    currency_id = fields.Many2one(related="company_id.currency_id")
    issued_points = fields.Float(string="Начислено", digits=(16, 2), readonly=True)
    used_points = fields.Float(string="Списано за скидки", digits=(16, 2), readonly=True)
    refund_points = fields.Float(string="Изменение из-за возвратов", digits=(16, 2), readonly=True)
    adjusted_points = fields.Float(string="Ручные корректировки", digits=(16, 2), readonly=True)
    ledger_points = fields.Float(string="Остаток по журналу", digits=(16, 2), readonly=True)
    reserved_points = fields.Float(string="Зарезервировано", digits=(16, 2), readonly=True)
    available_points = fields.Float(string="Доступно к списанию", digits=(16, 2), readonly=True)
    card_delta = fields.Float(string="Разница с остатками карт на сегодня", digits=(16, 2), readonly=True)
    point_value = fields.Monetary(string="Стоимость балла на дату", readonly=True)
    discount_value = fields.Monetary(string="Потенциальная стоимость скидок", readonly=True)

    def _report_cutoff(self):
        self.ensure_one()
        midnight = datetime.combine(self.as_of + timedelta(days=1), time.min)
        tz = timezone(self.env.user.tz or "UTC")
        return tz.localize(midnight).astimezone(UTC).replace(tzinfo=None)

    def action_calculate(self):
        self.ensure_one()
        self.check_access("write")
        program = self.program_id
        if (
            not self.env.user.has_group("point_of_sale.group_pos_manager")
            or self.company_id not in self.env.companies
            or not program.retail_managed
            or program.company_id != self.company_id
        ):
            raise AccessError(_("Выберите розничную программу доступной вам компании."))
        today = fields.Date.context_today(self)
        if self.as_of > today:
            raise ValidationError(_("Дата отчёта не должна быть в будущем."))

        cutoff = self._report_cutoff()
        history = self.env["loyalty.history"]._read_group([
            ("card_id.program_id", "=", program.id),
            ("retail_operation", "!=", False),
            ("retail_effective_at", "<", cutoff),
        ], ["card_id", "retail_operation"], ["issued:sum", "used:sum"])
        balances = defaultdict(float)
        totals = defaultdict(float)
        for card, operation, issued, used in history:
            balances[card.id] += issued - used
            totals[operation] += used if operation == "use" else (issued - used)

        holds = self.env["retail.loyalty.checkout"]._read_group([
            ("rule_id.program_id", "=", program.id),
            ("reserved_at", "<", cutoff),
            "|", ("resolved_at", "=", False), ("resolved_at", ">=", cutoff),
        ], ["card_id"], ["points:sum"])
        reservations = {card.id: points for card, points in holds}
        reserved = sum(reservations.values())
        rule = program._retail_rule_at(cutoff - timedelta(seconds=1))
        available = sum(max(balance - reservations.get(card_id, 0), 0) for card_id, balance in balances.items()) if rule else 0
        ledger_total = sum(balances.values())
        card_total = sum(self.env["loyalty.card"].search([
            ("program_id", "=", program.id),
        ]).mapped("points")) if self.as_of == today else ledger_total
        self.write({
            "issued_points": totals["earn"],
            "used_points": totals["use"],
            "refund_points": totals["refund"],
            "adjusted_points": totals["adjustment"],
            "ledger_points": ledger_total,
            "available_points": available,
            "reserved_points": reserved,
            "card_delta": float_round(card_total - ledger_total, precision_digits=2),
            "point_value": rule.point_value if rule else 0,
            "discount_value": self.currency_id.round((available + reserved) * (rule.point_value if rule else 0)),
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Сводка розничных баллов"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }
