from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round


class RetailLoyaltyCheckout(models.Model):
    _name = "retail.loyalty.checkout"
    _description = "Резерв скидки по розничной программе"
    _order = "id desc"

    order_id = fields.Many2one("pos.order", index=True, ondelete="set null")
    order_uuid = fields.Char(required=True, index=True)
    active_order_uuid = fields.Char(compute="_compute_active_order_uuid", store=True)
    card_id = fields.Many2one("loyalty.card", required=True, index=True, ondelete="restrict")
    company_id = fields.Many2one(related="rule_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="rule_id.currency_id")
    rule_id = fields.Many2one("retail.loyalty.rule.version", required=True, ondelete="restrict")
    state = fields.Selection([
        ("reserved", "Зарезервировано"),
        ("started", "Ожидает подтверждения оплаты"),
        ("applied", "Применено"),
        ("cancelled", "Отменено"),
    ], default="reserved", required=True, index=True)
    kind = fields.Selection([("points", "Скидка за баллы"), ("offer", "Скидка по сегменту")],
                            default="points", required=True, index=True)
    reserved_at = fields.Datetime(required=True)
    resolved_at = fields.Datetime()
    points = fields.Float(required=True, digits=(16, 2))
    discount = fields.Monetary(required=True)
    cart = fields.Json(required=True)
    fiscal_position_id = fields.Many2one("account.fiscal.position", ondelete="restrict")
    actor_id = fields.Many2one("res.users", required=True, ondelete="restrict")

    _one_active_per_order = models.Constraint("UNIQUE(active_order_uuid)", "Для чека уже создан резерв.")

    @api.depends("state", "order_uuid")
    def _compute_active_order_uuid(self):
        for checkout in self:
            checkout.active_order_uuid = checkout.order_uuid if checkout.state != "cancelled" else False

    def _retail_reserve(self, order, rule, actor, kind):
        checkouts = self.sudo()
        if kind == "offer":
            rule._retail_lock_offer()
        card = rule.program_id._retail_find_card(order.partner_id, create=kind == "offer")
        if not card:
            raise UserError(_("У покупателя пока нет доступных баллов."))
        card._retail_lock()
        previous = checkouts.search([("active_order_uuid", "=", order.uuid)], limit=1)
        if previous.state in ("reserved", "started"):
            if previous.kind != kind:
                raise UserError(_("Снимите текущую скидку перед выбором другой."))
            previous._check_cart()
            return previous
        if previous.state == "applied":
            raise UserError(_("Скидка для этого чека уже проведена."))
        if kind == "offer":
            offer = order._retail_segment_offer(rule)
            if not offer:
                raise UserError(_("Предложение истекло или лимит исчерпан. Пересчитайте чек."))
            points = 0
            target = order.amount_total * offer["percent"] / 100
        else:
            available = card._retail_available_points()
            points = float_round(
                min(available, order.amount_total / rule.point_value),
                precision_digits=2, rounding_method="DOWN",
            )
            if points < rule.minimum_points:
                raise UserError(_("Доступно баллов: %(points)s. Пересчитайте чек.", points=available))
            target = points * rule.point_value
        cart, discount = order._retail_quote_discount(target)
        checkout = checkouts.create({
            "order_id": order.id,
            "order_uuid": order.uuid,
            "card_id": card.id,
            "rule_id": rule.id,
            "state": "reserved",
            "kind": kind,
            "reserved_at": fields.Datetime.now(),
            "points": points,
            "discount": discount,
            "cart": cart,
            "fiscal_position_id": order.fiscal_position_id.id,
            "actor_id": actor.id,
        })
        checkout._set_line_discounts("discount")
        return checkout

    def _set_line_discounts(self, field):
        self.ensure_one()
        for line in self.order_id.lines:
            entry = self.cart.get(line.uuid)
            if entry:
                line.discount = entry[field]
        self.order_id._compute_prices()

    def _check_cart(self):
        self.ensure_one()
        order = self.order_id
        expected = {
            uuid: {key: value for key, value in entry.items() if key != "base_discount"}
            for uuid, entry in self.cart.items()
        }
        if (
            order.partner_id != self.card_id.partner_id
            or order.company_id != self.rule_id.company_id
            or order.fiscal_position_id != self.fiscal_position_id
            or order._retail_cart_signature() != expected
        ):
            raise UserError(_("Чек изменился. Снимите скидку и проверьте остаток баллов заново."))

    def _discard_unused_discount(self):
        self.ensure_one()
        if self.state != "reserved":
            return False
        expected = {
            uuid: {**{key: value for key, value in entry.items() if key != "base_discount"},
                   "discount": entry["base_discount"]}
            for uuid, entry in self.cart.items()
        }
        if self.order_id._retail_cart_signature() != expected:
            return False
        self.card_id._retail_lock()
        self.write({"state": "cancelled", "resolved_at": fields.Datetime.now()})
        return True

    def _begin(self):
        self.ensure_one()
        self._check_cart()
        if self.state == "reserved":
            if self.kind == "offer" and (
                self.order_id._retail_checkout_rule() != self.rule_id
                or not self.order_id._retail_segment_offer(self.rule_id, exclude=self)
            ):
                raise UserError(_("Предложение больше не действует. Снимите скидку и пересчитайте чек."))
            self.state = "started"
        elif self.state != "started":
            raise UserError(_("Скидка больше не зарезервирована."))

    def _cancel(self, confirmed=False):
        self.ensure_one()
        self.card_id._retail_lock()
        if self.state in ("cancelled", "applied"):
            return
        if self.order_id.payment_ids or self.order_id.state in ("paid", "done"):
            raise UserError(_("Оплата уже записана. Проверьте платёж перед отменой скидки."))
        if self.state == "started" and not confirmed:
            raise UserError(_("Подтвердите отмену оплаты перед снятием скидки."))
        self._set_line_discounts("base_discount")
        self.write({"state": "cancelled", "resolved_at": fields.Datetime.now()})

    def action_confirm_cancel(self):
        self.ensure_one()
        self.check_access("read")
        self.card_id._retail_check_manager()
        self.sudo()._cancel(confirmed=True)

    def _finalize(self):
        self.ensure_one()
        self.card_id._retail_lock()
        if self.state == "applied":
            return
        if self.state != "started":
            raise UserError(_("Подтвердите скидку перед оплатой."))
        self._check_cart()
        if not self.order_id._retail_fully_paid():
            raise UserError(_("Скидка за баллы доступна при полной оплате на кассе."))
        if self.points:
            self.card_id._retail_record_movement(
                "use", used=self.points, order=self.order_id,
                description=_("Списание баллов за кассовый чек %s", self.order_id.display_name),
            )
        self.order_id.retail_loyalty_discount = self.discount
        self.write({"state": "applied", "resolved_at": fields.Datetime.now()})

    def _payload(self):
        self.ensure_one()
        return {
            "state": self.state,
            "kind": self.kind,
            "points": self.points,
            "discount": self.discount,
            "line_discounts": {
                uuid: entry["base_discount" if self.state == "cancelled" else "discount"]
                for uuid, entry in self.cart.items()
            },
            "base_discounts": {uuid: entry["base_discount"] for uuid, entry in self.cart.items()},
        }
