from odoo import _, api, fields, models
from odoo.exceptions import UserError


class RetailMarketplaceAttributeValueWizard(models.TransientModel):
    _name = "retail.marketplace.attribute.value.wizard"
    _description = "Marketplace attribute value picker"

    mapping_id = fields.Many2one(
        "retail.marketplace.mapping",
        required=True,
        ondelete="cascade",
    )
    line_id = fields.Many2one(
        "retail.marketplace.card.attribute",
        required=True,
        ondelete="cascade",
        domain="[('mapping_id', '=', mapping_id)]",
    )
    attribute_id = fields.Many2one(
        related="line_id.attribute_id",
        string="Атрибут",
        readonly=True,
    )
    attribute_type = fields.Char(
        related="line_id.attribute_id.type",
        string="Тип",
        readonly=True,
    )
    dictionary_id = fields.Integer(
        related="line_id.attribute_id.dictionary_id",
        string="Словарь",
        readonly=True,
    )
    current_value = fields.Char(
        string="Текущее значение",
        compute="_compute_current_value",
    )
    query = fields.Char(string="Поиск")
    search_message = fields.Char(readonly=True)
    result_ids = fields.One2many(
        "retail.marketplace.attribute.value.wizard.line",
        "wizard_id",
        string="Найденные значения",
    )
    result_count = fields.Integer(compute="_compute_result_count")

    @api.model
    def _default_mapping_id(self):
        if self.env.context.get("active_model") == "retail.marketplace.mapping":
            return self.env.context.get("active_id")
        return False

    @api.model
    def _default_line_id(self):
        mapping_id = self.env.context.get("active_id")
        mapping = self.env["retail.marketplace.mapping"].browse(mapping_id)
        if not mapping.exists():
            return False
        lines = mapping.attribute_ids
        preferred = lines.filtered(
            lambda line: line.attribute_id.is_required
            and line.attribute_id.dictionary_id
            and not line.dictionary_value_id
            and not line.value
        )
        return (preferred or lines)[:1].id

    @api.depends("line_id")
    def _compute_current_value(self):
        for wizard in self:
            line = wizard.line_id
            if not line:
                wizard.current_value = False
            elif line.dictionary_value_id:
                wizard.current_value = "%s (%s)" % (
                    line.value or "",
                    line.dictionary_value_id,
                )
            else:
                wizard.current_value = line.value or False

    @api.depends("result_ids")
    def _compute_result_count(self):
        for wizard in self:
            wizard.result_count = len(wizard.result_ids)

    def _reopen(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Подобрать значение"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def _search_values(self):
        self.ensure_one()
        line = self.line_id
        if not line:
            raise UserError(_("Выберите строку атрибута карточки."))
        mapping = line.mapping_id
        if not mapping.description_category_id or not mapping.type_id:
            raise UserError(_("Сначала выберите категорию и тип Ozon в карточке."))
        if not line.attribute_id.category_id:
            raise UserError(_("Сначала загрузите атрибуты категории."))
        from ..services.adapter import get_adapter

        return get_adapter(self.env, mapping.connection_id).search_attribute_values(
            line.attribute_id,
            self.query or "",
            limit=50,
        )

    def action_search(self):
        self.ensure_one()
        line = self.line_id
        if not line:
            raise UserError(_("Выберите строку атрибута карточки."))
        if not line.attribute_id.dictionary_id:
            self.write(
                {
                    "search_message": _(
                        "Атрибут не использует словарь. Введите значение вручную."
                    ),
                    "result_ids": [(5, 0, 0)],
                }
            )
            return self._reopen()
        mapping = line.mapping_id
        if not mapping.description_category_id or not mapping.type_id:
            raise UserError(_("Сначала выберите категорию и тип Ozon в карточке."))
        if not line.attribute_id.category_id:
            raise UserError(_("Сначала загрузите атрибуты категории."))
        from ..services.cards import cache_attribute_values

        try:
            values = self._search_values()
        except Exception as error:
            self.write(
                {
                    "search_message": str(error),
                    "result_ids": [(5, 0, 0)],
                }
            )
            return self._reopen()
        cache_attribute_values(line.attribute_id, values)
        result_values = [
            (
                0,
                0,
                {
                    "dictionary_value_id": row.get("id"),
                    "value": row.get("value"),
                    "info": row.get("info"),
                },
            )
            for row in values or []
        ]
        self.write(
            {
                "result_ids": [(5, 0, 0)] + result_values,
                "search_message": False
                if result_values
                else _("Ничего не найдено."),
            }
        )
        return self._reopen()

    def _apply_line(self, dictionary_value_id, value):
        self.ensure_one()
        if not self.line_id:
            raise UserError(_("Выберите строку атрибута карточки."))
        self.line_id.write(
            {
                "dictionary_value_id": dictionary_value_id or 0,
                "value": value or False,
            }
        )
        return {"type": "ir.actions.act_window_close"}

    def action_apply_text(self):
        self.ensure_one()
        if not self.query:
            raise UserError(_("Введите значение для применения."))
        return self._apply_line(0, self.query)

    def action_apply_true(self):
        self.ensure_one()
        return self._apply_line(0, "true")

    def action_apply_false(self):
        self.ensure_one()
        return self._apply_line(0, "false")


class RetailMarketplaceAttributeValueWizardLine(models.TransientModel):
    _name = "retail.marketplace.attribute.value.wizard.line"
    _description = "Marketplace attribute value picker result"
    _order = "id"

    wizard_id = fields.Many2one(
        "retail.marketplace.attribute.value.wizard",
        required=True,
        ondelete="cascade",
    )
    dictionary_value_id = fields.Integer()
    value = fields.Char(string="Значение")
    info = fields.Char(string="Описание")

    def action_apply(self):
        self.ensure_one()
        wizard = self.wizard_id
        if not wizard.line_id:
            raise UserError(_("Выберите строку атрибута карточки."))
        wizard.line_id.write(
            {
                "dictionary_value_id": self.dictionary_value_id or 0,
                "value": self.value or False,
            }
        )
        return {"type": "ir.actions.act_window_close"}
