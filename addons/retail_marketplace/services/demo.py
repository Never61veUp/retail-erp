from .adapter import MarketplaceAdapter, register_adapter


class DemoAdapter(MarketplaceAdapter):
    OFFER_ID = "DEMO-SKU-1"
    UNKNOWN_OFFER_ID = "DEMO-UNKNOWN"

    def _scenario(self):
        return self.connection.demo_scenario or "normal"

    def _posting_number(self):
        return f"DEMO-{self.connection.id}-1"

    def fetch_orders(self, since):
        scenario = self._scenario()
        products = [
            {
                "offer_id": self.UNKNOWN_OFFER_ID
                if scenario == "unmapped"
                else self.OFFER_ID,
                "sku": 111,
                "name": "Demo product",
                "quantity": 999 if scenario == "shortage" else (1 if scenario == "partial" else 2),
                "price": 100.0,
                "currency_code": self.connection.currency_id.name or "RUB",
            }
        ]
        return [
            {
                "posting_number": self._posting_number(),
                "order_number": f"DEMO-ORDER-{self.connection.id}",
                "status": "cancelled" if scenario == "cancelled" else "awaiting_packaging",
                "cancelled": scenario == "cancelled",
                "currency_code": self.connection.currency_id.name or "RUB",
                "products": products,
            }
        ]

    def _record(self, label, items):
        text = "%s: %s" % (label, items)
        current = self.connection.demo_last_result or ""
        self.connection.write({"demo_last_result": (current + "\n" + text).strip()})

    def push_stocks(self, items):
        self._record("stocks", items)
        if self._scenario() == "item_error":
            return {item["offer_id"]: "Демо: остаток отклонён" for item in items}
        return {item["offer_id"]: None for item in items}

    def push_prices(self, items):
        self._record("prices", items)
        if self._scenario() == "item_error":
            return {item["offer_id"]: "Демо: цена отклонена" for item in items}
        return {item["offer_id"]: None for item in items}

    def pull_catalog(self, last_id=None, limit=1000):
        if last_id:
            return [], None
        return (
            [
                {
                    "product_id": 1001,
                    "sku": 111,
                    "offer_id": self.OFFER_ID,
                    "archived": False,
                },
                {
                    "product_id": 1002,
                    "sku": 222,
                    "offer_id": self.UNKNOWN_OFFER_ID,
                    "archived": False,
                },
            ],
            None,
        )

    def fetch_products_info(self, offer_ids):
        mapping = {
            self.OFFER_ID: {
                "id": 1001,
                "sku": 111,
                "offer_id": self.OFFER_ID,
                "name": "Demo product",
                "barcodes": ["4600000000011"],
                "description_category_id": 10,
                "type_id": 20,
                "is_archived": False,
                "statuses": {"moderate_status": "approved", "status": "processed"},
            },
            self.UNKNOWN_OFFER_ID: {
                "id": 1002,
                "sku": 222,
                "offer_id": self.UNKNOWN_OFFER_ID,
                "name": "Demo unknown",
                "barcodes": ["4600000000028"],
                "description_category_id": 10,
                "type_id": 20,
                "is_archived": False,
                "statuses": {"moderate_status": "pending", "status": "processed"},
            },
        }
        return [mapping[offer] for offer in offer_ids if offer in mapping]

    def pull_categories(self):
        return [
            {
                "description_category_id": 10,
                "category_name": "Demo category",
                "type_id": 20,
                "type_name": "Demo type",
                "disabled": False,
                "children": [],
            }
        ]

    def pull_category_attributes(self, category):
        return [
            {
                "id": 1,
                "name": "Demo attribute",
                "description": "",
                "type": "String",
                "dictionary_id": 5,
                "is_required": True,
                "max_value_count": 1,
                "attribute_complex_id": 0,
                "group_name": "Demo group",
            }
        ]

    def pull_attribute_values(self, attribute, last_id=None, limit=1000):
        values = [{"id": 501, "value": "Demo value", "info": "", "picture": ""}]
        return (values if not last_id else [], None, False)

    def search_attribute_values(self, attribute, query, limit=50):
        values = [
            {"id": 501, "value": "Demo value", "info": ""},
            {"id": 502, "value": "Нет бренда", "info": ""},
        ]
        if query:
            values = [
                value
                for value in values
                if query.lower() in (value.get("value") or "").lower()
            ]
        return values[:limit]

    def push_product(self, payload):
        self._record("product", payload)
        return 9001

    def poll_import_task(self, task_id):
        if self._scenario() == "item_error":
            return [
                {
                    "offer_id": self.OFFER_ID,
                    "product_id": 1001,
                    "status": "failed",
                    "errors": [{"message": "Демо: карточка отклонена"}],
                }
            ]
        return [
            {
                "offer_id": self.OFFER_ID,
                "product_id": 1001,
                "status": "imported",
                "errors": [],
            }
        ]

    def import_pictures(self, offer_id, images, primary_image=None):
        self._record(
            "pictures",
            {"offer_id": offer_id, "images": images, "primary_image": primary_image},
        )
        return 9101

    def set_visibility(self, sku, placement):
        self._record("visibility", {"sku": sku, "placement": placement})
        return True

    def get_visibility(self, sku_ids):
        return [{"sku": int(sku), "showcases_visibility": "OZON"} for sku in sku_ids]

    def set_archive(self, product_ids, archive=True):
        self._record("archive", {"product_ids": product_ids, "archive": archive})
        return True

    def change_offer_id(self, product_id, current_offer_id, new_offer_id):
        self._record(
            "offer_id",
            {
                "product_id": product_id,
                "offer_id": current_offer_id,
                "new_offer_id": new_offer_id,
            },
        )
        return {"errors": []}


register_adapter("demo", DemoAdapter)
