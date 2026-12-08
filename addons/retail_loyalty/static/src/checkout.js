import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { SelectionPopup } from "@point_of_sale/app/components/popups/selection_popup/selection_popup";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import OrderPaymentValidation from "@point_of_sale/app/utils/order_payment_validation";
import { ask, makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";

patch(PosStore.prototype, {
    retailLoyaltyHasReservation(order) {
        return Boolean(order.uiState.retailLoyalty || order.retail_loyalty_checkout_active);
    },

    retailLoyaltyError(message) {
        this.env.services.dialog.add(AlertDialog, {
            title: _t("Розничная лояльность"),
            body: message,
        });
    },

    async retailLoyaltyContinueOffline(order) {
        const reservation = order.uiState.retailLoyalty;
        if (!this.data.network.offline || reservation?.state !== "reserved") {
            return false;
        }
        const confirmed = await ask(this.env.services.dialog, {
            title: _t("Касса без связи"),
            body: _t("Убрать бонусную скидку и продолжить обычную покупку?"),
        });
        if (!confirmed) {
            return false;
        }
        for (const line of order.lines) {
            if (Object.hasOwn(reservation.base_discounts, line.uuid)) {
                line.setDiscount(reservation.base_discounts[line.uuid]);
            }
        }
        order.uiState.retailLoyalty = false;
        order.retail_loyalty_checkout_active = false;
        return true;
    },

    async retailLoyaltyCheckout(order, operation, sync = true) {
        if (this.data.network.offline) {
            this.retailLoyaltyError(_t("Для проверки скидки требуется связь с сервером."));
            return;
        }
        try {
            if (sync) {
                await this.syncAllOrders({ orders: [order], throw: true, force: true });
            }
            const result = await this.data.call("pos.order", "retail_loyalty_checkout", [
                [order.id],
                operation,
            ]);
            if (result.line_discounts) {
                for (const line of order.lines) {
                    if (Object.hasOwn(result.line_discounts, line.uuid)) {
                        line.setDiscount(result.line_discounts[line.uuid]);
                    }
                }
                const active = ["reserved", "started"].includes(result.state);
                order.uiState.retailLoyalty = active ? result : false;
                order.retail_loyalty_checkout_active = active;
            }
            return result;
        } catch (error) {
            this.retailLoyaltyError(error.data?.message || _t("Не удалось проверить скидку."));
        }
    },
});

patch(ControlButtons.prototype, {
    async clickRetailLoyalty() {
        const order = this.pos.getOrder();
        if (!order?.getPartner() || !order.lines.length) {
            return;
        }
        if (this.pos.retailLoyaltyHasReservation(order)) {
            const confirmed = await ask(this.env.services.dialog, {
                title: _t("Снять скидку"),
                body: _t("Подтвердите, что оплата по этому чеку отменена."),
            });
            if (confirmed) {
                await this.pos.retailLoyaltyCheckout(order, "cancel", false);
            }
            return;
        }
        const info = await this.pos.retailLoyaltyCheckout(order, "balance");
        if (!info) {
            return;
        }
        const choices = [];
        if (info.available) {
            choices.push({ id: 1, item: "reserve", label: _t("Списать баллы · доступно %s", info.available) });
        }
        if (info.offer) {
            choices.push({
                id: 2, item: "reserve_offer",
                label: _t("Скидка для повторных покупателей · %s%%", info.offer.percent),
            });
        }
        if (!choices.length) {
            this.pos.retailLoyaltyError(_t("Доступных баллов и скидок пока нет."));
            return;
        }
        const operation = await makeAwaitable(this.env.services.dialog, SelectionPopup, {
            title: _t("Применить скидку"),
            list: choices,
        });
        if (operation) {
            await this.pos.retailLoyaltyCheckout(order, operation);
        }
    },
});

patch(PaymentScreen.prototype, {
    async addNewPaymentLine(method) {
        const order = this.currentOrder;
        if (this.pos.retailLoyaltyHasReservation(order)) {
            if (method.type === "pay_later") {
                this.pos.retailLoyaltyError(_t("Бонусная скидка доступна при полной оплате на кассе."));
                return false;
            }
            if (order.uiState.retailLoyalty?.state !== "started") {
                const result = this.pos.data.network.offline
                    ? await this.pos.retailLoyaltyContinueOffline(order)
                    : await this.pos.retailLoyaltyCheckout(order, "begin");
                if (!result) {
                    return false;
                }
            }
        }
        return super.addNewPaymentLine(...arguments);
    },
});

patch(OrderPaymentValidation.prototype, {
    async validateOrder() {
        if (this.pos.retailLoyaltyHasReservation(this.order)) {
            if (this.order.payment_ids.some((payment) => payment.payment_method_id.type === "pay_later")) {
                this.pos.retailLoyaltyError(_t("Бонусная скидка доступна при полной оплате на кассе."));
                return;
            }
            if (this.order.uiState.retailLoyalty?.state !== "started") {
                const result = this.pos.data.network.offline
                    ? await this.pos.retailLoyaltyContinueOffline(this.order)
                    : await this.pos.retailLoyaltyCheckout(this.order, "begin");
                if (!result) {
                    return;
                }
            }
        }
        return super.validateOrder(...arguments);
    },
});
