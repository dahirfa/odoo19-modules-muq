# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def unlink(self):
        # stock_account deletes the COGS lines when an invoice is reset to draft and
        # creates new ones when it is posted. Backdating an invoice keeps them instead.
        if self.env.context.get('sh_sale_backdate_keep_cogs'):
            self = self.filtered(lambda line: line.display_type != 'cogs')
        return super().unlink()
