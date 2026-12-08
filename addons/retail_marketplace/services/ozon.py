from datetime import datetime

from odoo.exceptions import UserError

from .adapter import MarketplaceAdapter, register_adapter
from .http import MarketplaceTransport


class OzonClient:
    BASE_URL = "https://api-seller.ozon.ru"

    def __init__(self, client_id, api_key, transport=None):
        self.client_id = client_id
        self.api_key = api_key
        self.transport = transport or MarketplaceTransport(self.BASE_URL)
        self.headers = {
            "Client-Id": str(client_id or ""),
            "Api-Key": str(api_key or ""),
            "Content-Type": "application/json",
        }

    def post(self, path, payload):
        return self.transport.request("POST", path, json=payload, headers=self.headers)


class OzonAdapter(MarketplaceAdapter):
    def __init__(self, env, connection, client=None):
        super().__init__(env, connection, client=client)
        self.client = client or OzonClient(connection.client_id, connection.api_key)

    def check_connection(self):
        data = self.client.post("/v1/warehouse/list", {})
        return data.get("result") or []

    def fetch_orders(self, since):
        if not since:
            raise UserError(self.env._("Не задана дата начала выгрузки заказов."))
        end = datetime.utcnow()
        postings = []
        offset = 0
        while True:
            payload = {
                "dir": "ASC",
                "filter": {
                    "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "limit": 1000,
                "offset": offset,
                "with": {"analytics_data": False, "financial_data": False},
            }
            data = self.client.post("/v3/posting/fbs/list", payload)
            result = data.get("result") or {}
            batch = result.get("postings") or []
            postings.extend(self._normalize_posting(posting) for posting in batch)
            if not result.get("has_next") or not batch:
                break
            offset += len(batch)
        return postings

    def _normalize_posting(self, posting):
        return {
            "posting_number": posting.get("posting_number"),
            "status": posting.get("status") or "",
            "created_at": posting.get("in_process_at") or posting.get("created_at"),
            "products": [
                {
                    "offer_id": product.get("offer_id"),
                    "name": product.get("name"),
                    "quantity": int(product.get("quantity") or 0),
                    "price": float(product.get("price") or 0.0),
                }
                for product in posting.get("products") or []
            ],
        }

    def push_stocks(self, items):
        if not items:
            return {}
        warehouse_id = self.connection.remote_warehouse_id
        stocks = []
        for item in items:
            stock = {"offer_id": item["offer_id"], "stock": int(item["stock"])}
            if warehouse_id:
                stock["warehouse_id"] = warehouse_id
            stocks.append(stock)
        data = self.client.post("/v1/product/import/stocks", {"stocks": stocks})
        return self._parse_item_results(data, "result")

    def push_prices(self, items):
        if not items:
            return {}
        prices = [
            {
                "offer_id": item["offer_id"],
                "price": f"{float(item['price']):.2f}",
                "old_price": "0",
                "currency_code": "RUB",
            }
            for item in items
        ]
        data = self.client.post("/v1/product/import/prices", {"prices": prices})
        return self._parse_item_results(data, "result")

    def _parse_item_results(self, data, key):
        results = {}
        for row in data.get(key) or []:
            offer_id = row.get("offer_id")
            errors = row.get("errors") or []
            if row.get("updated") is False or errors:
                messages = [
                    error.get("message") or str(error)
                    for error in errors
                ] or ["Не обновлено маркетплейсом"]
                results[offer_id] = "; ".join(messages)
            else:
                results[offer_id] = None
        return results


register_adapter("ozon", OzonAdapter)
