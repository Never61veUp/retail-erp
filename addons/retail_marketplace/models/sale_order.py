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
        string="Номер заказа маркетплейса",
        copy=False,
        index=True,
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
