from odoo import api, fields, models


class PosSession(models.Model):
    _inherit = "pos.session"

    retail_loyalty_program_id = fields.Many2one(
        "loyalty.program",
        string="Розничная программа на момент открытия сессии",
        groups="point_of_sale.group_pos_manager",
        readonly=True,
        copy=False,
        ondelete="restrict",
    )

    @api.model
    def _load_pos_data_fields(self, config):
        fields_to_load = super()._load_pos_data_fields(config) or self.fields_get(attributes=[])
        return [name for name in fields_to_load if name != "retail_loyalty_program_id"]

    @api.model_create_multi
    def create(self, vals_list):
        sessions = super().create(vals_list)
        for session in sessions.sudo():
            session.retail_loyalty_program_id = session.config_id.retail_loyalty_program_id
        return sessions
