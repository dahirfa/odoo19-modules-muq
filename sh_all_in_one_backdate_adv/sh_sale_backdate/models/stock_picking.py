# -*- coding: utf-8 -*-
# Part of Softhealer Technologies


from odoo import fields, models, api
from datetime import datetime


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    remarks_for_sale = fields.Text(
        string="Remarks for Sale", related="sale_id.remarks")
    is_remarks_for_sale = fields.Boolean(
        related="company_id.remark_for_sale_order", string="Is Remarks for Sale")

    # @api.depends('move_ids.state', 'move_ids.date', 'move_type')
    # def _compute_scheduled_date(self):
    #     for picking in self:
    #         moves_dates = picking.move_ids.filtered(
    #             lambda move: move.state not in ('done', 'cancel')).mapped('date')
    #         if picking.move_type == 'direct':
    #             picking.scheduled_date = min(
    #                 moves_dates, default=picking.scheduled_date or fields.Datetime.now())
    #         else:
    #             picking.scheduled_date = max(
    #                 moves_dates, default=picking.scheduled_date or fields.Datetime.now())

    #         if not picking.company_id.backdate_for_stock_move_so:
    #             picking.scheduled_date = datetime.now()

    #         if picking.company_id.backdate_for_stock_move and picking.sale_id:
    #             picking.scheduled_date = picking.sale_id.date_order

    def write(self, vals):
        # Each picking takes the date of its own sale order: the 17.0 version returned
        # inside the loop, applying the first picking's sale order date to all of them.
        if not vals.get('date_done') or self.env.context.get('sh_sale_backdate_force_date_done'):
            return super().write(vals)
        backdated = self.filtered(lambda p: p.sale_id and p.company_id.backdate_for_stock_move_so)
        for picking in backdated:
            super(StockPicking, picking).write(dict(vals, date_done=picking.sale_id.date_order))
        return super(StockPicking, self - backdated).write(vals)

    def _set_scheduled_date(self):
        # Core refuses cancelled transfers, which the backdate wizard re-dates too. Done
        # transfers are skipped as in core: their moves keep the effective date of the
        # transfer, its move lines and its journal entries (the 17.0 version re-dated them).
        for picking in self:
            if picking.state == 'done':
                continue
            picking.move_ids.write({'date': picking.scheduled_date})
