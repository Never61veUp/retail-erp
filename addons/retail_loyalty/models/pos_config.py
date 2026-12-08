from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PosConfig(models.Model):
    _inherit = "pos.config"

    retail_loyalty_program_id = fields.Many2one(
        "loyalty.program",
        string="Розничная программа лояльности",
        groups="point_of_sale.group_pos_manager",
        domain="[('retail_managed', '=', True), ('company_id', '=', company_id)]",
        context={"active_test": False},
        copy=False,
        ondelete="restrict",
    )
    retail_loyalty_enabled = fields.Boolean(compute="_compute_retail_loyalty_enabled", compute_sudo=True)

    @api.depends("retail_loyalty_program_id")
    def _compute_retail_loyalty_enabled(self):
        for config in self:
            config.retail_loyalty_enabled = bool(config.retail_loyalty_program_id)

    @api.model
    def _load_pos_data_fields(self, config):
        fields_to_load = super()._load_pos_data_fields(config) or self.fields_get(attributes=[])
        return [name for name in fields_to_load if name != "retail_loyalty_program_id"]

    @api.constrains("retail_loyalty_program_id", "company_id", "currency_id")
    def _check_retail_loyalty_program(self):
        for config in self.sudo():
            program = config.retail_loyalty_program_id
            if program and (
                not program.retail_managed
                or program.company_id != config.company_id
                or program.currency_id != config.currency_id
            ):
                raise ValidationError(_("Выберите розничную программу компании и валюты этой кассы."))

    def _retail_loyalty_rule_at(self, at):
        self.ensure_one()
        config = self.sudo()
        program = config.retail_loyalty_program_id
        if program and program.company_id == config.company_id and program.currency_id == config.currency_id:
            return program._retail_rule_at(at)
        return self.env["retail.loyalty.rule.version"]
