from odoo import _, api, fields, models


class RetailMarketplaceCategory(models.Model):
    _name = "retail.marketplace.category"
    _description = "Marketplace category"
    _order = "connection_id, name, type_name"
    _rec_name = "name"

    connection_id = fields.Many2one(
        "retail.marketplace.connection",
        required=True,
        ondelete="cascade",
        index=True,
    )
    description_category_id = fields.Integer(required=True, index=True)
    type_id = fields.Integer(required=True, index=True)
    name = fields.Char(string="Категория")
    type_name = fields.Char(string="Тип")
    parent_id = fields.Many2one(
        "retail.marketplace.category",
        string="Родительская категория",
        ondelete="set null",
        index=True,
    )
    disabled = fields.Boolean(default=False)
    last_synced_at = fields.Datetime(readonly=True)
    attribute_ids = fields.One2many(
        "retail.marketplace.attribute",
        "category_id",
        string="Атрибуты",
    )

    _category_uniq = models.Constraint(
        "UNIQUE(connection_id, description_category_id, type_id)",
        "Категория уже загружена в этом подключении.",
    )

    @api.depends("name", "type_name")
    def _compute_display_name(self):
        for category in self:
            parts = [part for part in (category.name, category.type_name) if part]
            category.display_name = " / ".join(parts) or str(category.id)


class RetailMarketplaceAttribute(models.Model):
    _name = "retail.marketplace.attribute"
    _description = "Marketplace category attribute"
    _order = "category_id, name"

    connection_id = fields.Many2one(
        "retail.marketplace.connection",
        required=True,
        ondelete="cascade",
        index=True,
    )
    category_id = fields.Many2one(
        "retail.marketplace.category",
        required=True,
        ondelete="cascade",
        index=True,
    )
    attribute_id = fields.Integer(required=True, index=True)
    name = fields.Char(string="Название")
    description = fields.Text()
    type = fields.Char(string="Тип")
    dictionary_id = fields.Integer()
    is_required = fields.Boolean(string="Обязательный")
    max_value_count = fields.Integer(default=1)
    complex_id = fields.Integer()
    group_name = fields.Char(string="Группа")
    last_synced_at = fields.Datetime(readonly=True)
    value_ids = fields.One2many(
        "retail.marketplace.attribute.value",
        "attribute_id",
        string="Значения словаря",
    )

    _attribute_uniq = models.Constraint(
        "UNIQUE(connection_id, category_id, attribute_id)",
        "Атрибут уже загружен для этой категории.",
    )


class RetailMarketplaceAttributeValue(models.Model):
    _name = "retail.marketplace.attribute.value"
    _description = "Marketplace attribute dictionary value"
    _order = "attribute_id, value"

    attribute_id = fields.Many2one(
        "retail.marketplace.attribute",
        required=True,
        ondelete="cascade",
        index=True,
    )
    dictionary_value_id = fields.Integer(required=True, index=True)
    value = fields.Char(string="Значение")

    _attribute_value_uniq = models.Constraint(
        "UNIQUE(attribute_id, dictionary_value_id)",
        "Значение атрибута уже загружено.",
    )
