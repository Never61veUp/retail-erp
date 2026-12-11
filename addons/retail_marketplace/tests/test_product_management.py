from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.retail_marketplace.services.cards import (
    archive_card,
    change_offer_id,
    poll_pending_tasks,
    publish_card,
    set_visibility,
    sync_attributes,
    sync_attribute_values,
    sync_categories,
    sync_card_attributes,
    update_pictures,
    validate_images,
)

from .common import FakeAdapter, MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceProductManagement(MarketplaceCase):
    def _catalog_info(self, name="Ozon product"):
        return {
            "id": 1001,
            "sku": 111,
            "offer_id": "SKU-1",
            "name": name,
            "barcodes": ["4600000000011"],
            "description_category_id": 10,
            "type_id": 20,
            "is_archived": False,
            "statuses": {"moderate_status": "approved", "status": "processed"},
        }

    def _prepare_catalog(self):
        FakeAdapter.categories = [
            {
                "description_category_id": 10,
                "category_name": "Demo category",
                "type_id": 20,
                "type_name": "Demo type",
                "disabled": False,
                "children": [],
            }
        ]
        FakeAdapter.category_attributes = [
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
        FakeAdapter.attribute_values = [
            {"id": 501, "value": "Demo value", "info": "", "picture": ""}
        ]
        sync_categories(self.connection)
        category = self.connection.category_ids[:1]
        sync_attributes(category)
        attribute = category.attribute_ids[:1]
        sync_attribute_values(attribute)

    def _card(self, **values):
        defaults = {
            "connection_id": self.connection.id,
            "external_offer_id": "SKU-1",
            "external_product_id": 1001,
            "external_sku": 111,
            "external_barcode": "4600000000011",
            "description_category_id": 10,
            "type_id": 20,
            "vat_rate": "0.2",
            "product_id": self.product.id,
        }
        defaults.update(values)
        return self.env["retail.marketplace.mapping"].create(defaults)

    def test_catalog_import_creates_and_updates_without_overwriting_product(self):
        FakeAdapter.catalog_items = [
            {"product_id": 1001, "sku": 111, "offer_id": "SKU-1", "archived": False}
        ]
        FakeAdapter.product_infos = {"SKU-1": self._catalog_info()}
        self._run(("catalog",))
        mapping = self.connection.mapping_ids.filtered(
            lambda card: card.external_offer_id == "SKU-1"
        )
        self.assertEqual(len(mapping), 1)
        self.assertEqual(int(mapping.external_product_id), 1001)
        self.assertEqual(int(mapping.external_sku), 111)
        self.assertEqual(mapping.external_barcode, "4600000000011")
        self.assertEqual(mapping.product_id, self.product)
        self.assertEqual(self.product.name, "Product SKU-1")
        self.assertEqual(mapping.external_name, "Ozon product")

        self._run(("catalog",))
        self.assertEqual(
            self.connection.mapping_ids.filtered(
                lambda card: card.external_offer_id == "SKU-1"
            ).ids,
            mapping.ids,
        )

    def test_categories_and_attributes_are_cached_without_duplicates(self):
        self._prepare_catalog()
        self.assertEqual(len(self.connection.category_ids), 1)
        category = self.connection.category_ids[:1]
        self.assertEqual(len(category.attribute_ids), 1)
        self.assertEqual(len(category.attribute_ids.value_ids), 1)
        sync_categories(self.connection)
        self.assertEqual(len(self.connection.category_ids), 1)

    def test_categories_are_loaded_from_nested_tree(self):
        FakeAdapter.categories = [
            {
                "description_category_id": 10,
                "category_name": "Root",
                "type_id": 0,
                "children": [
                    {
                        "description_category_id": 10,
                        "category_name": "Root",
                        "type_id": 20,
                        "type_name": "Leaf type",
                        "children": [],
                    }
                ],
            }
        ]
        sync_categories(self.connection)
        category = self.connection.category_ids.filtered(
            lambda item: item.description_category_id == 10 and item.type_id == 20
        )
        self.assertTrue(category)
        self.assertEqual(category.type_name, "Leaf type")

    def test_sync_attributes_creates_required_rows(self):
        self._prepare_catalog()
        mapping = self._card()
        mapping.action_sync_attributes()
        required = mapping.category_id.attribute_ids.filtered("is_required")
        self.assertTrue(required)
        for attribute in required:
            self.assertTrue(
                mapping.attribute_ids.filtered(
                    lambda line: line.attribute_id == attribute
                )
            )

    def test_category_selection_fills_ozon_ids(self):
        category = self.env["retail.marketplace.category"].create(
            {
                "connection_id": self.connection.id,
                "description_category_id": 123,
                "type_id": 456,
                "name": "Category",
                "type_name": "Type",
            }
        )
        form_mapping = self.env["retail.marketplace.mapping"].new(
            {"category_id": category.id}
        )
        form_mapping._onchange_category_id()
        self.assertEqual(form_mapping.description_category_id, 123)
        self.assertEqual(form_mapping.type_id, 456)

        mapping = self._card(
            category_id=category.id,
            description_category_id=0,
            type_id=0,
        )
        self.assertEqual(mapping.description_category_id, 123)
        self.assertEqual(mapping.type_id, 456)

    def test_publish_requires_required_attribute(self):
        self._prepare_catalog()
        mapping = self._card()
        with self.assertRaises(UserError):
            publish_card(mapping)
        category = self.connection.category_ids[:1]
        attribute = category.attribute_ids[:1]
        mapping.attribute_ids.create(
            {
                "mapping_id": mapping.id,
                "attribute_id": attribute.id,
                "dictionary_value_id": 999,
                "value": "Wrong",
            }
        )
        with self.assertRaises(UserError):
            publish_card(mapping)
        mapping.attribute_ids.dictionary_value_id = 501
        mapping.attribute_ids.value = "Demo value"
        task = publish_card(mapping)
        self.assertTrue(task)
        payload = FakeAdapter.product_payloads[-1]
        self.assertEqual(payload["offer_id"], "SKU-1")
        self.assertEqual(payload["description_category_id"], 10)
        self.assertEqual(payload["type_id"], 20)
        self.assertEqual(payload["vat"], "0.2")
        self.assertTrue(payload["attributes"])
        self.assertEqual(mapping.moderation_state, "pending")

    def test_publish_uses_marketplace_name_override(self):
        self._prepare_catalog()
        mapping = self._card(marketplace_name="Ozon override name")
        attribute = self.connection.category_ids[:1].attribute_ids[:1]
        mapping.attribute_ids.create(
            {
                "mapping_id": mapping.id,
                "attribute_id": attribute.id,
                "dictionary_value_id": 501,
                "value": "Demo value",
            }
        )
        publish_card(mapping)
        self.assertEqual(FakeAdapter.product_payloads[-1]["name"], "Ozon override name")

    def test_poll_task_updates_card(self):
        self._prepare_catalog()
        mapping = self._card()
        attribute = self.connection.category_ids[:1].attribute_ids[:1]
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
            {
                "offer_id": "SKU-1",
                "product_id": 1001,
                "status": "imported",
                "errors": [],
            }
        ]
        FakeAdapter.product_infos = {"SKU-1": self._catalog_info()}
        poll_pending_tasks(self.env)
        task = mapping.task_ids[:1]
        self.assertEqual(task.state, "done")
        self.assertEqual(int(mapping.external_product_id), 1001)
        self.assertEqual(int(mapping.external_sku), 111)
        self.assertEqual(mapping.moderation_state, "approved")
        self.assertFalse(mapping.sync_error)

    def test_images_are_validated_and_updated(self):
        mapping = self._card(image_urls="not-a-url")
        self.assertTrue(validate_images(mapping))
        mapping.image_urls = "https://example.com/a.jpg\nhttps://example.com/b.jpg"
        mapping.primary_image_url = "https://example.com/a.jpg"
        self.assertFalse(validate_images(mapping))
        update_pictures(mapping)
        payload = FakeAdapter.picture_payloads[-1]
        self.assertEqual(payload["offer_id"], "SKU-1")
        self.assertEqual(len(payload["images"]), 2)

    def test_visibility_archive_and_offer_id(self):
        mapping = self._card()
        set_visibility(mapping, "OZON")
        self.assertEqual(mapping.visibility, "OZON")
        self.assertEqual(FakeAdapter.visibility_payloads[-1]["sku"], 111)

        archive_card(mapping, archive=True)
        self.assertTrue(mapping.archived)
        self.assertEqual(FakeAdapter.archive_payloads[-1]["product_ids"], [1001])

        change_offer_id(mapping, "SKU-1-NEW")
        self.assertEqual(mapping.external_offer_id, "SKU-1-NEW")
        self.assertEqual(FakeAdapter.offer_id_payloads[-1]["new_offer_id"], "SKU-1-NEW")

    def test_offer_id_duplicate_is_rejected(self):
        mapping = self._card()
        self._card(external_offer_id="OTHER")
        with self.assertRaises(UserError):
            change_offer_id(mapping, "OTHER")

    def test_content_change_is_queued_while_task_is_pending(self):
        self._prepare_catalog()
        mapping = self._card()
        attribute = self.connection.category_ids[:1].attribute_ids[:1]
        mapping.attribute_ids.create(
            {
                "mapping_id": mapping.id,
                "attribute_id": attribute.id,
                "dictionary_value_id": 501,
                "value": "Demo value",
            }
        )
        publish_card(mapping)
        mapping.image_urls = "https://example.com/a.jpg"
        publish_card(mapping)
        self.assertTrue(mapping.queued_update)
        self.assertEqual(len(mapping.task_ids), 1)
        FakeAdapter.task_results = [
            {"offer_id": "SKU-1", "product_id": 1001, "status": "imported", "errors": []}
        ]
        FakeAdapter.product_infos = {"SKU-1": self._catalog_info()}
        poll_pending_tasks(self.env)
        self.assertFalse(mapping.queued_update)
        self.assertEqual(len(mapping.task_ids), 2)
