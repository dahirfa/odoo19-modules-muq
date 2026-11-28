# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    remarks_for_purchase = fields.Text(
        string="Remarks for Purchase", related="purchase_id.remarks")
    is_remarks_for_purchase = fields.Boolean(
        related="company_id.remark_for_purchase_order", string="Is Remarks for Purchase")

    def write(self, vals):
        # Each receipt takes the confirmation date of its own purchase order: the 17.0
        # version returned inside the loop, applying the first picking's date to all of them.
        # The 17.0 `_set_scheduled_date` (read a non-existent picking.date_approve and
        # replaced the sale one) and `button_validate` (re-dated the move lines of every
        # transfer) overrides are dropped: stock.move _action_done dates the move lines.
        if not vals.get('date_done') or self.env.context.get('sh_purchase_backdate_force_date_done'):
            return super().write(vals)
        backdated = self.filtered(lambda p: p.purchase_id and p.company_id.backdate_for_stock_move)
        for picking in backdated:
            purchase = picking.purchase_id
            super(StockPicking, picking).write(dict(vals, date_done=purchase.date_approve or purchase.date_order))
        return super(StockPicking, self - backdated).write(vals)
