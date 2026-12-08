{
    "name": "Розничная лояльность",
    "version": "19.0.1.0.0",
    "summary": "Баллы и предложения для повторных кассовых покупок",
    "license": "LGPL-3",
    "depends": ["pos_loyalty"],
    "data": [
        "security/ir.model.access.csv",
        "security/retail_loyalty_security.xml",
        "views/loyalty_program_views.xml",
        "views/pos_config_views.xml",
        "views/pos_order_views.xml",
        "wizard/loyalty_adjustment_views.xml",
        "wizard/loyalty_balance_report_views.xml",
        "views/loyalty_audit_views.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "retail_loyalty/static/src/checkout.js",
            "retail_loyalty/static/src/checkout.xml",
        ],
    },
    "installable": True,
    "application": False,
}
