from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_round


class PosOrder(models.Model):
    _inherit = "pos.order"

    retail_loyalty_rule_id = fields.Many2one(
        "retail.loyalty.rule.version", readonly=True, copy=False, index=True,
        ondelete="restrict", groups="point_of_sale.group_pos_manager",
    )
    retail_loyalty_partner_id = fields.Many2one(
        "res.partner", string="Участник программы", readonly=True, copy=False,
        index=True, ondelete="restrict", groups="point_of_sale.group_pos_manager",
    )
    retail_loyalty_discount = fields.Monetary(
        string="Скидка по программе", readonly=True, copy=False,
        groups="point_of_sale.group_pos_manager",
    )
    retail_loyalty_checkout_active = fields.Boolean(
        compute="_compute_retail_loyalty_checkout_active", compute_sudo=True,
    )
    retail_loyalty_card_id = fields.Many2one(
        "loyalty.card", readonly=True, copy=False, index=True,
        ondelete="restrict", groups="point_of_sale.group_pos_manager",
    )
    retail_points_processed = fields.Boolean(
        readonly=True, copy=False, groups="point_of_sale.group_pos_manager",
    )

    @api.model
    def _load_pos_data_fields(self, config):
        fields_to_load = super()._load_pos_data_fields(config) or self.fields_get(attributes=[])
        return [
            name for name in fields_to_load
            if not name.startswith("retail_") or name == "retail_loyalty_checkout_active"
        ]

    def _compute_retail_loyalty_checkout_active(self):
        checkouts = self.env["retail.loyalty.checkout"].search([
            ("order_id", "in", self.ids), ("state", "in", ("reserved", "started")),
        ])
        reserved_orders = set(checkouts.order_id.ids)
        for order in self:
            order.retail_loyalty_checkout_active = order.id in reserved_orders

    @api.model
    def _process_order(self, order, existing_order):
        original_session = self.env["pos.session"].browse(order["session_id"])
        order = {name: value for name, value in order.items() if not name.startswith("retail_")}
        order_id = super()._process_order(order, existing_order)
        saved = self.browse(order_id).sudo()
        if saved.state in ("paid", "done"):
            if saved._retail_fully_paid() or saved.lines.refunded_orderline_id:
                saved._retail_link_purchase(original_session.sudo())
            checkout = saved._retail_checkout()
            if checkout and checkout.state != "cancelled" and not checkout._discard_unused_discount():
                checkout._finalize()
            saved._retail_process_points(checkout)
        return order_id

    def _retail_checkout(self):
        self.ensure_one()
        return self.env["retail.loyalty.checkout"].sudo().search([("order_id", "=", self.id)], limit=1)

    def _process_saved_order(self, draft):
        if not draft and self._retail_checkout().state in ("reserved", "started"):
            self._compute_prices()
        return super()._process_saved_order(draft)

    def unlink(self):
        self.check_access("unlink")
        for order in self.filtered(lambda order: order.state in ("draft", "cancel")):
            checkout = order._retail_checkout()
            if checkout.state in ("reserved", "started"):
                checkout._cancel()
        return super().unlink()

    def _retail_fully_paid(self):
        self.ensure_one()
        return self.state in ("paid", "done") and not self.payment_ids.filtered(
            lambda payment: payment.amount and payment.payment_method_id.type == "pay_later"
        )

    def _retail_process_points(self, checkout):
        self.ensure_one()
        rule = self.retail_loyalty_rule_id
        if not rule or self.retail_points_processed:
            return
        if self.lines.refunded_orderline_id:
            self._retail_refund_points()
            return
        if self.is_refund or not self._retail_fully_paid():
            return

        earned = float_round(
            max(self.amount_total - self.tip_amount, 0) * rule.earning_rate,
            precision_digits=2, rounding_method="DOWN",
        )
        spent = checkout.points if checkout.state == "applied" else 0
        if not earned and not spent:
            self.retail_points_processed = True
            return
        card = checkout.card_id if spent else rule.program_id._retail_find_card(
            self.retail_loyalty_partner_id, create=True,
        )
        card._retail_lock()
        if earned:
            card._retail_record_movement(
                "earn", issued=earned, order=self,
                description=_("Начисление за кассовый чек %s", self.display_name),
            )
        self.lines._retail_allocate_points(earned, spent, checkout.cart or {})
        self.write({"retail_loyalty_card_id": card.id, "retail_points_processed": True})

    def _retail_refund_points(self):
        self.ensure_one()
        original_order = self.lines.refunded_orderline_id.order_id
        if len(original_order) != 1 or original_order.company_id != self.company_id:
            return
        card = original_order.retail_loyalty_card_id
        if not card:
            self.retail_points_processed = True
            return
        card._retail_lock()
        restored, reversed_points = 0.0, 0.0
        refund_lines = self.lines.filtered(lambda line: line.refunded_orderline_id and line.qty < 0)
        for original in refund_lines.refunded_orderline_id:
            current = -sum(refund_lines.filtered(lambda line: line.refunded_orderline_id == original).mapped("qty"))
            previous = -sum(original.refund_orderline_ids.filtered(
                lambda line: line.order_id.retail_points_processed and line.qty < 0
            ).mapped("qty"))
            restore_delta, reverse_delta = original._retail_refund_delta(previous, current)
            restored += restore_delta
            reversed_points += reverse_delta
        if restored or reversed_points:
            card._retail_record_movement(
                "refund", issued=restored, used=reversed_points, order=self,
                description=_("Корректировка по возврату %s", self.display_name),
                original_order=original_order,
            )
        self.write({"retail_loyalty_card_id": card.id, "retail_points_processed": True})

    def _retail_cart_signature(self, discount_rate=0):
        self.ensure_one()
        return {
            line.uuid: {
                "product": line.product_id.id,
                "qty": line.qty,
                "price": line.price_unit,
                "taxes": sorted(line.tax_ids_after_fiscal_position.ids),
                "discount": round(
                    line.discount + (100 - line.discount) * discount_rate
                    if line.qty > 0 and line.price_unit > 0 and not line.is_reward_line
                    else line.discount,
                    9,
                ),
            }
            for line in self.lines
        }

    def _retail_quote_discount(self, target):
        self.ensure_one()
        tax_model = self.env["account.tax"]
        def total(signature):
            base_lines = self.lines._prepare_tax_base_line_values()
            for base in base_lines:
                base["discount"] = signature[base["record"].uuid]["discount"]
            tax_model._add_tax_details_in_base_lines(base_lines, self.company_id)
            tax_model._round_base_lines_tax_details(base_lines, self.company_id)
            return tax_model._get_tax_totals_summary(
                base_lines=base_lines, currency=self.currency_id, company=self.company_id,
            )["total_amount_currency"]

        before = self._retail_cart_signature()
        initial = total(before)
        low, high = 0.0, 1.0
        result, discount = before, 0
        for _attempt in range(32):
            rate = (low + high) / 2
            candidate = self._retail_cart_signature(rate)
            candidate_discount = self.currency_id.round(initial - total(candidate))
            if self.currency_id.compare_amounts(candidate_discount, target) > 0:
                high = rate
            else:
                result, discount = candidate, candidate_discount
                low = rate
                if self.currency_id.compare_amounts(discount, target) == 0:
                    break
        if self.currency_id.is_zero(discount) or target - discount > self.currency_id.rounding + 1e-8:
            raise UserError(_("Баллы нельзя применить к составу этого чека."))
        for uuid, entry in result.items():
            entry["base_discount"] = before[uuid]["discount"]
        return result, discount

    def retail_loyalty_checkout(self, operation):
        self.ensure_one()
        self.check_access("write")
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            raise AccessError(_("Операция доступна сотруднику точки продаж."))
        order = self.sudo()
        session = order.session_id
        if session.company_id not in self.env.companies or session.state != "opened":
            raise AccessError(_("Для операции нужна открытая касса доступной компании."))
        if order.state != "draft":
            raise UserError(_("Скидку можно изменить в открытом чеке."))
        checkout = order._retail_checkout()
        if operation == "balance":
            if checkout.state in ("reserved", "started"):
                return checkout._payload()
            rule = order._retail_checkout_rule()
            card = rule.program_id._retail_find_card(order.partner_id) if rule else False
            return {
                "available": card._retail_available_points() if card else 0,
                "offer": order._retail_segment_offer(rule),
            }
        if operation in ("reserve", "reserve_offer"):
            rule = order._retail_checkout_rule()
            if not rule or order.payment_ids:
                raise UserError(_("Проверьте покупателя, программу и состояние оплаты."))
            return self.env["retail.loyalty.checkout"]._retail_reserve(
                order, rule, self.env.user, "offer" if operation == "reserve_offer" else "points",
            )._payload()
        if not checkout:
            raise UserError(_("У чека нет резерва скидки."))
        if operation == "begin":
            checkout._begin()
        elif operation == "cancel":
            checkout._cancel(confirmed=self.env.user.has_group("point_of_sale.group_pos_manager"))
        else:
            raise UserError(_("Неизвестная операция лояльности."))
        return checkout._payload()

    def _retail_checkout_rule(self):
        self.ensure_one()
        program = self.session_id.retail_loyalty_program_id
        if (
            not program or not self.partner_id or self.is_refund
            or self.lines.refunded_orderline_id
            or not self.lines.filtered(lambda line: line.qty > 0 and line.price_unit > 0)
            or program.company_id != self.company_id or program.currency_id != self.currency_id
        ):
            return self.env["retail.loyalty.rule.version"]
        return program._retail_rule_at(fields.Datetime.now())

    def _retail_segment_offer(self, rule, exclude=None):
        self.ensure_one()
        if not rule or not rule.segment_discount_percent:
            return False
        holds = self.env["retail.loyalty.checkout"]
        usage_domain = [
            ("kind", "=", "offer"),
            ("rule_id", "=", rule.id),
            ("state", "in", ("reserved", "started", "applied")),
        ]
        if exclude:
            usage_domain.append(("id", "!=", exclude.id))
        if rule.segment_max_uses and holds.search_count(usage_domain) >= rule.segment_max_uses:
            return False
        if holds.search_count(usage_domain + [("card_id.partner_id", "=", self.partner_id.id)], limit=1):
            return False
        at = fields.Datetime.now()
        period_start = fields.Datetime.subtract(at, days=rule.segment_days)
        purchases = self.search([
            ("id", "!=", self.id),
            ("company_id", "=", self.company_id.id),
            ("retail_loyalty_partner_id", "=", self.partner_id.id),
            ("retail_loyalty_rule_id.program_id", "=", rule.program_id.id),
            ("state", "in", ("paid", "done")),
            ("amount_total", ">", 0),
            ("date_order", ">=", period_start),
            ("date_order", "<=", at),
        ], order="date_order desc")
        count = 0
        for purchase in purchases:
            refunds = purchase.lines.refund_orderline_ids.filtered(
                lambda line: line.order_id.state in ("paid", "done") and line.order_id.date_order <= at
            )
            residual = purchase.amount_total + sum(refunds.mapped("price_subtotal_incl"))
            if purchase.currency_id.compare_amounts(residual, 0) > 0:
                count += 1
                if count >= rule.segment_min_purchases:
                    return {"percent": rule.segment_discount_percent}
        return False

    def confirm_coupon_programs(self, coupon_data):
        program_model = self.env["loyalty.program"].sudo()
        program_ids = [data["program_id"] for data in coupon_data.values() if data.get("program_id")]
        cards = self.env["loyalty.card"].sudo().browse([int(key) for key in coupon_data if int(key) > 0])
        if (program_model.browse(program_ids).exists() | cards.exists().program_id).filtered("retail_managed"):
            raise UserError(_("Розничные баллы проводятся через резерв кассового чека."))
        return super().confirm_coupon_programs(coupon_data)

    def _retail_link_purchase(self, source_session):
        self.ensure_one()
        original_order = self.lines.refunded_orderline_id.order_id
        if original_order:
            if len(original_order) != 1 or original_order.company_id != self.company_id:
                return
            rule = original_order.retail_loyalty_rule_id
            participant = original_order.retail_loyalty_partner_id
        else:
            program = source_session.retail_loyalty_program_id
            participant = self.partner_id
            if (
                self.is_refund
                or not participant
                or not program
                or program.company_id != self.company_id
                or program.currency_id != self.currency_id
            ):
                return
            rule = program._retail_rule_at(self.date_order)
        if participant and rule:
            self.write({
                "retail_loyalty_rule_id": rule.id,
                "retail_loyalty_partner_id": participant.id,
            })
