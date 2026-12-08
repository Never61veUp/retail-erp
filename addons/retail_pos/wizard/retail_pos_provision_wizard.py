from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError


class RetailPosProvisionWizard(models.TransientModel):
    _name = "retail.pos.provision.wizard"
    _description = "Retail POS Register Provisioning"

    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Store Warehouse",
        required=True,
        domain="[('company_id', '=', company_id)]",
    )
    name = fields.Char(
        string="Register Name",
        help="Defaults to the warehouse name. Use different names for several registers in one store.",
    )
    pricelist_id = fields.Many2one(
        "product.pricelist",
        string="Pricelist",
        required=True,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
    )
    cash_journal_id = fields.Many2one(
        "account.journal",
        string="Cash Journal",
        domain="[('type', '=', 'cash'), ('company_id', '=', company_id)]",
    )
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Bank Journal",
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        company = self.env.company
        if "cash_journal_id" in fields_list and not values.get("cash_journal_id"):
            cash_journal = self.env["account.journal"].search([
                ("company_id", "=", company.id),
                ("type", "=", "cash"),
                ("pos_payment_method_ids", "=", False),
            ], limit=1) or self.env["account.journal"].search([
                ("company_id", "=", company.id),
                ("type", "=", "cash"),
            ], limit=1)
            values["cash_journal_id"] = cash_journal.id
        if "bank_journal_id" in fields_list and not values.get("bank_journal_id"):
            bank_journal = self.env["account.journal"].search([
                ("company_id", "=", company.id),
                ("type", "=", "bank"),
            ], limit=1)
            values["bank_journal_id"] = bank_journal.id
        if "pricelist_id" in fields_list and not values.get("pricelist_id"):
            pricelist = self.env["product.pricelist"].search([
                ("company_id", "in", [False, company.id]),
            ], limit=1)
            values["pricelist_id"] = pricelist.id
        return values

    @api.onchange("warehouse_id")
    def _onchange_warehouse_id(self):
        if self.warehouse_id and not self.name:
            self.name = self.warehouse_id.name

    def _get_or_create_cash_method(self, config, company, warehouse, register_name):
        if config:
            cash_methods = config.payment_method_ids.filtered("is_cash_count")
            if len(cash_methods) > 1:
                raise UserError(_(
                    "У кассы несколько наличных способов оплаты. Оставьте один и повторите настройку."
                ))
            if cash_methods:
                return cash_methods
        method_name = "Наличные — %s — %s" % (warehouse.name, register_name)
        journal_methods = self.env["pos.payment.method"].search([
            ("journal_id", "=", self.cash_journal_id.id),
        ])
        if len(journal_methods) > 1:
            raise UserError(_(
                "В кассовом журнале несколько способов оплаты. Для каждой кассы нужен отдельный кассовый журнал."
            ))
        if journal_methods:
            method = journal_methods
            other_configs = method.config_ids - config
            if other_configs:
                raise UserError(_(
                    "Кассовый журнал «%s» уже используется кассой «%s». "
                    "Создайте отдельный кассовый журнал для каждой кассы."
                ) % (self.cash_journal_id.name, other_configs[0].name))
            return method
        values = {
            "name": method_name,
            "journal_id": self.cash_journal_id.id,
            "company_id": company.id,
        }
        if company.account_default_pos_receivable_account_id:
            values["receivable_account_id"] = company.account_default_pos_receivable_account_id.id
        return self.env["pos.payment.method"].create(values)

    def _get_or_create_bank_method(self, company):
        method_name = "Карта"
        method = self.env["pos.payment.method"].search([
            ("company_id", "=", company.id),
            ("name", "=", method_name),
            ("is_cash_count", "=", False),
            ("journal_id.type", "=", "bank"),
        ], limit=1)
        if method:
            return method
        values = {
            "name": method_name,
            "journal_id": self.bank_journal_id.id,
            "company_id": company.id,
        }
        outstanding_account = self.env["account.chart.template"].with_company(company).ref(
            "account_journal_payment_debit_account_id",
            raise_if_not_found=False,
        )
        if outstanding_account:
            values["outstanding_account_id"] = outstanding_account.id
        return self.env["pos.payment.method"].create(values)

    def _prepare_receipt_header(self, warehouse, company):
        parts = [warehouse.name, company.name]
        address = ", ".join(filter(None, [company.street, company.city]))
        if address:
            parts.append(address)
        return "\n".join(parts)

    def _prepare_receipt_footer(self, company):
        parts = [value for value in [company.phone, company.email, company.website] if value]
        if company.vat:
            parts.append(company.vat)
        return "\n".join(parts)

    def action_provision(self):
        self.ensure_one()
        company = self.company_id
        warehouse = self.warehouse_id
        if not warehouse:
            raise UserError(_("Выберите склад магазина для настройки кассы."))
        if not self.pricelist_id:
            raise UserError(_("Выберите прайс-лист для кассы."))
        if not self.bank_journal_id or self.bank_journal_id.type != "bank":
            raise UserError(_("Выберите банковский журнал компании. Создайте его в разделе Бухгалтерия → Журналы."))
        if company.point_of_sale_update_stock_quantities != "real":
            raise UserError(_(
                "Включите обновление остатков POS в реальном времени: "
                "Настройки → Точка продаж → Обновление остатков."
            ))

        register_name = (self.name or warehouse.name).strip()
        if not register_name:
            raise UserError(_("Укажите имя кассы."))

        picking_type = warehouse.pos_type_id or warehouse.out_type_id
        if not picking_type:
            raise UserError(_("У склада магазина нет операции для продаж POS."))

        config = self.env["pos.config"].search([
            ("company_id", "=", company.id),
            ("warehouse_id", "=", warehouse.id),
            ("name", "=", register_name),
            ("retail_pos_managed", "=", True),
        ], limit=1)

        cash_methods = config.payment_method_ids.filtered("is_cash_count") if config else self.env["pos.payment.method"]
        if len(cash_methods) > 1:
            raise UserError(_(
                "У кассы несколько наличных способов оплаты. Оставьте один и повторите настройку."
            ))
        if not cash_methods and (not self.cash_journal_id or self.cash_journal_id.type != "cash"):
            raise UserError(_("Выберите кассовый журнал компании. Создайте его в разделе Бухгалтерия → Журналы."))

        cash_method = self._get_or_create_cash_method(config, company, warehouse, register_name)
        bank_method = self._get_or_create_bank_method(company)

        if config:
            pricelist_commands = [Command.link(self.pricelist_id.id)]
            payment_commands = [Command.link(cash_method.id), Command.link(bank_method.id)]
        else:
            pricelist_commands = [Command.set([self.pricelist_id.id])]
            payment_commands = [Command.set([cash_method.id, bank_method.id])]

        values = {
            "name": register_name,
            "company_id": company.id,
            "picking_type_id": picking_type.id,
            "pricelist_id": self.pricelist_id.id,
            "use_pricelist": True,
            "available_pricelist_ids": pricelist_commands,
            "payment_method_ids": payment_commands,
            "receipt_header": self._prepare_receipt_header(warehouse, company),
            "receipt_footer": self._prepare_receipt_footer(company),
            "retail_pos_managed": True,
        }
        if config:
            config.write(values)
        else:
            config = self.env["pos.config"].create(values)

        return {
            "type": "ir.actions.act_window",
            "name": _("Розничная касса"),
            "res_model": "pos.config",
            "res_id": config.id,
            "view_mode": "form",
            "target": "current",
        }
