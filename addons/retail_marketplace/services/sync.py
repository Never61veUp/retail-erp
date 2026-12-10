import logging
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError

from .adapter import get_adapter

_logger = logging.getLogger(__name__)

DIRECTIONS = {
    "orders": {"overlap": timedelta(minutes=10), "lookback": timedelta(days=7)},
    "catalog": {},
    "stocks": {},
    "prices": {},
}
DIRECTION_KEYS = ("orders", "catalog", "stocks", "prices")
BATCH_SIZE = 100


def _chunks(items, size):
    for index in range(0, len(items), size):
        yield items[index:index + size]


def run_sync(connection, directions=None):
    connection.ensure_one()
    if not connection._try_lock():
        raise UserError(
            connection.env._(
                "Синхронизация подключения '%s' уже выполняется.",
                connection.name,
            )
        )
    try:
        adapter = get_adapter(connection.env, connection)
        sync_run = connection.env["retail.marketplace.sync.run"]
        for direction in directions or DIRECTION_KEYS:
            run = sync_run.create(
                {
                    "connection_id": connection.id,
                    "direction": direction,
                    "state": "running",
                    "started_at": fields.Datetime.now(),
                }
            )
            try:
                if direction == "orders":
                    _import_orders(connection, adapter, run)
                elif direction == "catalog":
                    from .cards import sync_catalog

                    sync_catalog(connection, run)
                elif direction == "stocks":
                    _export_stocks(connection, adapter, run)
                else:
                    _export_prices(connection, adapter, run)
            except Exception as error:
                _logger.exception(
                    "Marketplace %s sync failed for connection %s",
                    direction,
                    connection.id,
                )
                run._fail(error)
            else:
                run._finish()
            connection._update_last_run(run)
    finally:
        connection._release_lock()


def _ensure_mapping(connection, offer_id, name=False, barcode=False):
    if not offer_id:
        return connection.env["retail.marketplace.mapping"]
    mapping = connection.mapping_ids.filtered(
        lambda item: item.external_offer_id == offer_id
    )[:1]
    if not mapping:
        mapping = connection.env["retail.marketplace.mapping"].create(
            {
                "connection_id": connection.id,
                "external_offer_id": offer_id,
                "external_name": name or False,
                "external_barcode": barcode or False,
            }
        )
    if not mapping.product_id and not mapping.conflict:
        mapping.apply_auto_match()
    return mapping


def _available_qty(connection, product):
    quants = connection.env["stock.quant"].search(
        [
            ("product_id", "=", product.id),
            ("location_id", "child_of", connection.warehouse_id.view_location_id.id),
        ]
    )
    return sum(quants.mapped("quantity")) - sum(quants.mapped("reserved_quantity"))


def _posting_currency(connection, posting):
    env = connection.env
    code = posting.get("currency_code")
    if not code:
        code = next(
            (
                product.get("currency_code")
                for product in posting.get("products") or []
                if product.get("currency_code")
            ),
            None,
        )
    if not code:
        return connection.currency_id
    currency = env["res.currency"].with_context(active_test=False).search(
        [("name", "=", code)], limit=1
    )
    if not currency:
        raise UserError(env._("Валюта маркетплейса %s не найдена в Odoo.", code))
    if currency != connection.company_id.currency_id:
        try:
            currency._get_conversion_rate(
                currency,
                connection.company_id.currency_id,
                connection.company_id,
                fields.Date.today(),
            )
        except Exception as error:
            raise UserError(
                env._("Не удалось определить курс валюты %(code)s: %(error)s", code=code, error=error)
            )
    return currency


def _import_orders(connection, adapter, run):
    since = connection._get_since()
    postings = adapter.fetch_orders(since)
    for posting in postings:
        try:
            _import_posting(connection, posting, run)
        except Exception as error:
            _logger.exception(
                "Marketplace order import failed for posting %s",
                posting.get("posting_number"),
            )
            run.failed += 1
            run._line(
                "error",
                str(error),
                reference=posting.get("posting_number"),
            )


