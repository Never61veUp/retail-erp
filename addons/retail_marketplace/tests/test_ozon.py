from datetime import datetime

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.retail_marketplace.services.ozon import OzonAdapter

from .common import MarketplaceCase


class FakeOzonClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, path, payload):
        self.calls.append((path, payload))
        return self.response


@tagged("post_install", "-at_install")
class TestOzonAdapter(MarketplaceCase):
    def _ozon_connection(self):
        return self._make_connection(
            name="Ozon test connection",
            marketplace_type="ozon",
            remote_warehouse_id=123,
            client_id="test-client-id",
            api_key="test-api-key",
        )

    def test_check_connection_lists_warehouses(self):
        warehouses = [{"name": "FBS main", "warehouse_id": 123}]
        client = FakeOzonClient({"warehouses": warehouses})
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        self.assertEqual(adapter.check_connection(), warehouses)
        self.assertEqual(client.calls[0][0], "/v2/warehouse/list")

    def test_check_connection_action_stores_result(self):
        self.connection.action_check_connection()
        self.assertEqual(self.connection.connection_test_result, "Подключение доступно.")

    def test_normalize_posting(self):
        adapter = OzonAdapter(
            self.env, self._ozon_connection(), client=FakeOzonClient({})
        )
        posting = adapter._normalize_posting(
            {
                "posting_number": "123-1",
                "status": "awaiting_packaging",
                "in_process_at": "2026-01-01T00:00:00Z",
                "products": [
                    {"offer_id": "SKU-1", "name": "Test", "quantity": "2", "price": "100.00"}
                ],
            }
        )
        self.assertEqual(posting["posting_number"], "123-1")
        self.assertEqual(posting["products"][0]["quantity"], 2)
        self.assertEqual(posting["products"][0]["price"], 100.0)

    def test_fetch_orders_uses_v4_and_parses_money_object(self):
        client = FakeOzonClient(
            {
                "postings": [
                    {
                        "posting_number": "123-1",
                        "order_number": "ORDER-1",
                        "status": "awaiting_packaging",
                        "products": [
                            {
                                "offer_id": "SKU-1",
                                "sku": 111,
                                "name": "Test",
                                "quantity": 1,
                                "price": {"amount": "100.00", "currency": "RUB"},
                            }
                        ],
                    }
                ],
                "has_next": False,
                "cursor": "",
            }
        )
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        postings = adapter.fetch_orders(datetime(2026, 1, 1))
        self.assertEqual(client.calls[0][0], "/v4/posting/fbs/list")
        self.assertLessEqual(client.calls[0][1]["limit"], 100)
        self.assertEqual(postings[0]["posting_number"], "123-1")
        self.assertEqual(postings[0]["products"][0]["price"], 100.0)
        self.assertEqual(postings[0]["products"][0]["currency_code"], "RUB")

    def test_normalize_posting_keeps_order_identity_and_currency(self):
        adapter = OzonAdapter(
            self.env, self._ozon_connection(), client=FakeOzonClient({})
        )
        posting = adapter._normalize_posting(
            {
                "posting_number": "123-1",
                "order_number": "ORDER-1",
                "status": "cancelled_from_split_pending",
                "cancellation": {"cancel_reason_id": 1},
                "products": [
                    {
                        "offer_id": "SKU-1",
                        "name": "Test",
                        "quantity": 1,
                        "price": "100.00",
                        "currency_code": "RUB",
                    }
                ],
            }
        )
        self.assertEqual(posting["order_number"], "ORDER-1")
        self.assertEqual(posting["currency_code"], "RUB")
        self.assertTrue(posting["cancelled"])
        self.assertEqual(posting["status"], "cancelled_from_split_pending")

    def _attribute_for_search(self, connection):
        category = self.env["retail.marketplace.category"].create(
            {
                "connection_id": connection.id,
                "description_category_id": 10,
                "type_id": 20,
                "name": "Category",
                "type_name": "Type",
            }
        )
        return self.env["retail.marketplace.attribute"].create(
            {
                "connection_id": connection.id,
                "category_id": category.id,
                "attribute_id": 85,
                "name": "Brand",
                "type": "String",
                "dictionary_id": 5,
            }
        )

    def test_search_attribute_values_uses_search_endpoint(self):
        connection = self._ozon_connection()
        attribute = self._attribute_for_search(connection)
        client = FakeOzonClient({"result": [{"id": 1, "value": "Brand A"}]})
        adapter = OzonAdapter(self.env, connection, client=client)
        values = adapter.search_attribute_values(attribute, "Brand", limit=25)
        self.assertEqual(values[0]["value"], "Brand A")
        path, payload = client.calls[0]
        self.assertEqual(path, "/v1/description-category/attribute/values/search")
        self.assertEqual(payload["attribute_id"], 85)
        self.assertEqual(payload["description_category_id"], 10)
        self.assertEqual(payload["type_id"], 20)
        self.assertEqual(payload["value"], "Brand")
        self.assertEqual(payload["limit"], 25)

    def test_search_attribute_values_empty_query_uses_first_page(self):
        connection = self._ozon_connection()
        attribute = self._attribute_for_search(connection)
        client = FakeOzonClient(
            {
                "result": [{"id": 1, "value": "Brand A"}],
                "has_next": False,
            }
        )
        adapter = OzonAdapter(self.env, connection, client=client)
        values = adapter.search_attribute_values(attribute, "", limit=25)
        self.assertEqual(values[0]["value"], "Brand A")
        path, payload = client.calls[0]
        self.assertEqual(path, "/v1/description-category/attribute/values")
        self.assertEqual(payload["limit"], 25)

    def test_import_pictures_uses_v2_and_offer_id(self):
        client = FakeOzonClient({"task_id": 555})
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        task_id = adapter.import_pictures(
            "SKU-1",
            ["https://example.com/a.jpg"],
            "https://example.com/a.jpg",
        )
        self.assertEqual(task_id, 555)
        path, payload = client.calls[0]
        self.assertEqual(path, "/v2/product/pictures/import")
        self.assertEqual(payload["items"][0]["offer_id"], "SKU-1")
        self.assertEqual(
            payload["items"][0]["primary_image"],
            "https://example.com/a.jpg",
        )

    def test_set_visibility_reports_items_errors(self):
        client = FakeOzonClient(
            {
                "items": [],
                "items_errors": [
                    {
                        "sku": 111,
                        "code": "seller_is_not_connected_to_ozon_logistics_and_select",
                    }
                ],
            }
        )
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        with self.assertRaises(UserError):
            adapter.set_visibility(111, "NONE")

    def test_push_stocks_uses_v2_endpoint_and_required_fields(self):
        client = FakeOzonClient(
            {"result": [{"offer_id": "SKU-1", "updated": True, "errors": []}]}
        )
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        adapter.push_stocks(
            [
                {
                    "offer_id": "SKU-1",
                    "product_id": 1001,
                    "quant_size": 1,
                    "stock": 5,
                    "warehouse_id": 123,
                }
            ]
        )
        path, payload = client.calls[0]
        self.assertEqual(path, "/v2/products/stocks")
        stock = payload["stocks"][0]
        self.assertEqual(stock["product_id"], 1001)
        self.assertEqual(stock["quant_size"], 1)
        self.assertEqual(stock["warehouse_id"], 123)
        self.assertEqual(stock["stock"], 5)

    def test_push_prices_sends_currency_and_vat(self):
        client = FakeOzonClient(
            {"result": [{"offer_id": "SKU-1", "updated": True, "errors": []}]}
        )
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        adapter.push_prices(
            [
                {
                    "offer_id": "SKU-1",
                    "price": 150.0,
                    "currency_code": "RUB",
                    "vat": "0.2",
                }
            ]
        )
        path, payload = client.calls[0]
        self.assertEqual(path, "/v1/product/import/prices")
        self.assertEqual(payload["prices"][0]["price"], "150.00")
        self.assertEqual(payload["prices"][0]["currency_code"], "RUB")
        self.assertEqual(payload["prices"][0]["vat"], "0.2")
