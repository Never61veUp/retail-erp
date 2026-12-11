import re
from urllib.parse import urlparse

from odoo import _, fields
from odoo.exceptions import UserError

from .adapter import get_adapter

STATUS_SUCCESS = {"imported", "success", "completed", "processed", "done", "skipped"}
STATUS_FAILURE = {"failed", "error", "declined", "rejected"}
URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def _adapter(connection):
    return get_adapter(connection.env, connection)


def _get_or_create_category(
    connection, description_category_id, type_id, name=None, type_name=None
):
    if not description_category_id or not type_id:
        return connection.env["retail.marketplace.category"]
    category = connection.env["retail.marketplace.category"].search(
        [
            ("connection_id", "=", connection.id),
            ("description_category_id", "=", description_category_id),
            ("type_id", "=", type_id),
        ],
        limit=1,
    )
    values = {
        "connection_id": connection.id,
        "description_category_id": description_category_id,
        "type_id": type_id,
        "name": name or (category.name if category else False),
        "type_name": type_name or (category.type_name if category else False),
        "last_synced_at": fields.Datetime.now(),
    }
    if category:
        category.write(values)
        return category
    return connection.env["retail.marketplace.category"].create(values)


def _walk_categories(connection, nodes, parent=None):
    count = 0
    for node in nodes or []:
        category = _get_or_create_category(
            connection,
            node.get("description_category_id"),
            node.get("type_id"),
            name=node.get("category_name"),
            type_name=node.get("type_name"),
        )
        child_parent = parent
        if category:
            if parent and category.parent_id != parent:
                category.parent_id = parent.id
            category.write(
                {
                    "disabled": bool(node.get("disabled")),
                    "last_synced_at": fields.Datetime.now(),
                }
            )
            count += 1
            child_parent = category
        count += _walk_categories(connection, node.get("children"), child_parent)
    return count


def sync_categories(connection):
    connection.ensure_one()
    nodes = _adapter(connection).pull_categories()
    return _walk_categories(connection, nodes)


def sync_attributes(category):
    category.ensure_one()
    connection = category.connection_id
    rows = _adapter(connection).pull_category_attributes(category)
    for row in rows or []:
        values = {
            "connection_id": connection.id,
            "category_id": category.id,
            "attribute_id": row.get("id"),
            "name": row.get("name"),
            "description": row.get("description"),
            "type": row.get("type"),
            "dictionary_id": row.get("dictionary_id") or 0,
            "is_required": bool(row.get("is_required")),
            "max_value_count": row.get("max_value_count") or 1,
            "complex_id": row.get("attribute_complex_id") or 0,
            "group_name": row.get("group_name"),
            "last_synced_at": fields.Datetime.now(),
        }
        attribute = connection.env["retail.marketplace.attribute"].search(
            [
                ("connection_id", "=", connection.id),
                ("category_id", "=", category.id),
                ("attribute_id", "=", row.get("id")),
            ],
            limit=1,
        )
        if attribute:
            attribute.write(values)
        else:
            connection.env["retail.marketplace.attribute"].create(values)
    return len(rows or [])


def cache_attribute_values(attribute, values):
    attribute.ensure_one()
    model = attribute.env["retail.marketplace.attribute.value"]
    count = 0
    for row in values or []:
        dictionary_value_id = row.get("id")
        if not dictionary_value_id:
            continue
        value = model.search(
            [
                ("attribute_id", "=", attribute.id),
                ("dictionary_value_id", "=", dictionary_value_id),
            ],
            limit=1,
        )
        vals = {
            "attribute_id": attribute.id,
            "dictionary_value_id": dictionary_value_id,
            "value": row.get("value"),
        }
        if value:
            value.write(vals)
        else:
            model.create(vals)
        count += 1
    return count


def sync_attribute_values(attribute):
    attribute.ensure_one()
    next_id = None
    count = 0
    while True:
        values, next_id, has_next = _adapter(attribute.connection_id).pull_attribute_values(
            attribute, last_id=next_id
        )
        count += cache_attribute_values(attribute, values)
        if not has_next or not next_id:
            break
    return count


