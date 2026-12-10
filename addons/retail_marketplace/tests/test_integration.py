from odoo.tests import tagged

from odoo.addons.retail_marketplace.services.cards import (
    archive_card,
    poll_pending_tasks,
    publish_card,
    set_visibility,
    sync_attributes,
    sync_attribute_values,
    sync_categories,
)

from .common import FakeAdapter, MarketplaceCase, posting


@tagged("post_install", "-at_install")
class TestMarketplaceIntegration(MarketplaceCase):
    def test_order_reserve_export_and_cancel(self):
        self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": self.connection.id,
                "external_offer_id": "SKU-1",
                "external_product_id": self.product.id + 1000,
                "external_sku": self.product.id + 2000,
                "vat_rate": "0.2",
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

    def test_full_product_and_order_cycle(self):
        FakeAdapter.categories = [
            {
                "description_category_id": 10,
                "category_name": "Demo category",
                "type_id": 20,
                "type_name": "Demo type",
                "children": [],
            }
        ]
        FakeAdapter.category_attributes = [
            {
                "id": 1,
                "name": "Demo attribute",
                "dictionary_id": 5,
                "is_required": True,
                "max_value_count": 1,
                "attribute_complex_id": 0,
            }
        ]
        FakeAdapter.attribute_values = [{"id": 501, "value": "Demo value"}]
        FakeAdapter.catalog_items = [
            {"product_id": 1001, "sku": 111, "offer_id": "SKU-1", "archived": False}
        ]
        FakeAdapter.product_infos = {
            "SKU-1": {
                "id": 1001,
                "sku": 111,
                "offer_id": "SKU-1",
                "name": "Ozon product",
                "barcodes": ["4600000000011"],
                "description_category_id": 10,
                "type_id": 20,
                "is_archived": False,
                "statuses": {"moderate_status": "approved"},
            }
        }
        self._run(("catalog",))
        mapping = self.connection.mapping_ids.filtered(
            lambda card: card.external_offer_id == "SKU-1"
        )
        self.assertEqual(mapping.product_id, self.product)
        sync_categories(self.connection)
        category = self.connection.category_ids[:1]
        sync_attributes(category)
        attribute = category.attribute_ids[:1]
        sync_attribute_values(attribute)
        mapping.attribute_ids.create(
            {
                "mapping_id": mapping.id,
                "attribute_id": attribute.id,
                "dictionary_value_id": 501,
                "value": "Demo value",
            }
        )
        publish_card(mapping)
        FakeAdapter.task_results = [
            {"offer_id": "SKU-1", "product_id": 1001, "status": "imported", "errors": []}
        ]
        poll_pending_tasks(self.env)
        self.assertEqual(int(mapping.external_sku), 111)
        set_visibility(mapping, "OZON")
        archive_card(mapping, archive=True)
        archive_card(mapping, archive=False)

        FakeAdapter.orders = [posting()]
        self._run(("orders", "stocks", "prices"))
        order = self.env["sale.order"].search(
            [("marketplace_order_ref", "=", "POST-1")]
        )
        self.assertEqual(order.state, "sale")
        self.assertEqual(self._reserved_qty(self.product), 2)
        self.assertEqual(FakeAdapter.stock_payloads[-1][0]["stock"], 8)
        self.assertEqual(FakeAdapter.price_payloads[-1][0]["price"], 100.0)

        FakeAdapter.orders = [
            posting(products=[
                {"offer_id": "SKU-1", "name": "Test product", "quantity": 1, "price": 100.0}
            ])
        ]
        self._run(("orders",))
        self.assertEqual(order.order_line.product_uom_qty, 1)
        self.assertEqual(self._reserved_qty(self.product), 1)

        FakeAdapter.orders = [posting(status="cancelled")]
        self._run(("orders",))
        self.assertEqual(order.state, "cancel")
        self.assertEqual(self._reserved_qty(self.product), 0)

