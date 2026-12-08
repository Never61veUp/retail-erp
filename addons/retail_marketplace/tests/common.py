import uuid

from odoo.tests import TransactionCase, tagged

from odoo.addons.retail_marketplace.services.adapter import (
    MarketplaceAdapter,
    register_adapter,
)


class FakeAdapter(MarketplaceAdapter):
    calls = []
    orders = []
    stock_results = {}
    price_results = {}
    stock_payloads = []
    price_payloads = []

    def fetch_orders(self, since):
        FakeAdapter.calls.append(("orders", since))
        return [dict(posting) for posting in FakeAdapter.orders]

    def push_stocks(self, items):
        payload = [dict(item) for item in items]
        FakeAdapter.calls.append(("stocks", payload))
        FakeAdapter.stock_payloads.append(payload)
        return {
            item["offer_id"]: FakeAdapter.stock_results.get(item["offer_id"])
            for item in items
        }

    def push_prices(self, items):
        payload = [dict(item) for item in items]
        FakeAdapter.calls.append(("prices", payload))
        FakeAdapter.price_payloads.append(payload)
        return {
            item["offer_id"]: FakeAdapter.price_results.get(item["offer_id"])
            for item in items
        }


register_adapter("fake", FakeAdapter, replace=True)


def reset_fake_adapter():
    FakeAdapter.calls = []
    FakeAdapter.orders = []
    FakeAdapter.stock_results = {}
    FakeAdapter.price_results = {}
    FakeAdapter.stock_payloads = []
    FakeAdapter.price_payloads = []


def posting(number="POST-1", status="awaiting_packaging", products=None):
    return {
        "posting_number": number,
        "status": status,
        "products": products
        if products is not None
        else [
            {
                "offer_id": "SKU-1",
                "name": "Test product",
                "quantity": 2,
                "price": 100.0,
            }
        ],
    }


@tagged("post_install", "-at_install")
class MarketplaceCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        reset_fake_adapter()
        cls.company = cls.env.company
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.pricelist = cls.env["product.pricelist"].create(
            {
                "name": "Marketplace Test",
                "currency_id": cls.company.currency_id.id,
            }
        )
        cls.env["product.pricelist.item"].create(
            {
                "pricelist_id": cls.pricelist.id,
                "applied_on": "3_global",
                "compute_price": "fixed",
                "fixed_price": 100.0,
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Marketplace Buyer", "customer_rank": 1}
        )
        cls.product = cls._make_product(
            "SKU-1", barcode="4600000000011", list_price=100.0
        )
        cls.connection = cls._make_connection()
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.warehouse.lot_stock_id, 10.0
        )

    @classmethod
    def _make_product(cls, code, barcode=None, list_price=100.0, name=None):
        template = cls.env["product.template"].create(
            {
                "name": name or f"Product {code}",
                "type": "consu",
                "is_storable": True,
                "purchase_ok": True,
                "sale_ok": True,
                "list_price": list_price,
            }
        )
        product = template.product_variant_id
        product.write({"default_code": code, "barcode": barcode or False})
        return product

    @classmethod
    def _make_connection(cls, **overrides):
        values = {
            "name": "Marketplace test connection",
            "marketplace_type": "fake",
            "warehouse_id": cls.warehouse.id,
            "pricelist_id": cls.pricelist.id,
            "partner_id": cls.partner.id,
            "client_id": "test-client",
            "api_key": "test-secret",
        }
        values.update(overrides)
        return cls.env["retail.marketplace.connection"].create(values)

    def setUp(self):
        super().setUp()
        reset_fake_adapter()

    def _make_user(self, groups=None):
        field_name = (
            "group_ids"
            if "group_ids" in self.env["res.users"]._fields
            else "groups_id"
        )
        values = {
            "name": "Marketplace User",
            "login": "marketplace_%s@example.com" % uuid.uuid4().hex[:8],
        }
        if groups is not None:
            values[field_name] = [(6, 0, [group.id for group in groups])]
        return self.env["res.users"].create(values)

    def _reserved_qty(self, product):
        quants = self.env["stock.quant"].search([("product_id", "=", product.id)])
        return sum(quants.mapped("reserved_quantity"))

    def _run(self, directions=None):
        from odoo.addons.retail_marketplace.services.sync import run_sync

        run_sync(self.connection, directions=directions)
