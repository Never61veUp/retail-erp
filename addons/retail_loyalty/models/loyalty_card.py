from odoo import _, api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL


class LoyaltyCard(models.Model):
    _inherit = "loyalty.card"

    retail_account_version = fields.Integer(copy=False)

    @api.model
    def _load_pos_data_domain(self, data, config):
        domain = super()._load_pos_data_domain(data, config)
        if domain is False:
            return domain
        return [*domain, ("program_id.retail_managed", "=", False)]

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            program_ids = {
                vals.get("program_id") or self.env.context.get("default_program_id")
                for vals in vals_list
            }
            if self.env["loyalty.program"].sudo().browse(list(program_ids - {False, None})).filtered("retail_managed"):
                raise AccessError(_("Розничная карта создаётся через операции программы лояльности."))
        return super().create(vals_list)

    def write(self, vals):
        if (
            not self.env.su
            and {"points", "program_id", "partner_id"} & vals.keys()
            and self.sudo().program_id.filtered("retail_managed")
        ):
            raise AccessError(_("Изменяйте баланс розничной карты через операции лояльности."))
        return super().write(vals)

    def _retail_check_manager(self):
        self.ensure_one()
        self.check_access("read")
        if (
            not self.env.user.has_group("point_of_sale.group_pos_manager")
            or self.company_id not in self.env.companies
            or not self.program_id.retail_managed
        ):
            raise AccessError(_("Операция доступна менеджеру программы своей компании."))

    def action_retail_adjust(self):
        self._retail_check_manager()
        action = self.env["ir.actions.actions"]._for_xml_id("retail_loyalty.action_retail_loyalty_adjustment")
        action["context"] = {"default_card_id": self.id}
        return action

    @api.ondelete(at_uninstall=False)
    def _retail_keep_audit(self):
        if not self.env.su and self.sudo().program_id.filtered("retail_managed"):
            raise AccessError(_("Розничные карты сохраняются для журнала операций."))

    def _retail_lock(self):
        self.ensure_one()
        self.flush_recordset(["points", "retail_account_version"])
        # Updating the row forces Odoo's transaction retry if a competing
        # transaction used the old snapshot to calculate the available points.
        self.env.cr.execute(SQL(
            "UPDATE loyalty_card SET retail_account_version = retail_account_version + 1 WHERE id = %s",
            self.id,
        ))
        self.invalidate_recordset(["points", "retail_account_version"], flush=False)

    def _retail_available_points(self):
        self.ensure_one()
        holds = self.env["retail.loyalty.checkout"].sudo().search([
            ("card_id", "=", self.id),
            ("state", "in", ("reserved", "started")),
        ])
        return max(self.points - sum(holds.mapped("points")), 0)

    def _retail_record_movement(self, operation, *, issued=0, used=0, order, description, original_order=None):
        self.ensure_one()
        history = self.env["loyalty.history"].sudo()
        key = f"{order.uuid}:{operation}"
        if history.search_count([("retail_operation_key", "=", key)]):
            return
        self.with_context(loyalty_no_mail=True).points += issued - used
        history.create({
            "card_id": self.id,
            "description": description,
            "order_model": order._name,
            "order_id": order.id,
            "issued": issued,
            "used": used,
            "retail_operation": operation,
            "retail_effective_at": order.date_order,
            "retail_actor_id": order.user_id.id,
            "retail_operation_key": key,
            "retail_original_order_id": original_order.id if original_order else False,
        })
