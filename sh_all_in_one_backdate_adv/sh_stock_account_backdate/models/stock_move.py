# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import models


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _create_account_move(self):
        """Date the valuation journal entry with the (back)date of its stock moves.

        19.0 port of the 17.0 `_prepare_account_move_vals` override ('date': self.date),
        which no longer exists: stock_account now builds one entry per batch of moves in
        `_create_account_move` and dates it with the `force_period_date` context (or today).

        Moves are grouped by (date, picking / manufacturing order) so each document keeps
        its own entry, as in 17.0: the backdate wizards re-date entries per document and
        must not touch entries shared with other documents.
        An explicit `force_period_date` (e.g. an inventory adjustment accounting date)
        keeps precedence.
        """
        if self.env.context.get('force_period_date'):
            return super()._create_account_move()
        account_moves = self.env['account.move']
        groups = self.grouped(lambda m: (
            m.date.date() if m.date else False,
            m.picking_id,
            m.raw_material_production_id or m.production_id,
        ))
        for (move_date, _picking, _production), moves in groups.items():
            ctx_moves = moves.with_context(force_period_date=move_date) if move_date else moves
            account_moves |= super(StockMove, ctx_moves)._create_account_move()
        return account_moves
