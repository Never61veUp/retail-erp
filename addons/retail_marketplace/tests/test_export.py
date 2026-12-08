from odoo.tests import tagged

from .common import FakeAdapter, MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceExport(MarketplaceCase):
    def _mapping(self, product):
        return self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": self.connection.id,
                "external_offer_id": product.default_code,
                "product_id": product.id,
            }
        )

    def test_stock_uses_configured_warehouse_only(self):
        other_warehouse = self.env["stock.warehouse"].create(
            {
                "name": "Second warehouse",
                "code": "WH2",
                "company_id": self.company.id,
            }
        )
        self.env["stock.quant"]._update_available_quantity(
            self.product, other_warehouse.lot_stock_id, 50.0
        )
        self._mapping(self.product)
        self._run(("stocks",))
        payload = FakeAdapter.stock_payloads[-1]
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["offer_id"], "SKU-1")
        self.assertEqual(payload[0]["stock"], 10)

    def test_price_uses_pricelist(self):
        self.env["product.pricelist.item"].create(
            {
                "pricelist_id": self.pricelist.id,
                "applied_on": "1_product",
                "product_tmpl_id": self.product.product_tmpl_id.id,
                "compute_price": "fixed",
                "fixed_price": 150.0,
            }
        )
        self._mapping(self.product)
        self._run(("prices",))
        payload = FakeAdapter.price_payloads[-1]
        self.assertEqual(payload[0]["price"], 150.0)

    def test_zero_price_is_skipped(self):
        product = self._make_product("SKU-ZERO", list_price=0.0)
        self.env["product.pricelist.item"].create(
            {
                "pricelist_id": self.pricelist.id,
                "applied_on": "1_product",
                "product_tmpl_id": product.product_tmpl_id.id,
                "compute_price": "fixed",
                "fixed_price": 0.0,
            }
        )
        self._mapping(product)
        self._run(("prices",))
        self.assertFalse(FakeAdapter.price_payloads)
        run = self.env["retail.marketplace.sync.run"].search(
            [("connection_id", "=", self.connection.id), ("direction", "=", "prices")],
            order="id desc",
            limit=1,
        )
        self.assertTrue(run.line_ids.filtered(lambda line: line.level == "warning"))

    def test_item_error_does_not_block_others_and_is_retried(self):
        other = self._make_product("SKU-3", list_price=100.0)
        self._mapping(self.product)
        self._mapping(other)
        FakeAdapter.price_results = {"SKU-1": "Rejected by marketplace"}
        self._run(("prices",))
        payload = FakeAdapter.price_payloads[-1]
        self.assertEqual(
            {item["offer_id"] for item in payload}, {"SKU-1", "SKU-3"}
        )
        run = self.env["retail.marketplace.sync.run"].search(
            [("connection_id", "=", self.connection.id), ("direction", "=", "prices")],
            order="id desc",
            limit=1,
        )
        self.assertEqual(run.state, "error")
        self.assertEqual(run.failed, 1)
        self.assertTrue(
            run.line_ids.filtered(lambda line: line.reference == "SKU-1")
        )

        FakeAdapter.price_results = {}
        self._run(("prices",))
        payload = FakeAdapter.price_payloads[-1]
        self.assertIn("SKU-1", {item["offer_id"] for item in payload})
