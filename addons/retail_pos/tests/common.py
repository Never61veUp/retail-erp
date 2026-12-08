from odoo import Command, fields
from odoo.addons.point_of_sale.tests.common import TestPoSCommon


class RetailPosCommon(TestPoSCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.point_of_sale_update_stock_quantities = "real"
        cls.store_warehouse = cls.env["stock.warehouse"].create({
            "name": "Retail Store",
            "code": "RPST",
            "company_id": cls.company.id,
        })
        cls.other_warehouse = cls.env["stock.warehouse"].create({
            "name": "Other Store",
            "code": "RPOT",
            "company_id": cls.company.id,
        })
        cls.retail_pricelist = cls.env["product.pricelist"].create({
            "name": "Retail POS Pricelist",
            "currency_id": cls.company.currency_id.id,
            "company_id": cls.company.id,
            "item_ids": [Command.create({
                "applied_on": "3_global",
                "compute_price": "fixed",
                "fixed_price": 10.0,
            })],
        })
        template = cls.env["product.template"].create({
            "name": "Retail POS Product",
            "type": "consu",
            "is_storable": True,
            "sale_ok": True,
            "available_in_pos": True,
            "list_price": 12.0,
            "standard_price": 5.0,
            "taxes_id": [Command.clear()],
        })
        cls.product = template.product_variant_id
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.store_warehouse.lot_stock_id, 10.0
        )
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.other_warehouse.lot_stock_id, 7.0
        )

    def _new_cash_journal(self):
        base_journal = self.company_data["default_journal_cash"]
        next_number = self.env["account.journal"].search_count([
            ("company_id", "=", self.company.id),
            ("type", "=", "cash"),
        ]) + 1
        return self.env["account.journal"].create({
            "name": "Retail Cash %02d" % next_number,
            "code": "RC%02d" % next_number,
            "type": "cash",
            "company_id": self.company.id,
            "default_account_id": base_journal.default_account_id.id,
        })

    def _provision(self, warehouse=None, name=None, pricelist=None, **overrides):
        warehouse = warehouse or self.store_warehouse
        name = name or warehouse.name
        pricelist = pricelist or self.retail_pricelist
        values = {
            "warehouse_id": warehouse.id,
            "name": name,
            "pricelist_id": pricelist.id,
        }
        values.update(overrides)
        if "cash_journal_id" not in values:
            existing_config = self.env["pos.config"].search([
                ("company_id", "=", self.company.id),
                ("warehouse_id", "=", warehouse.id),
                ("name", "=", name),
                ("retail_pos_managed", "=", True),
            ], limit=1)
            existing_cash_method = existing_config.payment_method_ids.filtered("is_cash_count")[:1]
            if existing_cash_method:
                values["cash_journal_id"] = existing_cash_method.journal_id.id
            else:
                values["cash_journal_id"] = self._new_cash_journal().id
        wizard = self.env["retail.pos.provision.wizard"].create(values)
        action = wizard.action_provision()
        return self.env["pos.config"].browse(action["res_id"])

    def _qty(self, warehouse):
        return self.env["stock.quant"]._get_available_quantity(
            self.product, warehouse.lot_stock_id
        )

    def _register_cash_name(self, warehouse, register_name):
        return "Наличные — %s — %s" % (warehouse.name, register_name)

    def _create_backend_order(self, quantity, payment_amount):
        cash_method = self.config.payment_method_ids.filtered("is_cash_count")[:1]
        order = self.env["pos.order"].create({
            "amount_total": 0,
            "amount_paid": 0,
            "amount_tax": 0,
            "amount_return": 0,
            "date_order": fields.Datetime.now(),
            "company_id": self.env.company.id,
            "session_id": self.pos_session.id,
            "lines": [Command.create({
                "product_id": self.product.id,
                "qty": quantity,
                "price_unit": self.product.lst_price,
                "price_subtotal": self.product.lst_price * quantity,
                "price_subtotal_incl": self.product.lst_price * quantity,
                "tax_ids": [Command.clear()],
            })],
        })
        order.lines._onchange_amount_line_all()
        order._compute_prices()
        payment = self.env["pos.make.payment"].with_context(
            active_id=order.id, active_ids=order.ids
        ).create({
            "payment_method_id": cash_method.id,
            "amount": payment_amount,
        })
        payment.with_context(active_id=order.id, active_ids=order.ids).check()
        return order
