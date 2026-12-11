from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .marketplace_connection import VAT_RATES


class RetailMarketplaceMapping(models.Model):
    _name = "retail.marketplace.mapping"
    _description = "Marketplace product card"
    _order = "connection_id, external_offer_id"

    connection_id = fields.Many2one(
        "retail.marketplace.connection",
        required=True,
        ondelete="cascade",
        index=True,
        help="Подключение Ozon: склад-источник, прайс-лист, валюта и ID склада Ozon.",
    )
    external_product_id = fields.Char(
        string="Ozon product_id",
        index=True,
        copy=False,
        help="Внутренний product_id Ozon. Заполняется автоматически после импорта каталога или публикации; для новой карточки не вводится вручную.",
    )
    external_sku = fields.Char(
        string="Ozon SKU",
        index=True,
        copy=False,
        help="SKU варианта Ozon. Присваивается Ozon после публикации/модерации; нужен для управления видимостью.",
    )
    external_offer_id = fields.Char(
        string="Offer ID",
        required=True,
        index=True,
        copy=False,
        help="Артикул продавца (offer_id) на Ozon, обычно равен default_code. Уникален в рамках подключения; по нему Ozon находит карточку.",
    )
    external_barcode = fields.Char(
        string="Штрихкод Ozon",
        copy=False,
        help="Штрихкод карточки на Ozon. Заполняется из Ozon при импорте каталога; для новой карточки оставьте пустым — штрихкод товара уйдёт при публикации.",
    )
    external_name = fields.Char(
        string="Название на маркетплейсе",
        copy=False,
        help="Название карточки в Ozon, только для чтения. Источник истины — Ozon.",
    )
    marketplace_name = fields.Char(
        string="Название на Ozon",
        copy=False,
        help="Необязательное название для Ozon. Если заполнено, отправляется вместо названия товара Odoo.",
    )
    description_category_id = fields.Integer(
        string="Категория Ozon",
        copy=False,
        help="ID категории Ozon. Заполняется автоматически при выборе «Категория (справочник)»; можно ввести вручную.",
    )
    type_id = fields.Integer(
        string="Тип Ozon",
        copy=False,
        help="ID типа товара Ozon. Заполняется автоматически при выборе «Категория (справочник)»; можно ввести вручную.",
    )
    category_id = fields.Many2one(
        "retail.marketplace.category",
        string="Категория (справочник)",
        ondelete="set null",
        copy=False,
        help="Категория/тип из справочника Ozon. При выборе заполняет поля «Категория Ozon» и «Тип Ozon».",
    )
    moderation_state = fields.Char(
        string="Статус модерации",
        copy=False,
        help="Статус модерации Ozon; обновляется по задачам карточки.",
    )
    visibility = fields.Char(
        string="Видимость",
        copy=False,
        help="Текущая видимость на Ozon: OZON, SELECT, OZON_SELECT или NONE.",
    )
    archived = fields.Boolean(
        string="В архиве",
        copy=False,
        help="Карточка в архиве Ozon; архивные карточки пропускаются при выгрузке остатков и цен.",
    )
    vat_rate = fields.Selection(
        VAT_RATES,
        string="Ставка НДС",
        copy=False,
        help="Ставка НДС карточки. Должна соответствовать налоговому режиму аккаунта Ozon, иначе Ozon вернёт vat_invalid.",
    )
    sync_error = fields.Text(
        string="Ошибка синхронизации",
        copy=False,
        help="Последняя ошибка обмена с Ozon; очищается после успешной публикации.",
    )
    last_synced_at = fields.Datetime(
        string="Синхронизировано",
        readonly=True,
        copy=False,
        help="Время последнего успешного обмена с Ozon.",
    )
    image_urls = fields.Text(
        string="Ссылки на изображения",
        help="Публичные URL изображений, по одному на строку, до 50. Ozon принимает только URL, не файлы.",
    )
    primary_image_url = fields.Char(
        string="Главное изображение (URL)",
        help="URL главного изображения. Должен входить в список изображений.",
    )
    new_offer_id = fields.Char(
        string="Новый артикул",
        copy=False,
        help="Новый артикул для смены offer_id на Ozon. Заполните и нажмите «Сменить артикул».",
    )
    queued_update = fields.Boolean(string="Отложенное обновление", copy=False)
    product_id = fields.Many2one(
        "product.product",
        string="Товар",
        index=True,
        help="Товар Odoo, связанный с карточкой. Обязателен для публикации, остатков и цен.",
    )
    conflict = fields.Boolean(string="Конфликт", readonly=True, copy=False)
    source = fields.Selection(
        [
            ("auto", "Авто"),
            ("manual", "Вручную"),
        ],
        readonly=True,
        copy=False,
    )
    state = fields.Selection(
        [
            ("mapped", "Сопоставлено"),
            ("unmapped", "Не сопоставлено"),
            ("conflict", "Конфликт"),
        ],
        compute="_compute_state",
        search="_search_state",
    )
    attribute_ids = fields.One2many(
        "retail.marketplace.card.attribute",
        "mapping_id",
        string="Атрибуты",
    )
    task_ids = fields.One2many(
        "retail.marketplace.card.task",
        "mapping_id",
        string="Задачи",
    )

    _mapping_uniq = models.Constraint(
        "UNIQUE(connection_id, external_offer_id)",
        "Карточка маркетплейса уже существует в этом подключении.",
    )

    @api.depends("product_id", "conflict")
    def _compute_state(self):
        for mapping in self:
            if mapping.product_id:
                mapping.state = "mapped"
            elif mapping.conflict:
                mapping.state = "conflict"
            else:
                mapping.state = "unmapped"

    def _search_state(self, operator, value):
        if operator not in ("=", "!=") or value not in ("mapped", "unmapped", "conflict"):
            raise ValidationError(_("Неподдерживаемый фильтр состояния сопоставления."))
        domains = {
            "mapped": [("product_id", "!=", False)],
            "conflict": [("product_id", "=", False), ("conflict", "=", True)],
            "unmapped": [("product_id", "=", False), ("conflict", "=", False)],
        }
        if operator == "=":
            return domains[value]
        negative = {
            "mapped": ["|", ("product_id", "=", False)],
            "conflict": ["|", ("product_id", "!=", False), ("conflict", "=", False)],
            "unmapped": ["|", ("product_id", "!=", False), ("conflict", "=", True)],
        }
        return negative[value]

    def _find_candidates(self):
        self.ensure_one()
        products = self.env["product.product"]
        if self.external_offer_id:
            by_code = products.with_context(active_test=False).search(
                [("default_code", "=", self.external_offer_id)], limit=2
            )
            if by_code:
                return by_code
        if self.external_barcode:
            return products.with_context(active_test=False).search(
                [("barcode", "=", self.external_barcode)], limit=2
            )
        return products

    def apply_auto_match(self):
        for mapping in self:
            if mapping.product_id:
                continue
            candidates = mapping._find_candidates()
            if len(candidates) == 1:
                mapping.write(
                    {
                        "product_id": candidates.id,
                        "conflict": False,
                        "source": "auto",
                    }
                )
            elif len(candidates) > 1:
                mapping.write({"conflict": True, "source": False})
            else:
                mapping.write({"conflict": False, "source": False})
        return True

    def action_auto_match(self):
        self.apply_auto_match()
        return True

    def action_clear_product(self):
        self.write({"product_id": False, "conflict": False, "source": False})
        return True

    def action_create_product(self):
        for mapping in self:
            if mapping.product_id:
                raise UserError(_("Карточка уже сопоставлена с товаром."))
            template = self.env["product.template"].create(
                {
                    "name": mapping.external_name or mapping.external_offer_id,
                    "type": "consu",
                    "is_storable": True,
                    "sale_ok": True,
                    "purchase_ok": True,
                }
            )
            product = template.product_variant_id
            product.write(
                {
                    "default_code": mapping.external_offer_id,
                    "barcode": mapping.external_barcode or False,
                }
            )
            mapping.write(
                {
                    "product_id": product.id,
                    "conflict": False,
                    "source": "manual",
                }
            )
        return True

    def action_publish(self):
        from ..services.cards import publish_card

        for mapping in self:
            publish_card(mapping)
        return True

    def action_update_content(self):
        from ..services.cards import publish_card

        for mapping in self:
            publish_card(mapping)
        return True

    def action_update_images(self):
        from ..services.cards import update_pictures

        for mapping in self:
            update_pictures(mapping)
        return True

    def action_publish_visibility(self):
        from ..services.cards import set_visibility

        for mapping in self:
            set_visibility(mapping, "OZON")
        return True

    def action_hide(self):
        from ..services.cards import set_visibility

        for mapping in self:
            set_visibility(mapping, "NONE")
        return True

    def action_archive(self):
        from ..services.cards import archive_card

        for mapping in self:
            archive_card(mapping, archive=True)
        return True

    def action_unarchive(self):
        from ..services.cards import archive_card

        for mapping in self:
            archive_card(mapping, archive=False)
        return True

    def action_change_offer_id(self):
        from ..services.cards import change_offer_id

        for mapping in self:
            if not mapping.new_offer_id:
                raise UserError(_("Укажите новый артикул."))
            change_offer_id(mapping, mapping.new_offer_id)
        return True

    def action_sync_attributes(self):
        from ..services.cards import sync_card_attributes

        for mapping in self:
            sync_card_attributes(mapping)
        return True

    def action_open_value_wizard(self):
        self.ensure_one()
        if not self.description_category_id or not self.type_id:
            raise UserError(_("Сначала выберите категорию и тип Ozon."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Подобрать значение"),
            "res_model": "retail.marketplace.attribute.value.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_mapping_id": self.id,
                "active_id": self.id,
                "active_model": self._name,
            },
        }

    def action_poll_tasks(self):
        from ..services.cards import poll_card_tasks

        count = poll_card_tasks(self)
        return True

    @api.onchange("category_id")
    def _onchange_category_id(self):
        if self.category_id:
            self.description_category_id = self.category_id.description_category_id
            self.type_id = self.category_id.type_id

    def _apply_category_values(self, vals):
        if vals.get("category_id"):
            category = self.env["retail.marketplace.category"].browse(vals["category_id"])
            if category:
                vals["description_category_id"] = category.description_category_id
                vals["type_id"] = category.type_id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = self._apply_category_values(dict(vals))
            if vals.get("product_id"):
                vals.setdefault("source", "manual")
                vals["conflict"] = False
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        vals = self._apply_category_values(dict(vals))
        if vals.get("product_id"):
            vals = dict(vals, conflict=False)
            if "source" not in vals:
                vals["source"] = "manual"
        return super().write(vals)
