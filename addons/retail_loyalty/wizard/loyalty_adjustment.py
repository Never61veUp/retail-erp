from math import isfinite

from odoo import _, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_round


class RetailLoyaltyAdjustment(models.TransientModel):
    _name = "retail.loyalty.adjustment"
    _description = "Корректировка розничных баллов"

    card_id = fields.Many2one("loyalty.card", string="Бонусная карта", required=True, readonly=True)
    points = fields.Float(string="Изменение баллов", required=True, digits=(16, 2))
    reason = fields.Char(string="Причина", required=True)

    def action_apply(self):
        self.ensure_one()
        self.check_access("write")
        self.card_id._retail_check_manager()
        reason = (self.reason or "").strip()
        if not reason or not isfinite(self.points):
            raise ValidationError(_("Укажите причину и количество баллов."))
        points = float_round(self.points, precision_digits=2)
        if not points:
            raise ValidationError(_("Укажите ненулевое изменение баллов."))
        card = self.card_id.sudo()
        card._retail_lock()
        history = self.env["loyalty.history"].sudo()
        key = f"adjustment:{self.id}"
        if not history.search_count([("retail_operation_key", "=", key)]):
            card.with_context(loyalty_no_mail=True).points += points
            history.create({
                "card_id": card.id,
                "description": reason,
                "issued": max(points, 0),
                "used": max(-points, 0),
                "retail_operation": "adjustment",
                "retail_effective_at": fields.Datetime.now(),
                "retail_actor_id": self.env.uid,
                "retail_operation_key": key,
            })
        return {"type": "ir.actions.act_window_close"}
