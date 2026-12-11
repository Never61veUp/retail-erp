from odoo import api, fields, models


class RetailMarketplaceCardAttribute(models.Model):
    _name = "retail.marketplace.card.attribute"
    _description = "Marketplace card attribute value"
    _order = "mapping_id, attribute_id"

    mapping_id = fields.Many2one(
        "retail.marketplace.mapping",
        required=True,
        ondelete="cascade",
        index=True,
    )
    attribute_id = fields.Many2one(
        "retail.marketplace.attribute",
        required=True,
        ondelete="cascade",
        index=True,
        help="Атрибут Ozon для выбранной категории. Обязательные атрибуты нужно заполнить до публикации.",
    )
    dictionary_value_id = fields.Integer(
        help="ID значения из словаря Ozon; берётся из справочника значений атрибута.",
    )
    value = fields.Char(
        string="Значение",
        help="Текстовое значение для несловарного атрибута.",
    )

    @api.onchange("attribute_id")
    def _onchange_attribute_id(self):
        if self.attribute_id and not self.dictionary_value_id:
            self.value = False


class RetailMarketplaceCardTask(models.Model):
    _name = "retail.marketplace.card.task"
    _description = "Marketplace card import task"
    _order = "id desc"

    connection_id = fields.Many2one(
        "retail.marketplace.connection",
        required=True,
        ondelete="cascade",
        index=True,
    )
    mapping_id = fields.Many2one(
        "retail.marketplace.mapping",
        required=True,
        ondelete="cascade",
        index=True,
    )
    external_task_id = fields.Char(string="ID задачи Ozon", index=True)
    operation = fields.Selection(
        [
            ("import", "Импорт карточки"),
            ("pictures", "Изображения"),
            ("visibility", "Видимость"),
            ("archive", "Архив"),
            ("offer_id", "Смена артикула"),
        ],
        default="import",
        required=True,
    )
    state = fields.Selection(
        [
            ("pending", "Ожидает"),
            ("processing", "В обработке"),
            ("done", "Успешно"),
            ("error", "Ошибка"),
        ],
        default="pending",
        required=True,
        index=True,
    )
    error = fields.Text()
    result_payload = fields.Text()
    polled_at = fields.Datetime()
    created_at = fields.Datetime(default=fields.Datetime.now, readonly=True)

    def _mark_done(self, payload=None):
        for task in self:
            task.write(
                {
                    "state": "done",
                    "error": False,
                    "result_payload": payload or False,
                    "polled_at": fields.Datetime.now(),
                }
            )
        return True

    def _mark_error(self, message):
        for task in self:
            task.write(
                {
                    "state": "error",
                    "error": message,
                    "polled_at": fields.Datetime.now(),
                }
            )
        return True

    def _mark_processing(self, payload=None):
        for task in self:
            task.write(
                {
                    "state": "processing",
                    "error": False,
                    "result_payload": payload or task.result_payload or False,
                    "polled_at": fields.Datetime.now(),
                }
            )
        return True
