# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    remarks_for_sale = fields.Text(string="Remarks for Sale")
    is_remarks_for_sale = fields.Boolean(
        related="company_id.remark_for_sale_order", string="Is Remarks for Sale")

    def _stock_account_prepare_realtime_out_lines_vals(self):
        # A backdated invoice keeps its COGS lines when reset to draft (see
        # account.move.line unlink), so they must not be generated again on posting.
        if self.env.context.get('sh_sale_backdate_keep_cogs'):
            self = self.filtered(lambda move: not any(line.display_type == 'cogs' for line in move.line_ids))
        return super()._stock_account_prepare_realtime_out_lines_vals()
