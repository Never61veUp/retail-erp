from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceConnection(MarketplaceCase):
    def test_required_settings_are_validated(self):
        with self.assertRaises(ValidationError):
            self.env["retail.marketplace.connection"].create(
                {"name": "Incomplete", "marketplace_type": "fake"}
            )

    def test_ozon_requires_remote_warehouse(self):
        with self.assertRaises(ValidationError):
            self.env["retail.marketplace.connection"].create(
                {
                    "name": "Ozon without warehouse",
                    "marketplace_type": "ozon",
                    "warehouse_id": self.warehouse.id,
                    "pricelist_id": self.pricelist.id,
                    "partner_id": self.partner.id,
                    "currency_id": self.company.currency_id.id,
                }
            )

    def test_secrets_are_hidden_from_non_admin(self):
        user_group = self.env.ref("retail_marketplace.group_marketplace_user")
        user = self._make_user([user_group])
        with self.assertRaises(AccessError):
            self.connection.with_user(user).read(["api_key"])
        with self.assertRaises(AccessError):
            self.connection.with_user(user).read(["client_id"])

    def test_user_cannot_modify_connection(self):
        user_group = self.env.ref("retail_marketplace.group_marketplace_user")
        user = self._make_user([user_group])
        with self.assertRaises(AccessError):
            self.connection.with_user(user).write({"name": "Changed"})
        self.connection.with_user(user).read(["name"])

    def test_manager_can_modify_connection(self):
        manager_group = self.env.ref("retail_marketplace.group_marketplace_manager")
        user = self._make_user([manager_group])
        self.connection.with_user(user).write({"name": "Changed by manager"})
        self.assertEqual(self.connection.name, "Changed by manager")
