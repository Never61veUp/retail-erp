from odoo import _, models
from odoo.exceptions import AccessError


class ResPartner(models.Model):
    _inherit = "res.partner"

    def action_retail_loyalty_history(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group("point_of_sale.group_pos_manager"):
            raise AccessError(_("История покупок доступна менеджеру точки продаж."))
        action = self.env["ir.actions.actions"]._for_xml_id("retail_loyalty.action_retail_purchase_history")
        action["domain"] = [
            ("retail_loyalty_partner_id", "=", self.id),
            ("company_id", "in", self.env.companies.ids),
            ("state", "in", ("paid", "done")),
        ]
        return action
