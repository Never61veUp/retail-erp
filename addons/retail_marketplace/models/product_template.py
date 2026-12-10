from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    marketplace_depth_mm = fields.Integer(string="Глубина, мм")
    marketplace_width_mm = fields.Integer(string="Ширина, мм")
    marketplace_height_mm = fields.Integer(string="Высота, мм")
