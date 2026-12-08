from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import RetailPosCommon


@tagged("post_install", "-at_install")
class TestRetailPosProvisioning(RetailPosCommon):
    def test_provision_creates_managed_config(self):
        config = self._provision()

        self.assertTrue(config.retail_pos_managed)
        self.assertEqual(config.warehouse_id, self.store_warehouse)
        self.assertEqual(config.pricelist_id, self.retail_pricelist)
        self.assertEqual(config.picking_type_id.warehouse_id, self.store_warehouse)
        self.assertTrue(config.payment_method_ids.filtered("is_cash_count"))
        self.assertTrue(config.payment_method_ids.filtered(lambda method: method.type == "bank"))
        self.assertTrue(config.cash_control)
        self.assertIn(self.store_warehouse.name, config.receipt_header)
        self.assertIn(self.company.name, config.receipt_header)

    def test_standard_config_is_unaffected(self):
        config = self.env["pos.config"].create({
            "name": "Standard Register",
            "pricelist_id": False,
            "payment_method_ids": [Command.clear()],
        })

        self.assertFalse(config.retail_pos_managed)

    def test_rerun_updates_without_duplicates(self):
        config = self._provision()
        payment_method_ids = config.payment_method_ids.ids

        same_config = self._provision()

        self.assertEqual(same_config, config)
        self.assertEqual(same_config.payment_method_ids.ids, payment_method_ids)
        self.assertEqual(
            self.env["pos.config"].search_count([
                ("company_id", "=", self.company.id),
                ("warehouse_id", "=", self.store_warehouse.id),
                ("name", "=", self.store_warehouse.name),
                ("retail_pos_managed", "=", True),
            ]),
            1,
        )

    def test_other_name_creates_second_config(self):
        first_config = self._provision(name="Register 1")
        second_config = self._provision(name="Register 2")

        self.assertNotEqual(first_config, second_config)
        self.assertEqual(second_config.warehouse_id, self.store_warehouse)
        self.assertTrue(first_config.retail_pos_managed and second_config.retail_pos_managed)

    def test_reuses_unassigned_cash_method(self):
        cash_journal = self._new_cash_journal()
        existing_method = self.env["pos.payment.method"].create({
            "name": self._register_cash_name(self.store_warehouse, "Register 1"),
            "journal_id": cash_journal.id,
            "company_id": self.company.id,
        })

        config = self._provision(name="Register 1", cash_journal_id=cash_journal.id)

        self.assertEqual(config.payment_method_ids.filtered("is_cash_count"), existing_method)

    def test_cash_journal_of_other_register_is_rejected(self):
        first_config = self._provision(name="Register 1")
        cash_journal = first_config.payment_method_ids.filtered("is_cash_count").journal_id

        with self.assertRaises(UserError):
            self._provision(name="Register 2", cash_journal_id=cash_journal.id)

    def test_missing_journals_raise_user_error(self):
        with self.assertRaises(UserError):
            self._provision(cash_journal_id=False, bank_journal_id=False)

    def test_managed_requires_pricelist(self):
        config = self._provision()

        with self.assertRaises(ValidationError):
            config.write({"pricelist_id": False})

    def test_managed_requires_cash_method(self):
        config = self._provision()
        cash_method = config.payment_method_ids.filtered("is_cash_count")

        with self.assertRaises(ValidationError):
            config.write({"payment_method_ids": [Command.unlink(cash_method.id)]})

    def test_managed_requires_bank_method(self):
        config = self._provision()
        bank_method = config.payment_method_ids.filtered(lambda method: method.type == "bank")

        with self.assertRaises(ValidationError):
            config.write({"payment_method_ids": [Command.unlink(bank_method.id)]})

    def test_managed_requires_real_time_stock(self):
        config = self._provision()
        self.company.point_of_sale_update_stock_quantities = "closing"

        try:
            with self.assertRaises(ValidationError):
                config.write({"retail_pos_managed": True})
        finally:
            self.company.point_of_sale_update_stock_quantities = "real"
