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
        data = self.client.post("/v2/warehouse/list", {})
        return data.get("warehouses") or data.get("result") or []

    def fetch_orders(self, since):
        if not since:
            raise UserError(self.env._("Не задана дата начала выгрузки заказов."))
        end = datetime.utcnow()
        postings = []
        cursor = None
        while True:
            payload = {
                "sort_dir": "ASC",
                "filter": {
                    "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "limit": 100,
                "with": {"analytics_data": False, "financial_data": False},
            }
            if cursor:
                payload["cursor"] = cursor
            data = self.client.post("/v4/posting/fbs/list", payload)
            result = data.get("result") or {}
            batch = data.get("postings") or result.get("postings") or []
            postings.extend(self._normalize_posting(posting) for posting in batch)
            cursor = data.get("cursor")
            has_next = data.get("has_next", result.get("has_next"))
            if not has_next or not batch or not cursor:
                break
        return postings

    def _normalize_posting(self, posting):
        products = posting.get("products") or []
        normalized_products = [self._normalize_product(product) for product in products]
        currency = next(
            (
                product["currency_code"]
                for product in normalized_products
                if product["currency_code"]
            ),
            posting.get("currency_code"),
        )
        return {
            "posting_number": posting.get("posting_number"),
            "order_number": posting.get("order_number"),
            "status": posting.get("status") or "",
            "substatus": posting.get("substatus") or "",
            "cancelled": bool(posting.get("cancellation")),
            "created_at": posting.get("in_process_at") or posting.get("created_at"),
            "currency_code": currency,
            "products": normalized_products,
        }

    def _normalize_product(self, product):
        price = product.get("price")
        currency = product.get("currency_code")
        if isinstance(price, dict):
            currency = price.get("currency") or currency
            price = price.get("amount")
        return {
            "offer_id": product.get("offer_id"),
            "sku": product.get("sku"),
            "name": product.get("name"),
            "quantity": int(product.get("quantity") or 0),
            "price": float(price or 0.0),
            "currency_code": currency,
        }

    def pull_catalog(self, last_id=None, limit=1000):
        payload = {
            "filter": {"visibility": "ALL"},
            "limit": int(limit),
        }
        if last_id:
            payload["last_id"] = str(last_id)
        data = self.client.post("/v3/product/list", payload)
        result = data.get("result") or {}
        return result.get("items") or [], result.get("last_id")

    def fetch_products_info(self, offer_ids):
        items = []
        offer_ids = [offer for offer in offer_ids if offer]
        for index in range(0, len(offer_ids), 100):
            chunk = offer_ids[index:index + 100]
            data = self.client.post(
                "/v3/product/info/list",
                {"offer_id": chunk},
            )
            items.extend(data.get("items") or [])
        return items

    def pull_categories(self):
        data = self.client.post("/v1/description-category/tree", {})
        return data.get("result") or []

    def pull_category_attributes(self, category):
        data = self.client.post(
            "/v1/description-category/attribute",
            {
                "description_category_id": category.description_category_id,
                "type_id": category.type_id,
                "language": "DEFAULT",
            },
        )
        return data.get("result") or []

    def pull_attribute_values(self, attribute, last_id=None, limit=1000):
        payload = {
            "attribute_id": attribute.attribute_id,
            "description_category_id": attribute.category_id.description_category_id,
            "type_id": attribute.category_id.type_id,
            "limit": int(limit),
            "language": "DEFAULT",
        }
        if last_id:
            payload["last_value_id"] = int(last_id)
        data = self.client.post("/v1/description-category/attribute/values", payload)
        values = data.get("result") or []
        next_id = values[-1].get("id") if values and data.get("has_next") else None
        return values, next_id, bool(data.get("has_next"))

    def search_attribute_values(self, attribute, query, limit=50):
        if not attribute.category_id:
            return []
        if not query:
            values, _next_id, _has_next = self.pull_attribute_values(
                attribute, last_id=None, limit=limit
            )
            return values
        data = self.client.post(
            "/v1/description-category/attribute/values/search",
            {
                "attribute_id": attribute.attribute_id,
                "description_category_id": attribute.category_id.description_category_id,
                "type_id": attribute.category_id.type_id,
                "value": query,
                "limit": int(limit),
                "language": "DEFAULT",
            },
        )
        return data.get("result") or []

    def push_product(self, payload):
        data = self.client.post("/v3/product/import", {"items": [payload]})
        result = data.get("result") or {}
        return result.get("task_id")

    def poll_import_task(self, task_id):
        data = self.client.post("/v1/product/import/info", {"task_id": int(task_id)})
        result = data.get("result") or {}
        return result.get("items") or []

    def import_pictures(self, offer_id, images, primary_image=None):
        item = {
            "offer_id": offer_id,
            "images": list(images or []),
        }
        if primary_image:
            item["primary_image"] = primary_image
        data = self.client.post(
            "/v2/product/pictures/import",
            {"items": [item]},
        )
        return data.get("task_id")

    def set_visibility(self, sku, placement):
        data = self.client.post(
            "/v1/product/visibility/set",
            {"item_placement": [{"sku": int(sku), "placement": placement}]},
        )
        errors = data.get("items_errors") or []
        if errors:
            messages = []
            for error in errors:
                code = error.get("code") or "error"
                message = error.get("message") or ""
                messages.append(f"{code}: {message}".strip(": "))
            raise UserError("; ".join(messages))
        return data.get("items") or data.get("result")

    def get_visibility(self, sku_ids):
        data = self.client.post(
            "/v1/product/visibility/info",
            {"skus": [str(sku) for sku in sku_ids]},
        )
        return data.get("items") or []

    def set_archive(self, product_ids, archive=True):
        path = "/v1/product/archive" if archive else "/v1/product/unarchive"
        payload = {"product_id": [int(product_id) for product_id in product_ids]}
        data = self.client.post(path, payload)
        return data.get("result")

    def change_offer_id(self, product_id, current_offer_id, new_offer_id):
        data = self.client.post(
            "/v1/product/update/offer-id",
            {
                "update_offer_id": [
                    {
                        "product_id": int(product_id),
                        "offer_id": current_offer_id,
                        "new_offer_id": new_offer_id,
                    }
                ]
            },
        )
        return data

    def push_stocks(self, items):
        if not items:
            return {}
        stocks = []
        for item in items:
            stock = {
                "product_id": int(item["product_id"]),
                "quant_size": int(item.get("quant_size") or 1),
                "stock": int(item["stock"]),
                "warehouse_id": int(item["warehouse_id"]),
                "offer_id": item.get("offer_id"),
            }
            stocks.append(stock)
        data = self.client.post("/v2/products/stocks", {"stocks": stocks})
        return self._parse_item_results(data, "result")

    def push_prices(self, items):
        if not items:
            return {}
        prices = [
            {
                "offer_id": item["offer_id"],
                "price": f"{float(item['price']):.2f}",
                "currency_code": item.get("currency_code") or "RUB",
                "vat": str(item.get("vat") or "0.2"),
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
