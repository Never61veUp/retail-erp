from odoo import fields, models
from odoo.tools import float_round


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    retail_issued_points = fields.Float(
        digits=(16, 2), readonly=True, copy=False, groups="point_of_sale.group_pos_manager",
    )
    retail_used_points = fields.Float(
        digits=(16, 2), readonly=True, copy=False, groups="point_of_sale.group_pos_manager",
    )

    def _retail_allocate_points(self, issued, used, cart):
        lines = self.filtered(lambda line: line.qty > 0 and not line.is_reward_line).sorted("id")
        earned_weights = [max(line.price_subtotal_incl, 0) for line in lines]
        spent_weights = [
            max(entry["discount"] - entry["base_discount"], 0) * max(line.price_unit * line.qty, 0)
            if (entry := cart.get(line.uuid)) else 0
            for line in lines
        ]
        earned = self._retail_split(issued, earned_weights)
        spent = self._retail_split(used, spent_weights)
        for line, issued_share, used_share in zip(lines, earned, spent):
            line.write({"retail_issued_points": issued_share, "retail_used_points": used_share})

    @staticmethod
    def _retail_split(points, weights):
        total = sum(weights)
        if not total:
            return [0] * len(weights)
        allocated, cumulative = 0, 0
        shares = []
        for weight in weights:
            cumulative += weight
            next_allocated = float_round(points * cumulative / total, precision_digits=2)
            shares.append(next_allocated - allocated)
            allocated = next_allocated
        return shares

    def _retail_refund_delta(self, previous, current):
        self.ensure_one()
        before = min(previous / self.qty, 1)
        after = min((previous + current) / self.qty, 1)
        def delta(points):
            return (
                float_round(points * after, precision_digits=2)
                - float_round(points * before, precision_digits=2)
            )
        return delta(self.retail_used_points), delta(self.retail_issued_points)
