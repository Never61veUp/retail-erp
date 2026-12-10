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