def sync_card_attributes(mapping):
    mapping.ensure_one()
    connection = mapping.connection_id
    category = mapping.category_id
    if not category and mapping.description_category_id and mapping.type_id:
        category = _get_or_create_category(
            connection,
            mapping.description_category_id,
            mapping.type_id,
        )
        mapping.category_id = category.id
    if not category:
        raise UserError(_("Сначала загрузите категорию и тип карточки."))
    if not category.attribute_ids:
        sync_attributes(category)
    for attribute in category.attribute_ids.filtered("is_required"):
        exists = mapping.attribute_ids.filtered(
            lambda line: line.attribute_id == attribute
        )
        if not exists:
            mapping.env["retail.marketplace.card.attribute"].create(
                {
                    "mapping_id": mapping.id,
                    "attribute_id": attribute.id,
                }
            )
    return category.attribute_ids


def _image_urls(mapping):
    raw = (mapping.image_urls or "").replace(",", "\n")
    return [line.strip() for line in raw.splitlines() if line.strip()]


def validate_images(mapping):
    urls = _image_urls(mapping)
    errors = []
    if len(urls) > 50:
        errors.append(_("Слишком много изображений: %s (максимум 50).", len(urls)))
    for url in urls:
        parsed = urlparse(url)
        if not URL_RE.match(url) or not parsed.netloc:
            errors.append(_("Некорректный URL изображения: %s", url))
    if mapping.primary_image_url:
        parsed = urlparse(mapping.primary_image_url)
        if not URL_RE.match(mapping.primary_image_url) or not parsed.netloc:
            errors.append(_("Некорректный URL главного изображения."))
    return errors


def validate_card(mapping):
    mapping.ensure_one()
    errors = []
    if not mapping.product_id:
        errors.append(_("Карточка не сопоставлена с товаром."))
    if not mapping.external_offer_id:
        errors.append(_("Не задан артикул карточки."))
    if not mapping.description_category_id or not mapping.type_id:
        errors.append(_("Не заданы категория и тип Ozon."))
    price = _card_price(mapping, raise_on_missing=False)
    if not price or price <= 0:
        errors.append(_("Не определена положительная цена карточки."))
    if not (mapping.vat_rate or mapping.connection_id.default_vat_rate):
        errors.append(_("Не задана ставка НДС."))
    errors.extend(validate_images(mapping))
    if not errors:
        try:
            attributes = sync_card_attributes(mapping)
        except Exception as error:
            errors.append(str(error))
        else:
            errors.extend(_validate_attributes(mapping, attributes))
    return errors


def _validate_attributes(mapping, attributes):
    env = mapping.env
    errors = []
    for attribute in attributes.filtered("is_required"):
        lines = mapping.attribute_ids.filtered(
            lambda line: line.attribute_id == attribute
        )
        if not lines:
            errors.append(_("Не заполнен обязательный атрибут: %s", attribute.name))
            continue
        if len(lines) > attribute.max_value_count:
            errors.append(
                _(
                    "Атрибут '%(name)s' допускает не более %(max)s значений.",
                    name=attribute.name,
                    max=attribute.max_value_count,
                )
            )
        for line in lines:
            if attribute.dictionary_id:
                if not line.dictionary_value_id:
                    errors.append(
                        _("Атрибут '%s' требует значение из словаря.", attribute.name)
                    )
                    continue
                value_model = env["retail.marketplace.attribute.value"]
                has_values = value_model.search_count(
                    [("attribute_id", "=", attribute.id)]
                )
                if has_values and not value_model.search(
                    [
                        ("attribute_id", "=", attribute.id),
                        ("dictionary_value_id", "=", line.dictionary_value_id),
                    ],
                    limit=1,
                ):
                    errors.append(
                        _(
                            "Недопустимое значение атрибута '%(name)s': %(value)s.",
                            name=attribute.name,
                            value=line.value or line.dictionary_value_id,
                        )
                    )
            elif not line.value:
                errors.append(_("Не заполнено значение атрибута: %s", attribute.name))
    return errors


