# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    remarks_for_purchase = fields.Text(string="Remarks for Purchase")
    is_remarks_for_purchase = fields.Boolean(
        related="company_id.remark_for_purchase_order", string="Is Remarks for Purchase")

    def _get_accounting_date(self, invoice_date, has_tax, lock_dates=None):
        # Core dates a vendor bill of a past period on the last day of that period. A bill
        # of a backdated purchase order keeps its bill date, as the 17.0 version set it
        # ('date' in _prepare_invoice). Lock dates keep precedence.
        accounting_date = super()._get_accounting_date(invoice_date, has_tax, lock_dates=lock_dates)
        if (
            self.company_id.backdate_for_bill
            and self.is_purchase_document(include_receipts=True)
            and self.invoice_line_ids.purchase_line_id
            and not (lock_dates or self._get_violated_lock_dates(invoice_date, has_tax))
        ):
            return invoice_date
        return accounting_date
