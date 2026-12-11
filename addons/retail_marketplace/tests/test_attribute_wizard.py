from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common import FakeAdapter, MarketplaceCase


@tagged("post_install", "-at_install")
class TestAttributeValueWizard(MarketplaceCase):
    def setUp(self):
        super().setUp()
        self.category = self.env["retail.marketplace.category"].create(
            {
                "connection_id": self.connection.id,
                "description_category_id": 10,
                "type_id": 20,
                "name": "Category",
                "type_name": "Type",
            }
        )
        self.brand = self.env["retail.marketplace.attribute"].create(
            {
                "connection_id": self.connection.id,
                "category_id": self.category.id,
                "attribute_id": 85,
                "name": "Бренд",
                "type": "String",
                "dictionary_id": 5,
                "is_required": True,
            }
        )
        self.boolean = self.env["retail.marketplace.attribute"].create(
            {
                "connection_id": self.connection.id,
                "category_id": self.category.id,
                "attribute_id": 23536,
                "name": "Нужен код маркировки",
                "type": "Boolean",
                "dictionary_id": 0,
                "is_required": True,
            }
        )
        self.text = self.env["retail.marketplace.attribute"].create(
            {
                "connection_id": self.connection.id,
                "category_id": self.category.id,
                "attribute_id": 999,
                "name": "Комментарий",
                "type": "String",
                "dictionary_id": 0,
            }
        )
        self.mapping = self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": self.connection.id,
                "external_offer_id": "WIZ-1",
                "product_id": self.product.id,
                "category_id": self.category.id,
                "vat_rate": "0.2",
            }
        )
        self.brand_line = self.env["retail.marketplace.card.attribute"].create(
            {
                "mapping_id": self.mapping.id,
                "attribute_id": self.brand.id,
            }
        )
        self.boolean_line = self.env["retail.marketplace.card.attribute"].create(
            {
                "mapping_id": self.mapping.id,
                "attribute_id": self.boolean.id,
            }
        )
        self.text_line = self.env["retail.marketplace.card.attribute"].create(
            {
                "mapping_id": self.mapping.id,
                "attribute_id": self.text.id,
            }
        )

    def _wizard(self, line, query=False):
        return self.env["retail.marketplace.attribute.value.wizard"].create(
            {
                "mapping_id": self.mapping.id,
                "line_id": line.id,
                "query": query,
            }
        )

    def test_search_caches_values_without_duplicates(self):
        FakeAdapter.attribute_search_results = [
            {"id": 501, "value": "Brand A", "info": ""},
            {"id": 502, "value": "Brand B", "info": ""},
        ]
        wizard = self._wizard(self.brand_line, query="Brand")
        wizard.action_search()
        self.assertEqual(len(wizard.result_ids), 2)
        self.assertEqual(
            self.env["retail.marketplace.attribute.value"].search_count(
                [("attribute_id", "=", self.brand.id)]
            ),
            2,
        )
        wizard.action_search()
        self.assertEqual(len(wizard.result_ids), 2)
        self.assertEqual(
            self.env["retail.marketplace.attribute.value"].search_count(
                [("attribute_id", "=", self.brand.id)]
            ),
            2,
        )

    def test_search_returns_reopen_action(self):
        FakeAdapter.attribute_search_results = [
            {"id": 501, "value": "Brand A", "info": ""}
        ]
        wizard = self._wizard(self.brand_line, query="Brand")
        action = wizard.action_search()
        self.assertEqual(action["res_model"], wizard._name)
        self.assertEqual(action["res_id"], wizard.id)
        self.assertEqual(action["target"], "new")

    def test_apply_value_and_replace(self):
        FakeAdapter.attribute_search_results = [
            {"id": 501, "value": "Brand A", "info": ""},
            {"id": 502, "value": "Brand B", "info": ""},
        ]
        wizard = self._wizard(self.brand_line)
        wizard.action_search()
        wizard.result_ids.filtered(lambda line: line.value == "Brand A").action_apply()
        self.assertEqual(self.brand_line.dictionary_value_id, 501)
        self.assertEqual(self.brand_line.value, "Brand A")
        wizard = self._wizard(self.brand_line)
        wizard.action_search()
        wizard.result_ids.filtered(lambda line: line.value == "Brand B").action_apply()
        self.assertEqual(self.brand_line.dictionary_value_id, 502)
        self.assertEqual(self.brand_line.value, "Brand B")

    def test_boolean_attribute(self):
        wizard = self._wizard(self.boolean_line)
        wizard.action_apply_true()
        self.assertEqual(self.boolean_line.value, "true")
        wizard = self._wizard(self.boolean_line)
        wizard.action_apply_false()
        self.assertEqual(self.boolean_line.value, "false")

    def test_non_dictionary_text(self):
        wizard = self._wizard(self.text_line, query="Произвольный текст")
        wizard.action_apply_text()
        self.assertEqual(self.text_line.value, "Произвольный текст")
        self.assertEqual(self.text_line.dictionary_value_id, 0)

    def test_search_error_does_not_change_line(self):
        with patch.object(
            FakeAdapter,
            "search_attribute_values",
            side_effect=Exception("Ozon unavailable"),
        ):
            wizard = self._wizard(self.brand_line)
            wizard.action_search()
        self.assertIn("Ozon unavailable", wizard.search_message)
        self.assertFalse(self.brand_line.dictionary_value_id)
        self.assertFalse(self.brand_line.value)

    def test_default_line_prefers_empty_required_dictionary(self):
        model = self.env["retail.marketplace.attribute.value.wizard"].with_context(
            active_id=self.mapping.id,
            active_model="retail.marketplace.mapping",
        )
        self.assertEqual(model._default_mapping_id(), self.mapping.id)
        self.assertEqual(model._default_line_id(), self.brand_line.id)

    def test_wizard_form_opens(self):
        wizard = self._wizard(self.brand_line)
        with Form(wizard) as form:
            form.query = "Brand"

    def test_user_without_group_cannot_create_wizard(self):
        user = self._make_user([])
        with self.assertRaises(AccessError):
            self.env["retail.marketplace.attribute.value.wizard"].with_user(user).create(
                {
                    "mapping_id": self.mapping.id,
                    "line_id": self.brand_line.id,
                }
            )

    def test_wizard_requires_category(self):
        self.mapping.write({"category_id": False, "description_category_id": 0, "type_id": 0})
        wizard = self._wizard(self.brand_line)
        with self.assertRaises(UserError):
            wizard.action_search()
