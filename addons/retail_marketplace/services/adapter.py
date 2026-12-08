import logging

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

ADAPTER_REGISTRY = {}


def register_adapter(code, adapter_class, replace=False):
    if code in ADAPTER_REGISTRY and not replace:
        return ADAPTER_REGISTRY[code]
    ADAPTER_REGISTRY[code] = adapter_class
    return adapter_class


def get_adapter_class(code):
    return ADAPTER_REGISTRY.get(code)


def supported_marketplace_types():
    return sorted(ADAPTER_REGISTRY)


def get_adapter(env, connection):
    adapter_class = ADAPTER_REGISTRY.get(connection.marketplace_type)
    if not adapter_class:
        raise UserError(
            env._(
                "Маркетплейс '%(code)s' не поддерживается. Доступные типы: %(types)s.",
                code=connection.marketplace_type,
                types=", ".join(supported_marketplace_types()) or "-",
            )
        )
    return adapter_class(env, connection)


class MarketplaceAdapter:
    def __init__(self, env, connection, client=None):
        self.env = env
        self.connection = connection
        self.client = client

    def fetch_orders(self, since):
        raise NotImplementedError

    def check_connection(self):
        return []

    def push_stocks(self, items):
        raise NotImplementedError

    def push_prices(self, items):
        raise NotImplementedError
