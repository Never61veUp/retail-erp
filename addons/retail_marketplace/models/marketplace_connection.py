import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..services.adapter import (
    get_adapter,
    get_adapter_class,
    supported_marketplace_types,
)
from ..services.sync import DIRECTIONS, run_sync

_logger = logging.getLogger(__name__)

LOCK_KEY_BASE = 0x4D4B00000000

VAT_RATES = [
    ("0", "0%"),
    ("0.05", "5%"),
    ("0.07", "7%"),
    ("0.1", "10%"),
    ("0.2", "20%"),
    ("0.22", "22%"),
]


class RetailMarketplaceConnection(models.Model):
    _name = "retail.marketplace.connection"
    _description = "Marketplace connection"
    _order = "name, id"

    name = fields.Char(required=True)
    marketplace_type = fields.Char(
        required=True,
        default="ozon",
        help="Технический код маркетплейса, например ozon.",
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Склад-источник",
        domain="[('company_id', '=', company_id)]",
    )
    pricelist_id = fields.Many2one(
        "product.pricelist",
        string="Прайс-лист",
        domain="[('company_id', '=', company_id)]",
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Партнёр заказов",
        help="Партнёр, на которого создаются заказы маркетплейса.",
    )
    currency_id = fields.Many2one(
        "res.currency",
        string="Валюта подключения",
        required=True,
        default=lambda self: self.env.company.currency_id,
        domain="[('active', '=', True)]",
    )
    default_vat_rate = fields.Selection(
        VAT_RATES,
        string="НДС по умолчанию",
        default="0.2",
        required=True,
    )
    remote_warehouse_id = fields.Char(
        string="ID склада Ozon",
        help="Числовой идентификатор склада Ozon для выгрузки остатков.",
    )
    demo_scenario = fields.Selection(
        [
            ("normal", "Успешный заказ"),
            ("unmapped", "Несопоставленная карточка"),
            ("shortage", "Нехватка остатка"),
            ("cancelled", "Отмена заказа"),
            ("partial", "Частичная отмена"),
            ("item_error", "Ошибка по карточке"),
        ],
        string="Демо-сценарий",
        default="normal",
        help="Используется только демо-адаптером для проверки без реального API.",
    )
    demo_last_result = fields.Text(
        string="Последние данные демо-выгрузки",
        readonly=True,
        copy=False,
    )
    connection_test_result = fields.Text(
        string="Результат проверки подключения",
        readonly=True,
        copy=False,
    )
    client_id = fields.Char(
        string="Client-Id",
        groups="base.group_system",
        copy=False,
    )
    api_key = fields.Char(
        string="Api-Key",
        groups="base.group_system",
        copy=False,
    )
    last_sync_at = fields.Datetime(readonly=True, copy=False)
    last_sync_state = fields.Selection(
        [
            ("done", "Успешно"),
            ("error", "С ошибками"),
        ],
        readonly=True,
        copy=False,
    )
    mapping_ids = fields.One2many(
        "retail.marketplace.mapping",
        "connection_id",
        string="Карточки",
    )
    run_ids = fields.One2many(
        "retail.marketplace.sync.run",
        "connection_id",
        string="Запуски синхронизации",
    )
    category_ids = fields.One2many(
        "retail.marketplace.category",
        "connection_id",
        string="Категории",
    )
    card_task_ids = fields.One2many(
        "retail.marketplace.card.task",
        "connection_id",
        string="Задачи карточек",
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._check_marketplace_type()
        records._check_required_settings()
        return records

    def write(self, vals):
        result = super().write(vals)
        self._check_marketplace_type()
        self._check_required_settings()
        return result

    def _check_marketplace_type(self):
        supported = supported_marketplace_types()
        for connection in self:
            if connection.marketplace_type and connection.marketplace_type not in supported:
                raise ValidationError(
                    _(
                        "Маркетплейс '%(code)s' не поддерживается. Доступные типы: %(types)s.",
                        code=connection.marketplace_type,
                        types=", ".join(supported) or "-",
                    )
                )

    def _check_required_settings(self):
        for connection in self:
            missing = []
            if not connection.warehouse_id:
                missing.append(_("склад-источник"))
            if not connection.pricelist_id:
                missing.append(_("прайс-лист"))
            if not connection.partner_id:
                missing.append(_("партнёр заказов"))
            if not connection.currency_id:
                missing.append(_("валюта подключения"))
            if (
                connection.marketplace_type == "ozon"
                and not (connection.remote_warehouse_id or "").strip()
            ):
                missing.append(_("ID склада Ozon"))
            if missing:
                raise ValidationError(
                    _(
                        "Заполните обязательные настройки подключения: %s.",
                        ", ".join(missing),
                    )
                )

    def _lock_key(self):
        self.ensure_one()
        return LOCK_KEY_BASE + self.id

    def _try_lock(self):
        self.ensure_one()
        self.env.cr.execute("SELECT pg_try_advisory_lock(%s)", (self._lock_key(),))
        return bool(self.env.cr.fetchone()[0])

    def _release_lock(self):
        self.ensure_one()
        self.env.cr.execute("SELECT pg_advisory_unlock(%s)", (self._lock_key(),))

    def _get_since(self):
        self.ensure_one()
        last_run = self.env["retail.marketplace.sync.run"].search(
            [
                ("connection_id", "=", self.id),
                ("direction", "=", "orders"),
                ("state", "=", "done"),
            ],
            order="finished_at desc, id desc",
            limit=1,
        )
        if last_run and last_run.finished_at:
            return last_run.finished_at - DIRECTIONS["orders"]["overlap"]
        return fields.Datetime.now() - DIRECTIONS["orders"]["lookback"]

    def _update_last_run(self, run):
        self.ensure_one()
        self.write(
            {
                "last_sync_at": run.finished_at or fields.Datetime.now(),
                "last_sync_state": "error" if run.state == "error" else "done",
            }
        )

    def action_check_connection(self):
        for connection in self:
            try:
                adapter = get_adapter(self.env, connection)
                warehouses = adapter.check_connection() or []
            except Exception as error:
                connection.write({"connection_test_result": str(error)})
                raise UserError(_("Не удалось подключиться: %s", error))
            if connection.marketplace_type == "ozon":
                if warehouses:
                    lines = [
                        "%s (warehouse_id=%s)"
                        % (item.get("name") or "-", item.get("warehouse_id"))
                        for item in warehouses
                    ]
                    result = _("Доступ разрешён. Склады Ozon:\n%s", "\n".join(lines))
                else:
                    result = _("Доступ разрешён, склады Ozon не найдены.")
            else:
                result = _("Подключение доступно.")
            connection.write({"connection_test_result": result})
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Проверка подключения"),
                "message": _("Результат сохранён в подключении."),
                "type": "success",
                "sticky": False,
            },
        }

    def _notification(self, title, message):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": title,
                "message": message,
                "type": "success",
                "sticky": False,
            },
        }

    def action_sync(self):
        for connection in self:
            if not connection.active:
                raise UserError(_("Подключение отключено, синхронизация невозможна."))
            run_sync(connection)
        return self._notification(
            _("Синхронизация"),
            _("Синхронизация запущена, результат доступен в журнале."),
        )

    def action_sync_catalog(self):
        for connection in self:
            if not connection.active:
                raise UserError(_("Подключение отключено, синхронизация невозможна."))
            run_sync(connection, directions=("catalog",))
        return self._notification(
            _("Каталог"),
            _("Импорт каталога запущен, результат доступен в журнале."),
        )

    def action_sync_categories(self):
        from ..services.cards import sync_categories

        for connection in self:
            sync_categories(connection)
        return self._notification(
            _("Справочники"),
            _("Дерево категорий Ozon обновлено."),
        )

    def action_poll_card_tasks(self):
        from ..services.cards import poll_pending_tasks

        count = poll_pending_tasks(self.env)
        return self._notification(
            _("Задачи карточек"),
            _("Обновлено задач: %s.", count),
        )

    @api.model
    def _cron_sync_all(self):
        from ..services.cards import poll_pending_tasks

        connections = self.search([("active", "=", True)])
        for connection in connections:
            try:
                with self.env.cr.savepoint():
                    run_sync(connection)
            except Exception as error:
                _logger.exception(
                    "Marketplace sync failed for connection %s: %s",
                    connection.id,
                    error,
                )
        try:
            poll_pending_tasks(self.env)
        except Exception:
            _logger.exception("Marketplace card task polling failed")
