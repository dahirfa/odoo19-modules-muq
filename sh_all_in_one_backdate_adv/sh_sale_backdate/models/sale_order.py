# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models, api
from datetime import date


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    remarks = fields.Text(string="Remarks")
    is_remarks = fields.Boolean(
        related="company_id.remark_for_sale_order", string="Is Remarks")
    is_remarks_mandatory = fields.Boolean(
        related="company_id.remark_mandatory_for_sale_order", string="Is remarks mandatory")
    is_boolean = fields.Boolean()

    @api.onchange('date_order')
    def onchange_date_order(self):
        if str(self.date_order.date()) < str(date.today()):
            self.is_boolean = True
        else:
            self.is_boolean = False

    def _prepare_confirmation_values(self):

        if self.company_id.backdate_for_sale_order:
            return {
                'state': 'sale',
                # 'date_order': fields.Datetime.now()
            }
        else:
            return {
                'state': 'sale',
                'date_order': fields.Datetime.now()
            }

    def _prepare_invoice(self):
        """
        19.0 port: extend core instead of replacing it. The 17.0 version was a full copy of
        core (already missing `user_id`/`journal_id`), which in 19 would also drop
        `preferred_payment_method_line_id` and the filtering of linked transactions.
        """
        invoice_vals = super()._prepare_invoice()
        invoice_vals['remarks_for_sale'] = self.remarks if self.remarks else False
        # Without the backdate, the invoice date is left to core (set on posting, in the
        # user's timezone): the 17.0 version set the server date at invoice creation.
        if self.company_id.backdate_for_invoice:
            # date_order is stored in UTC: take its date in the user's timezone
            invoice_vals['invoice_date'] = fields.Date.context_today(self, self.date_order)
        return invoice_vals