def _import_posting(connection, posting, run):
    env = connection.env
    reference = posting.get("posting_number")
    if not reference:
        run._line("warning", "Заказ без номера пропущен.")
        return
    sale_order = env["sale.order"].search(
        [
            ("marketplace_connection_id", "=", connection.id),
            ("marketplace_order_ref", "=", reference),
        ],
        limit=1,
    )
    status = (posting.get("status") or "").lower()
    cancelled_statuses = (
        "cancelled",
        "canceled",
        "cancelled_from_split_pending",
    )
    if posting.get("cancelled") or status in cancelled_statuses:
        _cancel_order(connection, sale_order, run, reference)
        return
    products = posting.get("products") or []
    if not products:
        run._line("warning", "Заказ без позиций пропущен.", reference=reference)
        return
    mapped = []
    missing = []
    for product in products:
        mapping = _ensure_mapping(
            connection,
            product.get("offer_id"),
            product.get("name"),
        )
        if mapping and mapping.product_id:
            mapped.append((mapping, product))
        else:
            missing.append(product.get("offer_id") or "-")
    if missing:
        sale_order = _ensure_error_order(connection, sale_order, posting)
        run.failed += 1
        run._line(
            "error",
            env._("Нет сопоставления для карточек: %s.", ", ".join(missing)),
            reference=reference,
        )
        return
    currency = _posting_currency(connection, posting)
    if sale_order and sale_order.state not in ("draft", "sent"):
        changed = _reconcile_partial_cancellation(
            connection, sale_order, posting, run
        )
        if changed:
            run.processed += 1
            run._line(
                "info",
                env._("Обновлён состав отправления (частичная отмена)."),
                reference=reference,
            )
        else:
            run._line(
                "info",
                env._("Заказ уже обработан в Odoo."),
                reference=reference,
            )
        return
    order = _write_order(connection, sale_order, posting, mapped, currency)
    order.action_confirm()
    attention = any(
        move.product_uom_qty > move.quantity
        for picking in order.picking_ids
        for move in picking.move_ids
        if move.state != "cancel"
    )
    order.marketplace_import_state = "attention" if attention else "done"
    run.processed += 1
    if attention:
        run._line(
            "warning",
            env._("Заказ создан, но остатка недостаточно для полного резерва."),
            reference=reference,
        )


def _ensure_error_order(connection, sale_order, posting):
    reference = posting.get("posting_number")
    currency = _posting_currency(connection, posting)
    values = {
        "partner_id": connection.partner_id.id,
        "pricelist_id": connection.pricelist_id.id,
        "company_id": connection.company_id.id,
        "currency_id": currency.id,
        "client_order_ref": reference,
        "marketplace_connection_id": connection.id,
        "marketplace_order_ref": reference,
        "marketplace_order_number": posting.get("order_number") or False,
        "marketplace_currency_id": currency.id,
        "marketplace_vat_rate": connection.default_vat_rate,
        "marketplace_import_state": "error",
        "warehouse_id": connection.warehouse_id.id,
    }
    if sale_order:
        sale_order.write(values)
        return sale_order
    return connection.env["sale.order"].create(values)


def _order_line_values(product, quantity, price, name):
    values = {
        "product_id": product.id,
        "product_uom_qty": quantity,
        "price_unit": price,
        "name": name or product.display_name,
        "marketplace_offer_id": product.default_code or False,
    }
    return values


def _clear_line_taxes(env, values):
    if "tax_id" in env["sale.order.line"]._fields:
        values["tax_id"] = [(5, 0, 0)]
    elif "tax_ids" in env["sale.order.line"]._fields:
        values["tax_ids"] = [(5, 0, 0)]
    return values


def _write_order(connection, sale_order, posting, mapped, currency):
    env = connection.env
    reference = posting.get("posting_number")
    lines = []
    for mapping, product in mapped:
        line = {
            "product_id": mapping.product_id.id,
            "product_uom_qty": product.get("quantity") or 0,
            "price_unit": product.get("price") or 0.0,
            "name": product.get("name") or mapping.product_id.display_name,
            "marketplace_offer_id": product.get("offer_id") or False,
        }
        lines.append((0, 0, _clear_line_taxes(env, line)))
    values = {
        "partner_id": connection.partner_id.id,
        "pricelist_id": connection.pricelist_id.id,
        "company_id": connection.company_id.id,
        "currency_id": currency.id,
        "client_order_ref": reference,
        "marketplace_connection_id": connection.id,
        "marketplace_order_ref": reference,
        "marketplace_order_number": posting.get("order_number") or False,
        "marketplace_currency_id": currency.id,
        "marketplace_vat_rate": connection.default_vat_rate,
        "marketplace_import_state": "draft",
        "warehouse_id": connection.warehouse_id.id,
        "order_line": lines,
    }
    if sale_order:
        sale_order.order_line.unlink()
        sale_order.write(values)
        return sale_order
    return env["sale.order"].create(values)


def _cancel_order(connection, sale_order, run, reference):
    if not sale_order:
        run._line("info", "Отменённый заказ отсутствует в Odoo.", reference=reference)
        return
    if sale_order.state == "cancel":
        return
    done_pickings = sale_order.picking_ids.filtered(lambda picking: picking.state == "done")
    if done_pickings:
        run._line(
            "warning",
            "Заказ уже отгружен, отмена в Odoo не выполнена.",
            reference=reference,
        )
        return
    sale_order.action_cancel()
    sale_order.marketplace_import_state = "cancelled"
    run.processed += 1


