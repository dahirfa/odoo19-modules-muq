# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from collections import defaultdict

from odoo import fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    remarks_for_sale = fields.Text(
        string="Remarks for Sale", related="picking_id.remarks_for_sale")
    is_remarks_for_sale = fields.Boolean(
        related="company_id.remark_for_sale_order", string="Is Remarks for Sale")

    def _sh_sale_backdate_done_date(self):
        """Effective date of a sale transfer when "Delivery Order has Same Backdate" is on:
        the date of its sale order, as for stock.picking date_done. False otherwise."""
        self.ensure_one()
        if self.picking_id.sale_id and self.company_id.backdate_for_stock_move_so:
            return self.picking_id.sale_id.date_order
        return False

    def _action_done(self, cancel_backorder=False):
        # Validation stamps the moves, their move lines and their stock journal entries
        # with the current date. A backdated sale transfer takes its sale order date on all
        # of them, so the stock moves, moves history, valuation and accounting reports agree.
        # The 17.0 version only re-dated the moves, on every write and for every transfer.
        moves_by_date = defaultdict(lambda: self.env['stock.move'])
        for move in self:
            moves_by_date[move._sh_sale_backdate_done_date()] |= move
        if list(moves_by_date) in ([], [False]):
            return super()._action_done(cancel_backorder=cancel_backorder)
        done_moves = self.env['stock.move']
        for done_date, moves in moves_by_date.items():
            if done_date:
                moves = moves.with_context(
                    sh_sale_backdate_done_date=fields.Datetime.to_string(done_date),
                    force_period_date=fields.Date.to_string(fields.Date.context_today(self, done_date)),
                )
            done_moves |= super(StockMove, moves)._action_done(cancel_backorder=cancel_backorder)
        return done_moves.with_env(self.env)

    def write(self, vals):
        done_date = self.env.context.get('sh_sale_backdate_done_date')
        if done_date and 'date' in vals and vals.get('state') == 'done':
            vals = dict(vals, date=done_date)
        return super().write(vals)

    def _prepare_analytic_line_values(self, account_field_values, amount, unit_amount):
        # Analytic items of stock moves default to today: keep them on the backdated move date.
        values = super()._prepare_analytic_line_values(account_field_values, amount, unit_amount)
        if self.state == 'done' and self._sh_sale_backdate_done_date():
            values['date'] = fields.Date.context_today(self, self.date)
        return values
