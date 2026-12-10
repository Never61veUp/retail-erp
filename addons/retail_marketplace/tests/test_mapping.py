from unittest.mock import patch

from psycopg2 import IntegrityError
from odoo.tests import tagged

from .common import MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceMapping(MarketplaceCase):
    def _mapping(self, offer_id, **values):
        return self.env["retail.marketplace.mapping"].create(
            dict(
                {"connection_id": self.connection.id, "external_offer_id": offer_id},
                **values,
            )
        )

    def test_duplicate_mapping_is_rejected(self):
        self._mapping("DUP-1")
        with self.assertRaises(IntegrityError):
            self._mapping("DUP-1")
            self.env.flush_all()

    def test_auto_match_by_barcode(self):
        mapping = self._mapping(
            "CARD-1",
            external_barcode="4600000000011",
        )
        mapping.apply_auto_match()
        self.assertEqual(mapping.product_id, self.product)
        self.assertEqual(mapping.state, "mapped")
        self.assertEqual(mapping.source, "auto")

    def test_auto_match_by_default_code(self):
        mapping = self._mapping("SKU-1")
        mapping.apply_auto_match()
        self.assertEqual(mapping.product_id, self.product)
        self.assertEqual(mapping.state, "mapped")

    def test_create_product_from_card(self):
        mapping = self._mapping(
            "NEW-OFFER",
            external_name="New card product",
            external_barcode="4600000000099",
        )
        mapping.action_create_product()
        self.assertTrue(mapping.product_id)
        self.assertEqual(mapping.product_id.default_code, "NEW-OFFER")
        self.assertEqual(mapping.product_id.barcode, "4600000000099")
        self.assertEqual(mapping.state, "mapped")

    def test_ambiguous_match_becomes_conflict(self):
        other = self._make_product("SKU-OTHER")
        mapping = self._mapping("AMBIGUOUS")
        with patch.object(
            type(mapping),
            "_find_candidates",
            lambda record: self.product | other,
        ):
            mapping.apply_auto_match()
        self.assertFalse(mapping.product_id)
        self.assertTrue(mapping.conflict)
        self.assertEqual(mapping.state, "conflict")

    def test_manual_resolution_clears_conflict(self):
        mapping = self._mapping("SKU-1")
        mapping.write({"conflict": True})
        self.assertEqual(mapping.state, "conflict")
        mapping.write({"product_id": self.product.id})
        self.assertEqual(mapping.state, "mapped")
        self.assertFalse(mapping.conflict)
        self.assertEqual(mapping.source, "manual")

    def test_clear_product(self):
        mapping = self._mapping("SKU-1", product_id=self.product.id)
        mapping.action_clear_product()
        self.assertFalse(mapping.product_id)
        self.assertEqual(mapping.state, "unmapped")

    def test_state_search_filters(self):
        self._mapping("SKU-1", product_id=self.product.id)
        self._mapping("NOT-MAPPED")
        conflict = self._mapping("CONFLICT")
        conflict.write({"conflict": True})
        Mapping = self.env["retail.marketplace.mapping"]
        connection_domain = [("connection_id", "=", self.connection.id)]
        self.assertEqual(
            Mapping.search_count(connection_domain + [("state", "=", "mapped")]), 1
        )
        self.assertEqual(
            Mapping.search_count(connection_domain + [("state", "=", "conflict")]), 1
        )
        self.assertEqual(
            Mapping.search_count(connection_domain + [("state", "=", "unmapped")]), 1
        )
