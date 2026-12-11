from odoo.exceptions import UserError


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

    def pull_catalog(self, last_id=None, limit=1000):
        raise NotImplementedError

    def pull_categories(self):
        raise NotImplementedError

    def pull_category_attributes(self, category):
        raise NotImplementedError

    def pull_attribute_values(self, attribute, last_id=None, limit=1000):
        raise NotImplementedError

    def search_attribute_values(self, attribute, query, limit=50):
        raise NotImplementedError

    def push_product(self, payload):
        raise NotImplementedError

    def poll_import_task(self, task_id):
        raise NotImplementedError

    def fetch_products_info(self, offer_ids):
        raise NotImplementedError

    def import_pictures(self, offer_id, images, primary_image=None):
        raise NotImplementedError

    def set_visibility(self, sku, placement):
        raise NotImplementedError

    def get_visibility(self, sku_ids):
        raise NotImplementedError

    def set_archive(self, product_ids, archive=True):
        raise NotImplementedError

    def change_offer_id(self, product_id, current_offer_id, new_offer_id):
        raise NotImplementedError
