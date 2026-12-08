from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class LoyaltyHistory(models.Model):
    _inherit = "loyalty.history"

    retail_operation = fields.Selection([
        ("earn", "Начисление"),
        ("use", "Списание"),
        ("refund", "Возврат"),
        ("adjustment", "Корректировка"),
    ], index=True, readonly=True)
    retail_effective_at = fields.Datetime(index=True, readonly=True)
    retail_actor_id = fields.Many2one("res.users", readonly=True, ondelete="restrict")
    retail_operation_key = fields.Char(copy=False, readonly=True)
    retail_original_order_id = fields.Many2one("pos.order", readonly=True, ondelete="restrict")

    _unique_retail_operation = models.Constraint(
        "UNIQUE(retail_operation_key)", "Такое движение баллов уже проведено.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            card_ids = {vals.get("card_id") or self.env.context.get("default_card_id") for vals in vals_list}
            if self.env["loyalty.card"].sudo().browse(list(card_ids - {False, None})).program_id.filtered("retail_managed"):
                raise AccessError(_("Записи розничного журнала создаются при проведении операций."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            destination = self.env["loyalty.card"].sudo().browse(vals.get("card_id"))
            if (self.sudo().card_id | destination).program_id.filtered("retail_managed"):
                raise AccessError(_("Розничный журнал сохраняет исходные операции."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _retail_keep_movements(self):
        if not self.env.su and self.sudo().card_id.program_id.filtered("retail_managed"):
            raise AccessError(_("Розничный журнал сохраняет исходные операции."))
