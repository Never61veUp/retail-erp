import logging
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError

from .adapter import get_adapter

_logger = logging.getLogger(__name__)

DIRECTIONS = {
    "orders": {"overlap": timedelta(minutes=10), "lookback": timedelta(days=7)},
    "stocks": {},
    "prices": {},
}
DIRECTION_KEYS = ("orders", "stocks", "prices")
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


def _ensure_mapping(connection, offer_id, name=False):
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
                "name": name or False,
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
    if status in ("cancelled", "canceled"):
        _cancel_order(connection, sale_order, run, reference)
        return
    products = posting.get("products") or []
    if not products:
        run._line("warning", "Заказ без позиций пропущен.", reference=reference)
        return
    mapped = []
    missing = []
    for product in products:
        mapping = _ensure_mapping(connection, product.get("offer_id"), product.get("name"))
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
    if sale_order and sale_order.state not in ("draft", "sent"):
        run._line(
            "info",
            env._("Заказ уже обработан в Odoo."),
            reference=reference,
        )
        return
    order = _write_order(connection, sale_order, posting, mapped)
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
    values = {
        "partner_id": connection.partner_id.id,
        "pricelist_id": connection.pricelist_id.id,
        "company_id": connection.company_id.id,
        "client_order_ref": reference,
        "marketplace_connection_id": connection.id,
        "marketplace_order_ref": reference,
        "marketplace_import_state": "error",
        "warehouse_id": connection.warehouse_id.id,
    }
    if sale_order:
        sale_order.write(values)
        return sale_order
    return connection.env["sale.order"].create(values)


def _write_order(connection, sale_order, posting, mapped):
    reference = posting.get("posting_number")
    values = {
        "partner_id": connection.partner_id.id,
        "pricelist_id": connection.pricelist_id.id,
        "company_id": connection.company_id.id,
        "client_order_ref": reference,
        "marketplace_connection_id": connection.id,
        "marketplace_order_ref": reference,
        "marketplace_import_state": "draft",
        "warehouse_id": connection.warehouse_id.id,
        "order_line": [
            (
                0,
                0,
                {
                    "product_id": mapping.product_id.id,
                    "product_uom_qty": product.get("quantity") or 0,
                    "price_unit": product.get("price") or 0.0,
                    "name": product.get("name")
                    or mapping.product_id.display_name,
                },
            )
            for mapping, product in mapped
        ],
    }
    if sale_order:
        sale_order.order_line.unlink()
        sale_order.write(values)
        return sale_order
    return connection.env["sale.order"].create(values)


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


def _export_stocks(connection, adapter, run):
    env = connection.env
    mappings = connection.mapping_ids.filtered(lambda item: item.product_id)
    for mapping in connection.mapping_ids - mappings:
        run._line(
            "warning",
            env._("Пропущено: нет сопоставления товара."),
            reference=mapping.external_offer_id,
        )
    items = [
        {
            "offer_id": mapping.external_offer_id,
            "stock": max(0, int(_available_qty(connection, mapping.product_id))),
        }
        for mapping in mappings
    ]
    _push_items(run, adapter.push_stocks, items)


def _export_prices(connection, adapter, run):
    env = connection.env
    mappings = connection.mapping_ids.filtered(lambda item: item.product_id)
    for mapping in connection.mapping_ids - mappings:
        run._line(
            "warning",
            env._("Пропущено: нет сопоставления товара."),
            reference=mapping.external_offer_id,
        )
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
        items.append({"offer_id": mapping.external_offer_id, "price": price})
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

