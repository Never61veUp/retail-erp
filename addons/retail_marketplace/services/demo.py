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
                "name": "Demo product",
                "quantity": 999 if scenario == "shortage" else 2,
                "price": 100.0,
            }
        ]
        return [
            {
                "posting_number": self._posting_number(),
                "status": "cancelled" if scenario == "cancelled" else "awaiting_packaging",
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


register_adapter("demo", DemoAdapter)