def _reconcile_partial_cancellation(connection, sale_order, posting, run):
    env = connection.env
    reference = posting.get("posting_number")
    done_pickings = sale_order.picking_ids.filtered(lambda picking: picking.state == "done")
    if sale_order.state == "cancel" or done_pickings:
        run._line(
            "warning",
            "Заказ уже отгружен или отменён; частичная отмена требует ручного разбора.",
            reference=reference,
        )
        return False
    expected = {}
    for product in posting.get("products") or []:
        offer = product.get("offer_id")
        if not offer:
            continue
        expected[offer] = expected.get(offer, 0) + int(product.get("quantity") or 0)
    changed = False
    ambiguous = False
    for line in sale_order.order_line.filtered(lambda item: not item.display_type):
        offer = line.marketplace_offer_id
        if not offer and line.product_id:
            mapping = connection.mapping_ids.filtered(
                lambda item: item.product_id == line.product_id
            )[:1]
            offer = mapping.external_offer_id if mapping else None
        if not offer:
            ambiguous = True
            continue
        new_qty = expected.get(offer)
        if new_qty is None or new_qty <= 0:
            _cancel_order_line(sale_order, line)
            changed = True
        elif new_qty < line.product_uom_qty:
            _set_order_line_qty(sale_order, line, new_qty)
            changed = True
    if ambiguous and not changed:
        run._line(
            "warning",
            "Изменение состава отправления не удалось однозначно сопоставить со строками.",
            reference=reference,
        )
        return False
    return changed


def _line_moves(sale_order, line):
    if not line.product_id:
        return sale_order.env["stock.move"]
    return sale_order.picking_ids.move_ids.filtered(
        lambda move: move.state != "cancel" and move.product_id == line.product_id
    )


def _set_order_line_qty(sale_order, line, qty):
    moves = _line_moves(sale_order, line)
    if moves:
        moves._do_unreserve()
        moves.write({"product_uom_qty": qty})
    line.write({"product_uom_qty": qty})
    if moves:
        sale_order.picking_ids.action_assign()


def _cancel_order_line(sale_order, line):
    moves = _line_moves(sale_order, line)
    if moves:
        moves._do_unreserve()
        moves._action_cancel()
    line.unlink()


def _export_stocks(connection, adapter, run):
    env = connection.env
    warehouse_id = (connection.remote_warehouse_id or "").strip()
    if not warehouse_id.isdigit():
        raise UserError(env._("Не задан числовой ID склада Ozon для выгрузки остатков."))
    mappings = connection.mapping_ids.filtered(
        lambda item: item.product_id
        and item.external_product_id
        and item.external_product_id.isdigit()
        and not item.archived
    )
    for mapping in connection.mapping_ids - mappings:
        reason = env._("нет сопоставления товара")
        if mapping.archived:
            reason = env._("карточка в архиве")
        elif not mapping.external_product_id:
            reason = env._("нет product_id Ozon")
        elif not mapping.external_product_id.isdigit():
            reason = env._("некорректный product_id Ozon")
        run._line("warning", env._("Пропущено: %s.", reason), reference=mapping.external_offer_id)
    items = [
        {
            "offer_id": mapping.external_offer_id,
            "product_id": int(mapping.external_product_id),
            "quant_size": 1,
            "stock": max(0, int(_available_qty(connection, mapping.product_id))),
            "warehouse_id": int(warehouse_id),
        }
        for mapping in mappings
    ]
    _push_items(run, adapter.push_stocks, items)


def _convert_price(connection, price):
    pricelist = connection.pricelist_id
    if pricelist.currency_id == connection.currency_id:
        return price
    try:
        return pricelist.currency_id._convert(
            price,
            connection.currency_id,
            connection.company_id,
            fields.Date.today(),
        )
    except Exception:
        return None


def _export_prices(connection, adapter, run):
    env = connection.env
    mappings = connection.mapping_ids.filtered(
        lambda item: item.product_id and not item.archived
    )
    for mapping in connection.mapping_ids - mappings:
        reason = env._("нет сопоставления товара")
        if mapping.archived:
            reason = env._("карточка в архиве")
        run._line("warning", env._("Пропущено: %s.", reason), reference=mapping.external_offer_id)
    items = []
    for mapping in mappings:
        price = connection.pricelist_id._get_product_price(
            mapping.product_id, 1.0
        )
        if not price or price <= 0:
            run._line(
                "warning",
                env._("Пропущено: цена не определена или равна нулю."),
                reference=mapping.external_offer_id,
            )
            continue
        converted = _convert_price(connection, price)
        if converted is None:
            run._line(
                "warning",
                env._("Пропущено: нет курса валюты прайс-листа."),
                reference=mapping.external_offer_id,
            )
            continue
        vat = mapping.vat_rate or connection.default_vat_rate
        if not vat:
            run._line(
                "warning",
                env._("Пропущено: не задана ставка НДС."),
                reference=mapping.external_offer_id,
            )
            continue
        items.append(
            {
                "offer_id": mapping.external_offer_id,
                "price": converted,
                "currency_code": connection.currency_id.name,
                "vat": vat,
            }
        )
    _push_items(run, adapter.push_prices, items)


def _push_items(run, push_method, items):
    for batch in _chunks(items, BATCH_SIZE):
        try:
            results = push_method(batch) or {}
        except Exception as error:
            run.failed += len(batch)
            run._line("error", str(error))
            continue
        for item in batch:
            run.processed += 1
            message = results.get(item["offer_id"])
            if message:
                run.failed += 1
                run._line("error", message, reference=item["offer_id"])
