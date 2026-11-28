# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    remarks_for_sale = fields.Text(
        string="Remarks for sale", related="move_id.remarks_for_sale")
    is_remarks_for_sale = fields.Boolean(
        related="company_id.remark_for_sale_order", string="Is Remarks for sale")

    def write(self, vals):
        # Done move lines are stamped with the current date: a backdated sale transfer
        # takes its sale order date instead (see stock.move _action_done).
        done_date = self.env.context.get('sh_sale_backdate_done_date')
        if done_date and 'date' in vals:
            vals = dict(vals, date=done_date)
        return super().write(vals)
