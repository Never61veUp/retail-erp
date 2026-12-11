from odoo.tests import Form, tagged

from .common import MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceViews(MarketplaceCase):
    def test_actions_and_menus_exist(self):
        for xmlid in (
            "retail_marketplace.action_retail_marketplace_connection",
            "retail_marketplace.action_retail_marketplace_mapping",
            "retail_marketplace.action_retail_marketplace_category",
            "retail_marketplace.action_retail_marketplace_card_task",
            "retail_marketplace.action_retail_marketplace_sync_run",
            "retail_marketplace.menu_retail_marketplace_root",
        ):
            self.assertTrue(self.env.ref(xmlid))

    def test_menu_visible_for_admin(self):
        menu = self.env.ref("retail_marketplace.menu_retail_marketplace_root")
        self.assertIn(menu.id, self.env["ir.ui.menu"]._visible_menu_ids())

    def test_menu_visible_for_sales_user(self):
        menu = self.env.ref("retail_marketplace.menu_retail_marketplace_root")
        sales_group = self.env.ref("sales_team.group_sale_salesman")
        user = self._make_user([sales_group])
        self.assertIn(
            menu.id,
            self.env["ir.ui.menu"].with_user(user)._visible_menu_ids(),
        )

    def test_connection_form_opens(self):
        with Form(self.connection) as form:
            form.name = "Marketplace test connection"

    def test_mapping_form_opens(self):
        mapping = self.env["retail.marketplace.mapping"].create(
            {
                "connection_id": self.connection.id,
                "external_offer_id": "SKU-1",
                "product_id": self.product.id,
            }
        )
        with Form(mapping) as form:
            form.external_offer_id = "SKU-1"

    def test_mapping_fields_have_help(self):
        fields = [
            "connection_id",
            "external_offer_id",
            "external_product_id",
            "external_sku",
            "external_barcode",
            "external_name",
            "marketplace_name",
            "product_id",
            "description_category_id",
            "type_id",
            "category_id",
            "vat_rate",
            "image_urls",
            "primary_image_url",
            "new_offer_id",
            "archived",
            "visibility",
            "moderation_state",
            "sync_error",
            "last_synced_at",
        ]
        model = self.env["retail.marketplace.mapping"]
        for name in fields:
            self.assertTrue(model._fields[name].help, name)
        help_map = model.fields_get(fields, ["help"])
        for name in fields:
            self.assertTrue(help_map[name]["help"], name)

    def test_help_texts_contain_keywords(self):
        fields = self.env["retail.marketplace.mapping"]._fields
        self.assertIn("Ozon", fields["marketplace_name"].help)
        self.assertIn("URL", fields["image_urls"].help)
        self.assertIn("артикул", fields["new_offer_id"].help.lower())

    def test_card_attribute_fields_have_help(self):
        model = self.env["retail.marketplace.card.attribute"]
        for name in ("attribute_id", "dictionary_value_id", "value"):
            self.assertTrue(model._fields[name].help, name)

    def test_mapping_form_has_guidance_and_placeholders(self):
        view = self.env.ref("retail_marketplace.view_retail_marketplace_mapping_form")
        arch = str(view.arch)
        self.assertIn("Как заполнить карточку", arch)
        for placeholder in (
            "Например, SKU-123",
            "Например, 17028651",
            "Например, 91537",
            "Новый offer_id",
        ):
            self.assertIn('placeholder="%s"' % placeholder, arch)

    def test_mapping_form_has_value_picker_button(self):
        view = self.env.ref("retail_marketplace.view_retail_marketplace_mapping_form")
        self.assertIn('name="action_open_value_wizard"', str(view.arch))
