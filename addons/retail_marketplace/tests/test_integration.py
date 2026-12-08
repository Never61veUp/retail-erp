from odoo.tests import tagged

from .common import FakeAdapter, MarketplaceCase, posting


@tagged("post_install", "-at_install")
class TestMarketplaceIntegration(MarketplaceCase):
    def test_order_reserve_export_and_cancel(self):
        self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": self.connection.id,
                "external_offer_id": "SKU-1",
                "product_id": self.product.id,
            }
        )
        FakeAdapter.orders = [posting()]
        self._run()
        order = self.env["sale.order"].search(
            [("marketplace_order_ref", "=", "POST-1")]
        )
        self.assertEqual(order.state, "sale")
        self.assertEqual(self._reserved_qty(self.product), 2)
        self.assertEqual(FakeAdapter.stock_payloads[-1][0]["stock"], 8)
        self.assertEqual(FakeAdapter.price_payloads[-1][0]["price"], 100.0)

        FakeAdapter.orders = [posting(status="cancelled")]
        self._run()
        order = self.env["sale.order"].search(
            [("marketplace_order_ref", "=", "POST-1")]
        )
        self.assertEqual(order.state, "cancel")
        self.assertEqual(self._reserved_qty(self.product), 0)
        self.assertEqual(FakeAdapter.stock_payloads[-1][0]["stock"], 10)
