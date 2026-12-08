from copy import deepcopy
from datetime import datetime
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.addons.point_of_sale.tests.common import TestPoSCommon


@tagged("post_install", "-at_install")
class TestRetailLoyalty(TestPoSCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.program = cls.env["loyalty.program"].create({
            "name": "Пилотная лояльность",
            "company_id": cls.basic_config.company_id.id,
            "program_type": "loyalty",
            "pos_ok": False,
            "active": False,
            "retail_managed": True,
        })

    def _rule(self, **values):
        return self.env["retail.loyalty.rule.version"].create({
            "program_id": self.program.id,
            "effective_from": datetime(2026, 1, 1),
            "earning_rate": 0.1,
            "point_value": 1,
            **values,
        })

    def test_select_latest_rule_on_participating_register(self):
        initial = self._rule()
        replacement = self._rule(
            effective_from=datetime(2026, 2, 1),
            effective_until=datetime(2026, 3, 1),
            point_value=2,
        )
        self.assertFalse(self.basic_config._retail_loyalty_rule_at(datetime(2026, 1, 20)))
        self.basic_config.retail_loyalty_program_id = self.program
        self.assertEqual(self.basic_config._retail_loyalty_rule_at(datetime(2026, 1, 20)), initial)
        self.assertEqual(self.basic_config._retail_loyalty_rule_at(datetime(2026, 2, 1)), replacement)
        self.assertFalse(self.basic_config._retail_loyalty_rule_at(datetime(2026, 3, 1)))
        self.assertNotIn(self.program, self.basic_config._get_program_ids())

    def test_reject_program_from_another_company(self):
        other_company = self.env["res.company"].create({"name": "Другая компания"})
        other_program = self.env["loyalty.program"].create({
            "name": "Другая розничная программа",
            "company_id": other_company.id,
            "program_type": "loyalty",
            "active": False,
            "retail_managed": True,
        })
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.basic_config.retail_loyalty_program_id = other_program

    def test_create_program_from_configuration_form(self):
        program = self.env["loyalty.program"].with_context(
            default_active=False,
            default_program_type="loyalty",
            default_pos_ok=False,
            default_retail_managed=True,
        )
        with Form(program, view="retail_loyalty.view_retail_loyalty_program_form") as form:
            form.name = "Новая программа"
            program = form.save()
        self.assertTrue(program.retail_managed)
        self.assertFalse(program.active)

    def _open_retail_pos(self):
        self.config = self.basic_config
        self.config.retail_loyalty_program_id = self.program
        self.open_new_session()
        self.cash_pm = self.config.payment_method_ids.filtered("is_cash_count")[:1]
        self.product = self.create_product("Розничный товар", self.categ_basic, 10.0, 0)

    def _sync_purchase(self, customer=False, quantity=1, at=None, **line_details):
        order_data = self.create_ui_order_data(
            [{"product": self.product, "quantity": quantity, **line_details}],
            customer=customer,
            pos_order_ui_args={"date_order": fields.Datetime.to_string(at)} if at else {},
        )
        self.env["pos.order"].sync_from_ui([order_data])
        return self.env["pos.order"].search([("uuid", "=", order_data["uuid"])], limit=1)

    def test_purchase_and_refund_history_excludes_anonymous_order(self):
        rule = self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1))
        self._open_retail_pos()
        sale = self._sync_purchase(customer=self.customer)
        anonymous = self._sync_purchase()
        refund = self._sync_purchase(
            customer=self.customer, quantity=-1, refunded_orderline_id=sale.lines.id,
        )
        self.assertEqual(sale.retail_loyalty_rule_id, rule)
        self.assertEqual(refund.retail_loyalty_rule_id, rule)
        self.assertFalse(anonymous.retail_loyalty_rule_id)
        action = self.customer.action_retail_loyalty_history()
        self.assertEqual(self.env["pos.order"].search(action["domain"]), sale | refund)

    def _draft_purchase(self):
        order_data = self.create_ui_order_data(
            [(self.product, 1)],
            pos_order_ui_args={"state": "draft", "payment_ids": [], "amount_paid": 0},
            customer=self.customer,
            payments=[(self.cash_pm, 10)],
        )
        self.env["pos.order"].sync_from_ui([order_data])
        return self.env["pos.order"].search([("uuid", "=", order_data["uuid"])], limit=1)

    def _paid_checkout_payload(self, order):
        order.retail_loyalty_checkout("begin")
        payload = self.create_ui_order_data(
            [{
                "product": self.product, "quantity": order.lines.qty,
                "discount": order.lines.discount, "uuid": order.lines.uuid,
            }],
            customer=self.customer,
            payments=[(self.cash_pm, order.amount_total)],
            pos_order_ui_args={"amount_total": order.amount_total},
            uuid=order.uuid,
        )
        payload["lines"] = [list(command) for command in payload["lines"]]
        return payload

    def test_reserved_balance_cannot_be_used_by_second_register(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1))
        self._open_retail_pos()
        card = self.program._retail_find_card(self.customer, create=True)
        card.points = 5
        order = self._draft_purchase()
        self.assertEqual(order.retail_loyalty_checkout("reserve")["points"], 5)
        self.assertEqual(order.retail_loyalty_checkout("reserve")["points"], 5)
        first_config = self.config
        self.config = self.env["pos.config"].create({
            "name": "Вторая касса",
            "retail_loyalty_program_id": self.program.id,
            "payment_method_ids": [(6, 0, first_config.payment_method_ids.filtered(
                lambda method: not method.is_cash_count).ids)],
        })
        self.open_new_session()
        self.cash_pm = self.config.payment_method_ids[:1]
        second_order = self._draft_purchase()
        with self.assertRaisesRegex(UserError, "Доступно баллов"), self.env.cr.savepoint():
            second_order.retail_loyalty_checkout("reserve")
        order.retail_loyalty_checkout("cancel")
        self.assertEqual(second_order.retail_loyalty_checkout("reserve")["points"], 5)

    def test_checkout_is_finalized_after_paid_order_sync(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1), earning_rate=0)
        self._open_retail_pos()
        card = self.program._retail_find_card(self.customer, create=True)
        card.points = 5
        order = self._draft_purchase()
        payload = order.retail_loyalty_checkout("reserve")
        self.assertEqual(payload["discount"], 5)
        order.retail_loyalty_checkout("begin")
        self.assertEqual(order.retail_loyalty_checkout("begin")["state"], "started")
        paid = self._paid_checkout_payload(order)
        self.env["pos.order"].sync_from_ui([deepcopy(paid)])
        self.env["pos.order"].sync_from_ui([deepcopy(paid)])
        order._retail_checkout()._finalize()
        self.assertEqual(order.retail_loyalty_discount, 5)
        self.assertEqual(card.points, 0)
        self.assertEqual(sum(card.history_ids.mapped("used")), 5)

    def test_paid_offline_order_earns_once_using_purchase_time(self):
        now = fields.Datetime.now()
        yesterday = fields.Datetime.subtract(now, days=1)
        rule = self._rule(effective_from=fields.Datetime.subtract(yesterday, days=1))
        self._rule(effective_from=now, earning_rate=0.2)
        self._open_retail_pos()
        offline = self.create_ui_order_data(
            [(self.product, 1)],
            customer=self.customer,
            pos_order_ui_args={"date_order": fields.Datetime.to_string(yesterday)},
        )
        self.assertFalse(self.program._retail_find_card(self.customer))
        self.env["pos.order"].sync_from_ui([deepcopy(offline)])
        self.env["pos.order"].sync_from_ui([deepcopy(offline)])
        order = self.env["pos.order"].search([("uuid", "=", offline["uuid"])])
        card = self.program._retail_find_card(self.customer)
        self.assertEqual(order.retail_loyalty_rule_id, rule)
        self.assertEqual(card.points, 1)
        self.assertEqual(card.history_ids.retail_operation, "earn")

    def test_deferred_payment_does_not_take_part_in_loyalty(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1))
        self._open_retail_pos()
        debt_method = self.config.payment_method_ids.filtered(lambda method: method.type == "pay_later")[:1]
        debt = self.create_ui_order_data(
            [(self.product, 1)],
            customer=self.customer,
            payments=[(debt_method, 10)],
        )
        self.env["pos.order"].sync_from_ui([debt])
        order = self.env["pos.order"].search([("uuid", "=", debt["uuid"])])
        self.assertEqual(order.state, "paid")
        self.assertFalse(order.retail_loyalty_partner_id)
        self.assertFalse(self.program._retail_find_card(self.customer))

    def test_partial_refunds_keep_payment_allocations_and_close_rounding(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1), earning_rate=0.0354)
        self._open_retail_pos()
        sale = self._sync_purchase(customer=self.customer, quantity=3)
        card = sale.retail_loyalty_card_id
        self.assertAlmostEqual(card.points, 1.06, places=2)
        for expected in [0.71, 0.35, 0]:
            refund = self._sync_purchase(
                customer=self.customer, quantity=-1, refunded_orderline_id=sale.lines.id,
            )
            # Reprocessing a refund is a no-op, including after a lost response.
            refund._retail_process_points(refund._retail_checkout())
            self.assertAlmostEqual(card.points, expected, places=2)
        movements = card.history_ids.filtered(lambda line: line.retail_operation == "refund")
        self.assertEqual(len(movements), 3)
        self.assertEqual(movements.retail_original_order_id, sale)
        self.assertAlmostEqual(sum(movements.mapped("used")), 1.06, places=2)

    def test_refund_after_points_were_spent_can_leave_a_negative_balance(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1))
        self._open_retail_pos()
        sale = self._sync_purchase(customer=self.customer)
        card = sale.retail_loyalty_card_id
        discounted = self._draft_purchase()
        discounted.retail_loyalty_checkout("reserve")
        self.env["pos.order"].sync_from_ui([self._paid_checkout_payload(discounted)])
        self.assertAlmostEqual(card.points, 0.9, places=2)
        self._sync_purchase(customer=self.customer, quantity=-1, refunded_orderline_id=sale.lines.id)
        self.assertAlmostEqual(card.points, -0.1, places=2)
        self.assertEqual(card._retail_available_points(), 0)
        self._sync_purchase(customer=self.customer, quantity=2)
        self.assertAlmostEqual(card.points, 1.9, places=2)

    def test_offer_counts_purchases_at_period_boundary_and_partial_returns(self):
        now = datetime(2026, 8, 24, 12, 0, 0)
        boundary = fields.Datetime.subtract(now, days=90)
        self._rule(
            effective_from=fields.Datetime.subtract(boundary, days=1),
            segment_discount_percent=10,
        )
        self._open_retail_pos()
        self._sync_purchase(customer=self.customer, at=fields.Datetime.subtract(boundary, seconds=1))
        with freeze_time(now):
            recent = self._sync_purchase(customer=self.customer, quantity=2, at=now)
            draft = self._draft_purchase()
            self.assertFalse(draft.retail_loyalty_checkout("balance")["offer"])
            oldest = self._sync_purchase(customer=self.customer, at=boundary)
            self.assertEqual(draft.retail_loyalty_checkout("balance")["offer"], {"percent": 10})
            self._sync_purchase(customer=self.customer, quantity=-1, refunded_orderline_id=recent.lines.id)
            self.assertTrue(draft.retail_loyalty_checkout("balance")["offer"])
            self._sync_purchase(customer=self.customer, quantity=-1, refunded_orderline_id=oldest.lines.id)
            self.assertFalse(draft.retail_loyalty_checkout("balance")["offer"])

    def test_offer_limit_and_replacing_offer_with_points_discount(self):
        self._rule(
            effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1),
            segment_min_purchases=1, segment_discount_percent=10, segment_max_uses=1,
        )
        self._open_retail_pos()
        self._sync_purchase(customer=self.customer)
        self._sync_purchase(customer=self.other_customer)
        order = self._draft_purchase()
        offer = order.retail_loyalty_checkout("reserve_offer")
        self.assertEqual(offer["discount"], 1)
        self.assertEqual(offer["points"], 0)
        with self.assertRaisesRegex(UserError, "Снимите текущую скидку"), self.env.cr.savepoint():
            order.retail_loyalty_checkout("reserve")
        second = self._draft_purchase()
        second.partner_id = self.other_customer
        self.assertFalse(second.retail_loyalty_checkout("balance")["offer"])
        order.retail_loyalty_checkout("cancel")
        self.assertEqual(order.retail_loyalty_checkout("reserve")["kind"], "points")
        self.assertEqual(second.retail_loyalty_checkout("reserve_offer")["kind"], "offer")

    def test_offer_expires_before_payment(self):
        now = fields.Datetime.now()
        expires = fields.Datetime.add(now, hours=1)
        self._rule(
            effective_from=fields.Datetime.subtract(now, days=1), effective_until=expires,
            segment_min_purchases=1, segment_discount_percent=10,
        )
        self._open_retail_pos()
        self._sync_purchase(customer=self.customer)
        order = self._draft_purchase()
        order.retail_loyalty_checkout("reserve_offer")
        with freeze_time(expires), self.assertRaisesRegex(UserError, "больше не действует"):
            order.retail_loyalty_checkout("begin")

    def test_manual_adjustment_records_actor_reason_and_time_once(self):
        card = self.program._retail_find_card(self.customer, create=True)
        wizard_model = self.env["retail.loyalty.adjustment"]
        adjustment = wizard_model.create({"card_id": card.id, "points": 12, "reason": "Начальный остаток"})
        with freeze_time("2026-08-25 12:00:00"):
            adjustment.action_apply()
            adjustment.action_apply()
        self.assertEqual(card.points, 12)
        self.assertEqual(card.history_ids.retail_actor_id, self.env.user)
        self.assertEqual(card.history_ids.retail_effective_at, datetime(2026, 8, 25, 12))
        self.assertEqual(card.history_ids.description, "Начальный остаток")
        with self.assertRaisesRegex(ValidationError, "причину"):
            wizard_model.create({"card_id": card.id, "points": 5, "reason": " "}).action_apply()

    def test_summary_reconciles_points_and_reservations_using_rate_at_date(self):
        now = fields.Datetime.now()
        yesterday = fields.Datetime.subtract(now, days=1)
        self._rule(effective_from=fields.Datetime.subtract(now, days=5))
        self._rule(effective_from=now, point_value=2)
        self._open_retail_pos()
        with freeze_time(yesterday):
            sale = self._sync_purchase(customer=self.customer, at=yesterday)
            self.env["retail.loyalty.adjustment"].create({
                "card_id": sale.retail_loyalty_card_id.id, "points": 12, "reason": "Начальный остаток",
            }).action_apply()
        with freeze_time(now):
            draft = self._draft_purchase()
            draft.retail_loyalty_checkout("reserve")
            self.env["pos.order"].sync_from_ui([self._paid_checkout_payload(draft)])
            self._sync_purchase(customer=self.customer, quantity=-1, refunded_orderline_id=sale.lines.id)
            self._draft_purchase().retail_loyalty_checkout("reserve")
            report = self.env["retail.loyalty.balance.report"].create({
                "company_id": self.env.company.id, "program_id": self.program.id,
                "as_of": fields.Date.context_today(self.env.user),
            })
            report.action_calculate()
            self.assertEqual(report.issued_points, 1)
            self.assertEqual(report.used_points, 5)
            self.assertEqual(report.refund_points, -1)
            self.assertEqual(report.adjusted_points, 12)
            self.assertEqual(report.ledger_points, 7)
            self.assertEqual(report.reserved_points, 5)
            self.assertEqual(report.available_points, 2)
            self.assertEqual(report.discount_value, 14)
            self.assertEqual(report.card_delta, 0)
            report.as_of = fields.Date.context_today(self.env.user, timestamp=yesterday)
            report.action_calculate()
            self.assertEqual(report.reserved_points, 0)
            self.assertEqual(report.available_points, 13)
            self.assertEqual(report.discount_value, 13)

    def _retail_test_user(self, role, login):
        return self.env["res.users"].sudo().with_context(no_reset_password=True).create({
            "name": login,
            "login": login,
            "company_id": self.env.company.id,
            "company_ids": [(6, 0, self.env.company.ids)],
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("base.group_allow_export").id,
                self.env.ref(role).id,
            ])],
        })

    def test_cashier_can_quote_but_cannot_export_or_adjust(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1))
        self._open_retail_pos()
        cashier = self._retail_test_user("point_of_sale.group_pos_user", "retail-cashier")
        sale = self._sync_purchase(customer=self.customer)
        draft = self._draft_purchase().with_user(cashier)
        self.assertEqual(draft.retail_loyalty_checkout("balance")["available"], 1)
        for action in [
            lambda: self.customer.with_user(cashier).action_retail_loyalty_history(),
            lambda: sale.retail_loyalty_card_id.with_user(cashier).action_retail_adjust(),
            lambda: sale.retail_loyalty_card_id.with_user(cashier).export_data(["points"]),
            lambda: self.env["retail.loyalty.rule.version"].with_user(cashier).search([]),
        ]:
            with self.assertRaises(AccessError):
                action()
        cashier_fields = draft._load_pos_data_fields(draft.config_id)
        self.assertIn("retail_loyalty_checkout_active", cashier_fields)
        self.assertNotIn("retail_loyalty_partner_id", cashier_fields)

    def test_manager_access_respects_allowed_companies(self):
        manager = self._retail_test_user("point_of_sale.group_pos_manager", "retail-manager")
        local = self.program._retail_find_card(self.customer, create=True)
        remote_company = self.env["res.company"].create({"name": "Чужая компания"})
        remote_program = self.env["loyalty.program"].create({
            "name": "Чужая программа", "company_id": remote_company.id,
            "program_type": "loyalty", "active": False, "retail_managed": True,
        })
        remote = remote_program._retail_find_card(self.customer, create=True)
        local.with_user(manager).action_retail_adjust()
        self.assertEqual(local.with_user(manager).export_data(["points"])["datas"], [[0.0]])
        self.assertNotIn(remote.id, self.env["loyalty.card"].with_user(manager).search([]).ids)
        with self.assertRaises(AccessError):
            remote.with_user(manager).export_data(["points"])
        with self.assertRaises(AccessError):
            self.env["retail.loyalty.balance.report"].with_user(manager).create({
                "company_id": remote_company.id, "program_id": remote_program.id,
            }).action_calculate()

    def test_pilot_cycle_across_two_registers(self):
        self._rule(effective_from=fields.Datetime.subtract(fields.Datetime.now(), days=1))
        self._open_retail_pos()
        purchase = self._sync_purchase(customer=self.customer, quantity=2)
        card = purchase.retail_loyalty_card_id
        self.assertEqual(card.points, 2)

        self.config = self.env["pos.config"].create({
            "name": "Пилотная касса 2",
            "retail_loyalty_program_id": self.program.id,
            "payment_method_ids": [(6, 0, self.config.payment_method_ids.filtered(
                lambda method: method.type == "bank").ids)],
        })
        self.open_new_session()
        self.cash_pm = self.config.payment_method_ids[:1]
        discounted = self._draft_purchase()
        self.assertEqual(discounted.retail_loyalty_checkout("reserve")["discount"], 2)
        self.env["pos.order"].sync_from_ui([self._paid_checkout_payload(discounted)])
        self.assertNotEqual(discounted.config_id, purchase.config_id)
        self.assertAlmostEqual(card.points, 0.8, places=2)

        refund_data = self.create_ui_order_data(
            [{
                "product": self.product, "quantity": -1,
                "refunded_orderline_id": discounted.lines.id, "discount": discounted.lines.discount,
            }],
            customer=self.customer,
            payments=[(self.cash_pm, -8)],
            pos_order_ui_args={"amount_total": -8},
        )
        refund_data["lines"][0][2].update({"price_subtotal": -8, "price_subtotal_incl": -8})
        self.env["pos.order"].sync_from_ui([refund_data])
        report = self.env["retail.loyalty.balance.report"].create({
            "company_id": self.env.company.id, "program_id": self.program.id,
        })
        report.action_calculate()
        self.assertAlmostEqual(report.issued_points, 2.8, places=2)
        self.assertEqual(report.used_points, 2)
        self.assertAlmostEqual(report.refund_points, 1.2, places=2)
        self.assertEqual(report.available_points, 2)
        self.assertEqual(report.card_delta, 0)
