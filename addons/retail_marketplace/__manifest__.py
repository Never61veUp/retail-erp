{
    "name": "Retail Marketplace",
    "version": "19.0.1.0.0",
    "summary": "Marketplace integrations: Ozon pilot for orders, stock and price sync",
    "author": "",
    "license": "LGPL-3",
    "depends": ["product", "sale", "sale_stock", "stock", "stock_account"],
    "data": [
        "security/marketplace_security.xml",
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "views/marketplace_connection_views.xml",
        "views/marketplace_mapping_views.xml",
        "views/marketplace_sync_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
}
