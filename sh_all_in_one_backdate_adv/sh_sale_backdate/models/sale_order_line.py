# -*- coding: utf-8 -*-
# Part of Softhealer Technologies.
from odoo import models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _prepare_procurement_values(self):
        res = super()._prepare_procurement_values()
        # Without the backdate, core dates are kept (lead times, commitment date): the 17.0
        # version replaced them with today's date.
        if self.company_id.backdate_for_stock_move_so and self.order_id:
            res['date_deadline'] = self.order_id.date_order
            res['date_planned'] = self.order_id.date_order
        return res
