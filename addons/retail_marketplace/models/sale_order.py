from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    marketplace_connection_id = fields.Many2one(
        "retail.marketplace.connection",
        string="Подключение маркетплейса",
        copy=False,
        index=True,
        ondelete="set null",
    )
    marketplace_order_ref = fields.Char(
        string="Номер отправления маркетплейса",
        copy=False,
        index=True,
    )
    marketplace_order_number = fields.Char(
        string="Номер заказа маркетплейса",
        copy=False,
        index=True,
    )
    marketplace_currency_id = fields.Many2one(
        "res.currency",
        string="Валюта маркетплейса",
        copy=False,
    )
    marketplace_vat_rate = fields.Char(
        string="Ставка НДС маркетплейса",
        copy=False,
    )
    marketplace_import_state = fields.Selection(
        [
            ("draft", "Черновик"),
            ("error", "Ошибка импорта"),
            ("attention", "Требует внимания"),
            ("done", "Импортирован"),
            ("cancelled", "Отменён на маркетплейсе"),
        ],
        string="Состояние импорта",
        default="draft",
        copy=False,
        index=True,
    )

    _marketplace_order_uniq = models.Constraint(
        "UNIQUE(marketplace_connection_id, marketplace_order_ref)",
        "Заказ маркетплейса уже импортирован в этом подключении.",
    )


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    marketplace_offer_id = fields.Char(
        string="Offer ID маркетплейса",
        copy=False,
        index=True,
    )
