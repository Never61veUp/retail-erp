from odoo.tests import tagged

from .common import FakeAdapter, MarketplaceCase, posting


@tagged("post_install", "-at_install")
class TestMarketplaceOrderImport(MarketplaceCase):
    def _order(self, reference="POST-1"):
        return self.env["sale.order"].search(
            [
                ("marketplace_connection_id", "=", self.connection.id),
                ("marketplace_order_ref", "=", reference),
            ]
        )

    def test_order_imported_and_reserved(self):
        FakeAdapter.orders = [posting()]
        self._run(("orders",))
        order = self._order()
        self.assertEqual(len(order), 1)
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.client_order_ref, "POST-1")
        self.assertEqual(order.marketplace_import_state, "done")
        self.assertEqual(order.order_line.product_uom_qty, 2)
        self.assertEqual(order.order_line.price_unit, 100.0)
        self.assertEqual(self._reserved_qty(self.product), 2)

    def test_repeated_import_does_not_duplicate(self):
        FakeAdapter.orders = [posting()]
        self._run(("orders",))
        self._run(("orders",))
        orders = self._order()
        self.assertEqual(len(orders), 1)
        self.assertEqual(self._reserved_qty(self.product), 2)

    def test_shortage_marks_attention(self):
        product = self._make_product("SKU-2", list_price=50.0)
        FakeAdapter.orders = [
            posting(
                number="POST-2",
                products=[
                    {
                        "offer_id": product.default_code,
                        "name": product.display_name,
                        "quantity": 5,
                        "price": 50.0,
                    }
                ],
            )
        ]
        self._run(("orders",))
        order = self._order("POST-2")
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.marketplace_import_state, "attention")
        self.assertEqual(self._reserved_qty(product), 0)

    def test_cancel_releases_reservation(self):
        FakeAdapter.orders = [posting()]
        self._run(("orders",))
        self.assertEqual(self._reserved_qty(self.product), 2)
        FakeAdapter.orders = [posting(status="cancelled")]
        self._run(("orders",))
        order = self._order()
        self.assertEqual(order.state, "cancel")
        self.assertEqual(order.marketplace_import_state, "cancelled")
        self.assertEqual(self._reserved_qty(self.product), 0)

    def test_unmapped_line_can_be_retried_after_mapping(self):
        FakeAdapter.orders = [
            posting(
                number="POST-3",
                products=[
                    {
                        "offer_id": "NEW-SKU",
                        "name": "New product",
                        "quantity": 1,
                        "price": 10.0,
                    }
                ],
            )
        ]
        self._run(("orders",))
        order = self._order("POST-3")
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.marketplace_import_state, "error")
        run = self.env["retail.marketplace.sync.run"].search(
            [("connection_id", "=", self.connection.id), ("direction", "=", "orders")],
            order="id desc",
            limit=1,
        )
        self.assertEqual(run.state, "error")
        self.assertTrue(run.line_ids.filtered(lambda line: line.level == "error"))

        self._make_product("NEW-SKU")
        self._run(("orders",))
        order = self._order("POST-3")
        self.assertEqual(order.state, "sale")
        self.assertIn(order.marketplace_import_state, ("done", "attention"))
