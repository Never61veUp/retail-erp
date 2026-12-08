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
            client_id="test-client-id",
            api_key="test-api-key",
        )

    def test_check_connection_lists_warehouses(self):
        warehouses = [{"name": "FBS main", "warehouse_id": 123}]
        client = FakeOzonClient({"result": warehouses})
        adapter = OzonAdapter(self.env, self._ozon_connection(), client=client)
        self.assertEqual(adapter.check_connection(), warehouses)
        self.assertEqual(client.calls[0][0], "/v1/warehouse/list")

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
