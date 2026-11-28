# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    remarks_for_purchase = fields.Text(
        string="Remarks for Purchase", related="move_id.remarks_for_purchase")
    is_remarks_for_purchase = fields.Boolean(
        related="company_id.remark_for_purchase_order", string="Is Remarks for Purchase")

    def write(self, vals):
        # Done move lines are stamped with the current date: a backdated receipt takes
        # its purchase confirmation date instead (see stock.move _action_done).
        done_date = self.env.context.get('sh_purchase_backdate_done_date')
        if done_date and 'date' in vals:
            vals = dict(vals, date=done_date)
        return super().write(vals)
