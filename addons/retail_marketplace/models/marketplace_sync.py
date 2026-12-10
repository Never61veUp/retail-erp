from odoo import api, fields, models


class RetailMarketplaceSyncRun(models.Model):
    _name = "retail.marketplace.sync.run"
    _description = "Marketplace sync run"
    _order = "started_at desc, id desc"

    connection_id = fields.Many2one(
        "retail.marketplace.connection",
        required=True,
        ondelete="cascade",
        index=True,
    )
    direction = fields.Selection(
        [
            ("orders", "Заказы"),
            ("catalog", "Каталог"),
            ("stocks", "Остатки"),
            ("prices", "Цены"),
        ],
        required=True,
        index=True,
    )
    state = fields.Selection(
        [
            ("running", "Выполняется"),
            ("done", "Успешно"),
            ("error", "С ошибками"),
        ],
        default="running",
        required=True,
        index=True,
    )
    started_at = fields.Datetime(default=fields.Datetime.now, readonly=True)
    finished_at = fields.Datetime(readonly=True)
    processed = fields.Integer(default=0, readonly=True)
    failed = fields.Integer(default=0, readonly=True)
    line_ids = fields.One2many(
        "retail.marketplace.sync.line",
        "run_id",
        string="Журнал",
    )

    @api.depends("connection_id", "direction", "started_at")
    def _compute_display_name(self):
        for run in self:
            run.display_name = "%s / %s / %s" % (
                run.connection_id.name or "",
                dict(run._fields["direction"].selection).get(run.direction, ""),
                fields.Datetime.to_string(run.started_at or fields.Datetime.now()),
            )

    def _finish(self):
        for run in self:
            run.write(
                {
                    "state": "error" if run.failed else "done",
                    "finished_at": fields.Datetime.now(),
                }
            )
        return True

    def _fail(self, error):
        for run in self:
            run._line("error", str(error))
            run.write(
                {
                    "state": "error",
                    "finished_at": fields.Datetime.now(),
                }
            )
        return True

    def _line(self, level, message, reference=False):
        self.ensure_one()
        return self.env["retail.marketplace.sync.line"].create(
            {
                "run_id": self.id,
                "level": level,
                "message": message,
                "reference": reference or False,
            }
        )


class RetailMarketplaceSyncLine(models.Model):
    _name = "retail.marketplace.sync.line"
    _description = "Marketplace sync log line"
    _order = "run_id, id"

    run_id = fields.Many2one(
        "retail.marketplace.sync.run",
        required=True,
        ondelete="cascade",
        index=True,
    )
    level = fields.Selection(
        [
            ("info", "Информация"),
            ("warning", "Предупреждение"),
            ("error", "Ошибка"),
        ],
        default="info",
        required=True,
    )
    reference = fields.Char(string="Карточка/заказ")
    message = fields.Text(required=True)
    connection_id = fields.Many2one(
        related="run_id.connection_id",
        store=True,
        index=True,
    )
    direction = fields.Selection(related="run_id.direction", store=True)
    created_at = fields.Datetime(default=fields.Datetime.now, readonly=True)
