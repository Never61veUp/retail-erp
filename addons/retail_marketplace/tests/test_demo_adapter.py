from odoo.tests import tagged

from odoo.addons.retail_marketplace.services.sync import run_sync

from .common import MarketplaceCase


@tagged("post_install", "-at_install")
class TestDemoAdapter(MarketplaceCase):
    def _demo_connection(self, scenario="normal"):
        connection = self._make_connection(
            name="Demo connection",
            marketplace_type="demo",
            demo_scenario=scenario,
        )
        product = self._make_product("DEMO-SKU-1", list_price=100.0)
        self.env["stock.quant"]._update_available_quantity(
            product, self.warehouse.lot_stock_id, 10.0
        )
        self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": connection.id,
                "external_offer_id": "DEMO-SKU-1",
                "external_product_id": product.id + 1000,
                "external_sku": product.id + 2000,
                "vat_rate": "0.2",
                "product_id": product.id,
            }
        )
        return connection, product

    def _demo_order(self, connection):
        return self.env["sale.order"].search(
            [("marketplace_connection_id", "=", connection.id)], limit=1
        )

    def test_demo_full_cycle(self):
        connection, product = self._demo_connection()
        run_sync(connection)
        order = self._demo_order(connection)
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.marketplace_import_state, "done")
        self.assertEqual(self._reserved_qty(product), 2)
        self.assertIn("stocks", connection.demo_last_result)
        self.assertIn("'stock': 8", connection.demo_last_result)
        self.assertIn("'price': 100.0", connection.demo_last_result)

        connection.demo_scenario = "cancelled"
        run_sync(connection, directions=("orders",))
        self.assertEqual(order.state, "cancel")
        self.assertEqual(order.marketplace_import_state, "cancelled")
        self.assertEqual(self._reserved_qty(product), 0)

    def test_demo_unmapped_scenario(self):
        connection, _product = self._demo_connection(scenario="unmapped")
        run_sync(connection, directions=("orders",))
        order = self._demo_order(connection)
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.marketplace_import_state, "error")
        run = connection.run_ids.filtered(lambda item: item.direction == "orders")
        self.assertEqual(run.state, "error")
        self.assertTrue(run.line_ids.filtered(lambda line: line.level == "error"))

    def test_demo_shortage_scenario(self):
        connection, product = self._demo_connection(scenario="shortage")
        run_sync(connection, directions=("orders",))
        order = self._demo_order(connection)
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.marketplace_import_state, "attention")
        self.assertLess(self._reserved_qty(product), 999)

    def test_demo_item_error_scenario(self):
        connection, _product = self._demo_connection(scenario="item_error")
        run_sync(connection, directions=("stocks", "prices"))
        runs = connection.run_ids
        self.assertTrue(all(run.state == "error" for run in runs))
        self.assertTrue(
            runs.line_ids.filtered(
                lambda line: line.level == "error"
                and line.reference == "DEMO-SKU-1"
            )
        )