def _card_price(mapping, raise_on_missing=True):
    connection = mapping.connection_id
    if not mapping.product_id or not connection.pricelist_id:
        if raise_on_missing:
            raise UserError(_("Не задан товар или прайс-лист карточки."))
        return 0.0
    price = connection.pricelist_id._get_product_price(mapping.product_id, 1.0)
    if connection.pricelist_id.currency_id != connection.currency_id:
        try:
            price = connection.pricelist_id.currency_id._convert(
                price,
                connection.currency_id,
                connection.company_id,
                fields.Date.today(),
            )
        except Exception as error:
            if raise_on_missing:
                raise UserError(
                    _("Не удалось пересчитать цену в валюту подключения: %s", error)
                )
            return 0.0
    return price


def _attribute_payload(mapping):
    grouped = {}
    for line in mapping.attribute_ids:
        attribute = line.attribute_id
        if not attribute:
            continue
        entry = grouped.setdefault(
            attribute.attribute_id,
            {
                "id": attribute.attribute_id,
                "complex_id": attribute.complex_id or 0,
                "values": [],
            },
        )
        value = {"value": line.value or ""}
        if line.dictionary_value_id:
            value["dictionary_value_id"] = line.dictionary_value_id
        entry["values"].append(value)
    return list(grouped.values())


def build_product_payload(mapping):
    mapping.ensure_one()
    connection = mapping.connection_id
    product = mapping.product_id
    if not product:
        raise UserError(_("Карточка не сопоставлена с товаром."))
    if not mapping.description_category_id or not mapping.type_id:
        raise UserError(_("Не заданы категория и тип Ozon."))
    price = _card_price(mapping)
    payload = {
        "offer_id": mapping.external_offer_id,
        "name": mapping.marketplace_name or product.name,
        "price": f"{price:.2f}",
        "currency_code": connection.currency_id.name,
        "vat": str(mapping.vat_rate or connection.default_vat_rate or "0.2"),
        "description_category_id": mapping.description_category_id,
        "type_id": mapping.type_id,
        "attributes": _attribute_payload(mapping),
    }
    if product.barcode:
        payload["barcode"] = product.barcode
    template = product.product_tmpl_id
    weight = template.weight or product.weight
    if weight:
        payload["weight"] = int(weight * 1000)
        payload["weight_unit"] = "g"
    depth = template.marketplace_depth_mm or 0
    width = template.marketplace_width_mm or 0
    height = template.marketplace_height_mm or 0
    if not (depth and width and height) and template.volume:
        side = max(1, int(round(template.volume ** (1 / 3) * 1000)))
        depth = width = height = side
    if depth and width and height:
        payload["depth"] = depth
        payload["width"] = width
        payload["height"] = height
        payload["dimension_unit"] = "mm"
    urls = _image_urls(mapping)
    if urls:
        payload["images"] = urls
        payload["primary_image"] = mapping.primary_image_url or urls[0]
    return payload


def _pending_import_task(mapping):
    return mapping.task_ids.filtered(
        lambda task: task.operation == "import"
        and task.state in ("pending", "processing")
    )[:1]


def publish_card(mapping):
    mapping.ensure_one()
    pending = _pending_import_task(mapping)
    if pending:
        mapping.queued_update = True
        return pending
    errors = validate_card(mapping)
    if errors:
        raise UserError("\n".join(errors))
    payload = build_product_payload(mapping)
    task_id = _adapter(mapping.connection_id).push_product(payload)
    task = mapping.env["retail.marketplace.card.task"].create(
        {
            "connection_id": mapping.connection_id.id,
            "mapping_id": mapping.id,
            "external_task_id": str(task_id) if task_id else False,
            "operation": "import",
            "state": "pending" if task_id else "processing",
        }
    )
    mapping.write(
        {
            "sync_error": False,
            "moderation_state": "pending",
            "last_synced_at": fields.Datetime.now(),
        }
    )
    return task


