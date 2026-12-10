from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import FakeAdapter, MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceExport(MarketplaceCase):
    def _mapping(self, product):
        return self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": self.connection.id,
                "external_offer_id": product.default_code,
                "external_product_id": product.id + 1000,
                "external_sku": product.id + 2000,
                "vat_rate": "0.2",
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
        self.assertEqual(payload[0]["product_id"], self.product.id + 1000)
        self.assertEqual(payload[0]["warehouse_id"], 100)
        self.assertEqual(payload[0]["quant_size"], 1)

    def test_archived_card_is_not_exported(self):
        mapping = self._mapping(self.product)
        mapping.archived = True
        self._run(("stocks", "prices"))
        self.assertFalse(FakeAdapter.stock_payloads)
        self.assertFalse(FakeAdapter.price_payloads)
        run = self.env["retail.marketplace.sync.run"].search(
            [("connection_id", "=", self.connection.id), ("direction", "=", "stocks")],
            order="id desc",
            limit=1,
        )
        self.assertTrue(run.line_ids.filtered(lambda line: line.level == "warning"))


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
        self.assertEqual(payload[0]["currency_code"], self.company.currency_id.name)
        self.assertEqual(payload[0]["vat"], "0.2")

    def test_stock_requires_remote_warehouse(self):
        self._mapping(self.product)
        self.connection.remote_warehouse_id = False
        self._run(("stocks",))
        run = self.env["retail.marketplace.sync.run"].search(
            [("connection_id", "=", self.connection.id), ("direction", "=", "stocks")],
            order="id desc",
            limit=1,
        )
        self.assertEqual(run.state, "error")
        self.assertTrue(run.line_ids.filtered(lambda line: line.level == "error"))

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
