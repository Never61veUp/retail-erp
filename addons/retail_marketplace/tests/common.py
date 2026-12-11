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
    catalog_items = []
    product_infos = {}
    categories = []
    category_attributes = []
    attribute_values = []
    attribute_search_results = []
    attribute_search_calls = []
    product_payloads = []
    task_id = 9001
    task_results = []
    picture_payloads = []
    visibility_payloads = []
    archive_payloads = []
    offer_id_payloads = []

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

    def pull_catalog(self, last_id=None, limit=1000):
        FakeAdapter.calls.append(("catalog", last_id))
        if last_id:
            return [], None
        return [dict(item) for item in FakeAdapter.catalog_items], None

    def fetch_products_info(self, offer_ids):
        return [
            dict(FakeAdapter.product_infos[offer])
            for offer in offer_ids
            if offer in FakeAdapter.product_infos
        ]

    def pull_categories(self):
        return [dict(item) for item in FakeAdapter.categories]

    def pull_category_attributes(self, category):
        return [dict(item) for item in FakeAdapter.category_attributes]

    def pull_attribute_values(self, attribute, last_id=None, limit=1000):
        values = [] if last_id else [dict(item) for item in FakeAdapter.attribute_values]
        return values, None, False

    def search_attribute_values(self, attribute, query, limit=50):
        FakeAdapter.attribute_search_calls.append((attribute.id, query, limit))
        values = [dict(item) for item in FakeAdapter.attribute_search_results]
        if query:
            values = [
                value
                for value in values
                if query.lower() in (value.get("value") or "").lower()
            ]
        return values[:limit]

    def push_product(self, payload):
        FakeAdapter.product_payloads.append(dict(payload))
        return FakeAdapter.task_id

    def poll_import_task(self, task_id):
        return [dict(item) for item in FakeAdapter.task_results]

    def import_pictures(self, offer_id, images, primary_image=None):
        FakeAdapter.picture_payloads.append(
            {
                "offer_id": offer_id,
                "images": list(images),
                "primary_image": primary_image,
            }
        )
        return 9101

    def set_visibility(self, sku, placement):
        FakeAdapter.visibility_payloads.append({"sku": sku, "placement": placement})
        return True

    def get_visibility(self, sku_ids):
        return [{"sku": int(sku), "showcases_visibility": "OZON"} for sku in sku_ids]

    def set_archive(self, product_ids, archive=True):
        FakeAdapter.archive_payloads.append(
            {"product_ids": list(product_ids), "archive": archive}
        )
        return True

    def change_offer_id(self, product_id, current_offer_id, new_offer_id):
        FakeAdapter.offer_id_payloads.append(
            {
                "product_id": product_id,
                "offer_id": current_offer_id,
                "new_offer_id": new_offer_id,
            }
        )
        return {"errors": []}


register_adapter("fake", FakeAdapter, replace=True)


def reset_fake_adapter():
    FakeAdapter.calls = []
    FakeAdapter.orders = []
    FakeAdapter.stock_results = {}
    FakeAdapter.price_results = {}
    FakeAdapter.stock_payloads = []
    FakeAdapter.price_payloads = []
    FakeAdapter.catalog_items = []
    FakeAdapter.product_infos = {}
    FakeAdapter.categories = []
    FakeAdapter.category_attributes = []
    FakeAdapter.attribute_values = []
    FakeAdapter.attribute_search_results = []
    FakeAdapter.attribute_search_calls = []
    FakeAdapter.product_payloads = []
    FakeAdapter.task_id = 9001
    FakeAdapter.task_results = []
    FakeAdapter.picture_payloads = []
    FakeAdapter.visibility_payloads = []
    FakeAdapter.archive_payloads = []
    FakeAdapter.offer_id_payloads = []


def posting(number="POST-1", status="awaiting_packaging", products=None, **extra):
    values = {
        "posting_number": number,
        "order_number": "ORDER-%s" % number,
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
    values.update(extra)
    return values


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
            "currency_id": cls.company.currency_id.id,
            "default_vat_rate": "0.2",
            "remote_warehouse_id": 100,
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
