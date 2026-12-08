{
    "name": "Retail POS",
    "version": "19.0.1.0.0",
    "summary": "Retail point of sale provisioning per store",
    "author": "",
    "license": "LGPL-3",
    "depends": ["point_of_sale", "stock", "product", "sale"],
    "data": [
        "security/ir.model.access.csv",
        "views/retail_pos_provision_wizard_views.xml",
    ],
    "installable": True,
    "application": False,
}
