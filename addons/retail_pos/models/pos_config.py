from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PosConfig(models.Model):
    _inherit = "pos.config"

    retail_pos_managed = fields.Boolean(
        string="Managed Retail Register",
        copy=False,
        readonly=True,
        help="Set by the retail register provisioning wizard.",
    )

    _retail_pos_managed_unique = models.UniqueIndex(
        "(company_id, warehouse_id, name) WHERE retail_pos_managed",
        "Для этого магазина уже есть управляемая касса с таким именем.",
    )

    @api.constrains(
        "retail_pos_managed",
        "warehouse_id",
        "pricelist_id",
        "payment_method_ids",
        "company_id",
    )
    def _check_retail_pos_managed(self):
        for config in self.filtered("retail_pos_managed"):
            if not config.warehouse_id:
                raise ValidationError(_(
                    "Управляемая розничная касса должна быть привязана к складу магазина."
                ))
            if not config.pricelist_id:
                raise ValidationError(_(
                    "Управляемая розничная касса должна иметь прайс-лист."
                ))
            if not config.payment_method_ids.filtered("is_cash_count"):
                raise ValidationError(_(
                    "Управляемая розничная касса должна иметь наличный способ оплаты."
                ))
            if not config.payment_method_ids.filtered(lambda method: method.type == "bank"):
                raise ValidationError(_(
                    "Управляемая розничная касса должна иметь безналичный способ оплаты."
                ))
            if config.company_id.point_of_sale_update_stock_quantities != "real":
                raise ValidationError(_(
                    "Включите обновление остатков POS в реальном времени: "
                    "Настройки → Точка продаж → Обновление остатков."
                ))
