from odoo import Command
from odoo.tests import tagged

from .common import RetailPosCommon


@tagged("post_install", "-at_install")
class TestRetailPosCheckout(RetailPosCommon):
    def setUp(self):
        super().setUp()
        self.config = self._provision()
        self.open_new_session(opening_cash=0)

    def test_sale_uses_pricelist_paid_and_decreases_store_stock(self):
        cash_method = self.config.payment_method_ids.filtered("is_cash_count")[:1]

        order_data = self.create_ui_order_data(
            [(self.product, 2)],
            payments=[(cash_method, 20.0)],
        )
        result = self.env["pos.order"].sync_from_ui([order_data])
        order = self.env["pos.order"].browse(result["pos.order"][0]["id"])

        self.assertEqual(order.lines.price_unit, 10.0)
        self.assertEqual(order.amount_total, 20.0)
        self.assertIn(order.state, ("paid", "done"))
        self.assertEqual(order.payment_ids.amount, 20.0)
        self.assertEqual(order.payment_ids.payment_method_id, cash_method)
        self.assertEqual(self._qty(self.store_warehouse), 8.0)
        self.assertEqual(self._qty(self.other_warehouse), 7.0)

    def test_partial_payment_keeps_order_open_and_stock_unchanged(self):
        order = self._create_backend_order(quantity=2.0, payment_amount=5.0)

        self.assertEqual(order.state, "draft")
        self.assertEqual(self._qty(self.store_warehouse), 10.0)

    def test_product_not_available_in_pos_is_not_loaded(self):
        unavailable_template = self.env["product.template"].create({
            "name": "Unavailable POS Product",
            "type": "consu",
            "is_storable": True,
            "sale_ok": True,
            "available_in_pos": False,
            "taxes_id": [Command.clear()],
        })

        domain = self.env["product.template"]._load_pos_data_domain({}, self.config)
        available_templates = self.env["product.template"].search(domain)

        self.assertIn(self.product.product_tmpl_id, available_templates)
        self.assertNotIn(unavailable_template, available_templates)