def update_pictures(mapping):
    mapping.ensure_one()
    errors = validate_images(mapping)
    if errors:
        raise UserError("\n".join(errors))
    urls = _image_urls(mapping)
    primary = mapping.primary_image_url or (urls[0] if urls else None)
    task_id = _adapter(mapping.connection_id).import_pictures(
        mapping.external_offer_id,
        urls,
        primary,
    )
    if not task_id:
        raise UserError(_("Маркетплейс не вернул идентификатор задачи изображений."))
    mapping.env["retail.marketplace.card.task"].create(
        {
            "connection_id": mapping.connection_id.id,
            "mapping_id": mapping.id,
            "external_task_id": str(task_id),
            "operation": "pictures",
            "state": "done",
            "result_payload": str(task_id),
            "polled_at": fields.Datetime.now(),
        }
    )
    return task_id


def set_visibility(mapping, placement):
    mapping.ensure_one()
    if not mapping.external_sku:
        raise UserError(_("Сначала импортируйте карточку, чтобы получить SKU."))
    _adapter(mapping.connection_id).set_visibility(int(mapping.external_sku), placement)
    mapping.write(
        {
            "visibility": placement,
            "last_synced_at": fields.Datetime.now(),
        }
    )
    mapping.env["retail.marketplace.card.task"].create(
        {
            "connection_id": mapping.connection_id.id,
            "mapping_id": mapping.id,
            "operation": "visibility",
            "state": "done",
            "result_payload": placement,
            "polled_at": fields.Datetime.now(),
        }
    )
    return True


def archive_card(mapping, archive=True):
    mapping.ensure_one()
    if not mapping.external_product_id:
        raise UserError(_("Сначала импортируйте карточку, чтобы получить product_id."))
    _adapter(mapping.connection_id).set_archive(
        [int(mapping.external_product_id)], archive=archive
    )
    mapping.write(
        {
            "archived": archive,
            "last_synced_at": fields.Datetime.now(),
        }
    )
    mapping.env["retail.marketplace.card.task"].create(
        {
            "connection_id": mapping.connection_id.id,
            "mapping_id": mapping.id,
            "operation": "archive",
            "state": "done",
            "result_payload": "archive" if archive else "unarchive",
            "polled_at": fields.Datetime.now(),
        }
    )
    return True


def change_offer_id(mapping, new_offer_id):
    mapping.ensure_one()
    new_offer_id = (new_offer_id or "").strip()
    if not new_offer_id:
        raise UserError(_("Укажите новый артикул."))
    duplicate = mapping.connection_id.mapping_ids.filtered(
        lambda card: card.id != mapping.id and card.external_offer_id == new_offer_id
    )
    if duplicate:
        raise UserError(_("Артикул '%s' уже используется другой карточкой.", new_offer_id))
    if not mapping.external_product_id:
        raise UserError(_("Сначала импортируйте карточку, чтобы получить product_id."))
    _adapter(mapping.connection_id).change_offer_id(
        mapping.external_product_id,
        mapping.external_offer_id,
        new_offer_id,
    )
    mapping.write(
        {
            "external_offer_id": new_offer_id,
            "new_offer_id": False,
            "last_synced_at": fields.Datetime.now(),
        }
    )
    mapping.env["retail.marketplace.card.task"].create(
        {
            "connection_id": mapping.connection_id.id,
            "mapping_id": mapping.id,
            "operation": "offer_id",
            "state": "done",
            "result_payload": new_offer_id,
            "polled_at": fields.Datetime.now(),
        }
    )
    return True


def _task_error_message(item):
    messages = []
    for error in item.get("errors") or []:
        message = error.get("message") or error.get("description") or str(error)
        messages.append(message)
    return "; ".join(messages)


