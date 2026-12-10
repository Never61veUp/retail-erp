from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.retail_marketplace.services.http import MarketplaceTransport

from .common import FakeAdapter, MarketplaceCase, posting


class FakeResponse:
    def __init__(self, status_code, payload=None, headers=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def request(self, *args, **kwargs):
        self.calls += 1
        return self.responses.pop(0)


@tagged("post_install", "-at_install")
class TestMarketplacePlatform(MarketplaceCase):
    def test_unknown_marketplace_type_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.env["retail.marketplace.connection"].create(
                {
                    "name": "Unknown",
                    "marketplace_type": "not-a-marketplace",
                    "warehouse_id": self.warehouse.id,
                    "pricelist_id": self.pricelist.id,
                    "partner_id": self.partner.id,
                }
            )

    def test_inactive_connection_is_skipped_by_cron(self):
        self.connection.active = False
        self.connection.env["retail.marketplace.connection"]._cron_sync_all()
        self.assertFalse(FakeAdapter.calls)
        self.assertFalse(
            self.env["retail.marketplace.sync.run"].search(
                [("connection_id", "=", self.connection.id)]
            )
        )

    def test_sync_creates_runs_with_lines(self):
        FakeAdapter.orders = [posting(products=[
            {"offer_id": "UNMAPPED", "name": "Unknown", "quantity": 1, "price": 10.0}
        ])]
        self._run()
        runs = self.env["retail.marketplace.sync.run"].search(
            [("connection_id", "=", self.connection.id)]
        )
        self.assertEqual(
            set(runs.mapped("direction")),
            {"orders", "catalog", "stocks", "prices"},
        )
        orders_run = runs.filtered(lambda run: run.direction == "orders")
        self.assertEqual(orders_run.state, "error")
        self.assertTrue(orders_run.line_ids.filtered(lambda line: line.level == "error"))
        self.assertIn("orders", [call[0] for call in FakeAdapter.calls])

    def test_second_parallel_run_is_rejected(self):
        other_cursor = self.env.registry.cursor()
        try:
            other_cursor.execute(
                "SELECT pg_try_advisory_lock(%s)", (self.connection._lock_key(),)
            )
            with self.assertRaises(UserError):
                self._run()
        finally:
            other_cursor.execute(
                "SELECT pg_advisory_unlock(%s)", (self.connection._lock_key(),)
            )
            other_cursor.close()

    def test_cron_calls_adapter_for_active_connection(self):
        self.connection.env["retail.marketplace.connection"]._cron_sync_all()
        self.assertIn("orders", [call[0] for call in FakeAdapter.calls])

    def test_http_transport_retries_rate_limit(self):
        session = FakeSession(
            [
                FakeResponse(429, headers={"Retry-After": "0"}),
                FakeResponse(200, {"ok": True}),
            ]
        )
        transport = MarketplaceTransport(
            "https://example.invalid",
            sleep=lambda delay: None,
            max_attempts=3,
            backoff=0.01,
        )
        transport.session = session
        result = transport.request("POST", "/test", json={})
        self.assertEqual(result, {"ok": True})
        self.assertEqual(session.calls, 2)
