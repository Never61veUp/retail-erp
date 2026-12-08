from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class RetailMarketplaceMapping(models.Model):
    _name = "retail.marketplace.mapping"
    _description = "Marketplace product mapping"
    _order = "connection_id, external_offer_id"

    connection_id = fields.Many2one(
        "retail.marketplace.connection",
        required=True,
        ondelete="cascade",
        index=True,
    )
    external_offer_id = fields.Char(
        string="Offer ID",
        required=True,
        index=True,
    )
    name = fields.Char(string="Название на маркетплейсе")
    product_id = fields.Many2one(
        "product.product",
        string="Товар",
        index=True,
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

    _mapping_uniq = models.Constraint(
        "UNIQUE(connection_id, external_offer_id)",
        "Карточка маркетплейса уже сопоставлена в этом подключении.",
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
        mapped_domain = [("product_id", "!=", False)]
        conflict_domain = [("product_id", "=", False), ("conflict", "=", True)]
        unmapped_domain = [("product_id", "=", False), ("conflict", "=", False)]
        domains = {
            "mapped": mapped_domain,
            "conflict": conflict_domain,
            "unmapped": unmapped_domain,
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
        if not self.external_offer_id:
            return self.env["product.product"]
        products = self.env["product.product"]
        by_code = products.with_context(active_test=False).search(
            [("default_code", "=", self.external_offer_id)], limit=2
        )
        if by_code:
            return by_code
        return products.with_context(active_test=False).search(
            [("barcode", "=", self.external_offer_id)], limit=2
        )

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

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if vals.get("product_id"):
                vals.setdefault("source", "manual")
                vals["conflict"] = False
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        if vals.get("product_id"):
            vals = dict(vals, conflict=False)
            if "source" not in vals:
                vals["source"] = "manual"
        return super().write(vals)