def _apply_task_result(task, item):
    mapping = task.mapping_id
    if item.get("product_id"):
        mapping.external_product_id = str(item["product_id"])
    if item.get("status") in STATUS_FAILURE or _task_error_message(item):
        message = _task_error_message(item) or _("Маркетплейс отклонил карточку.")
        task._mark_error(message)
        mapping.write(
            {
                "sync_error": message,
                "moderation_state": item.get("status") or "error",
                "last_synced_at": fields.Datetime.now(),
            }
        )
        return False
    status = item.get("status")
    if status in STATUS_SUCCESS or not status:
        task._mark_done(str(item))
        mapping.write(
            {
                "sync_error": False,
                "moderation_state": status or "imported",
                "last_synced_at": fields.Datetime.now(),
            }
        )
        if mapping.external_offer_id:
            try:
                info = _adapter(mapping.connection_id).fetch_products_info(
                    [mapping.external_offer_id]
                )
            except Exception:
                info = []
            if info:
                _apply_catalog_item(mapping, info[0])
        if mapping.queued_update:
            mapping.queued_update = False
            try:
                publish_card(mapping)
            except Exception as error:
                mapping.sync_error = str(error)
        return True
    task._mark_processing(str(item))
    return False


def poll_card_tasks(mappings):
    tasks = mappings.env["retail.marketplace.card.task"].search(
        [
            ("mapping_id", "in", mappings.ids),
            ("operation", "=", "import"),
            ("state", "in", ("pending", "processing")),
        ]
    )
    return _poll_tasks(tasks)


def poll_pending_tasks(env):
    tasks = env["retail.marketplace.card.task"].search(
        [
            ("operation", "=", "import"),
            ("state", "in", ("pending", "processing")),
        ]
    )
    return _poll_tasks(tasks)


def _poll_tasks(tasks):
    count = 0
    for task in tasks:
        if not task.external_task_id:
            task._mark_error(_("Не задан идентификатор задачи импорта."))
            count += 1
            continue
        try:
            items = _adapter(task.connection_id).poll_import_task(
                task.external_task_id
            )
        except Exception as error:
            task._mark_error(str(error))
            count += 1
            continue
        item = next(
            (
                row
                for row in items or []
                if row.get("offer_id") == task.mapping_id.external_offer_id
            ),
            items[0] if items else {},
        )
        if _apply_task_result(task, item or {}):
            count += 1
        else:
            count += 1
    return count


def _apply_catalog_item(mapping, item):
    barcodes = item.get("barcodes") or []
    statuses = item.get("statuses") or {}
    values = {
        "external_product_id": str(item["id"]) if item.get("id") else mapping.external_product_id,
        "external_sku": str(item["sku"]) if item.get("sku") else mapping.external_sku,
        "external_name": item.get("name") or mapping.external_name,
        "external_barcode": barcodes[0] if barcodes else mapping.external_barcode,
        "description_category_id": item.get("description_category_id")
        or mapping.description_category_id,
        "type_id": item.get("type_id") or mapping.type_id,
        "archived": bool(item.get("is_archived")),
        "moderation_state": statuses.get("moderate_status")
        or statuses.get("status")
        or mapping.moderation_state,
        "last_synced_at": fields.Datetime.now(),
    }
    mapping.write(values)
    if mapping.description_category_id and mapping.type_id and not mapping.category_id:
        mapping.category_id = _get_or_create_category(
            mapping.connection_id,
            mapping.description_category_id,
            mapping.type_id,
        )
    mapping.apply_auto_match()


def sync_catalog(connection, run=None):
    connection.ensure_one()
    adapter = _adapter(connection)
    last_id = None
    processed = 0
    while True:
        items, last_id = adapter.pull_catalog(last_id=last_id)
        offers = [item.get("offer_id") for item in items if item.get("offer_id")]
        if not offers:
            break
        infos = adapter.fetch_products_info(offers)
        for info in infos:
            offer_id = info.get("offer_id")
            if not offer_id:
                continue
            mapping = connection.mapping_ids.filtered(
                lambda card: card.external_offer_id == offer_id
            )[:1]
            if not mapping:
                mapping = connection.env["retail.marketplace.mapping"].create(
                    {
                        "connection_id": connection.id,
                        "external_offer_id": offer_id,
                        "external_name": info.get("name"),
                    }
                )
            _apply_catalog_item(mapping, info)
            processed += 1
        if not last_id:
            break
    if run:
        run.processed += processed
    return processed
