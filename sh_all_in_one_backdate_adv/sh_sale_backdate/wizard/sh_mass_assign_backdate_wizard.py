# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import models, fields, api, _
from odoo.exceptions import UserError
from datetime import date


class BackdateWizard(models.TransientModel):
    _name = 'sh.sale.backdate.wizard'
    _description = "Sale Backdate Wizard"

    sale_order_ids = fields.Many2many('sale.order')
    date_order = fields.Datetime(
        string="Order Date", required=True, default=fields.Datetime.now)
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company)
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

    def open_backdate_wizard(self):
        active_ids = self.env.context.get('active_ids')

        return {
            'name': 'Assign Backdate',
            'res_model': 'sh.sale.backdate.wizard',
            'view_mode': 'form',
            'view_id': self.env.ref('sh_all_in_one_backdate_adv.sale_order_backdate_wizard_view_form').id,
            'context': {
                    'default_sale_order_ids': [(6, 0, active_ids)],
            },
            'target': 'new',
            'type': 'ir.actions.act_window'
        }

    def assign_backdate(self):
        # Accounting dates are dates in the user's timezone, not the UTC date of date_order.
        backdate = fields.Date.context_today(self, self.date_order)
        remarks = self.remarks if self.remarks else ''
        if self.company_id.backdate_for_invoice or self.company_id.backdate_for_stock_move_so:
            self._check_lock_dates(backdate)
        for sale_order in self.sale_order_ids:
            if self.company_id.backdate_for_sale_order:
                sale_order.write({
                    'date_order': self.date_order,
                    'remarks': remarks
                })

            if self.company_id.backdate_for_invoice:
                self._backdate_invoices(sale_order.invoice_ids, backdate, remarks)

            if self.company_id.backdate_for_stock_move_so:
                for picking in sale_order.picking_ids:
                    stock_moves = picking.move_ids
                    picking.write({
                        'scheduled_date': self.date_order,
                        'remarks_for_sale': remarks,
                    })
                    # Only a done transfer has an effective date. The wizard date is forced:
                    # the stock.picking override would otherwise use the sale order date,
                    # which is not changed when "Enable Backdate for Sale Order" is off.
                    if picking.state == 'done':
                        picking.with_context(sh_sale_backdate_force_date_done=True).date_done = self.date_order
                    stock_moves.write({'date': self.date_order})
                    stock_moves.move_line_ids.write({'date': self.date_order})
                    stock_moves.analytic_account_line_ids.write({'date': backdate})

                    # 19.0: link is now stock.move.account_move_id
                    self._backdate_valuation_entries(stock_moves.account_move_id, backdate)

    def _check_lock_dates(self, backdate):
        """
        Posting moves an accounting date of a locked period to the first open date, while
        the sale order, transfers and invoice date would keep the new date: the stock and
        sales reports would no longer match the accounting ones. Such dates are refused.
        """
        for company in self.sale_order_ids.company_id:
            violations = company._get_lock_date_violations(backdate, purchase=False)
            if violations:
                raise UserError(_(
                    "%(date)s is in a locked accounting period of %(company)s (%(lock_dates)s). "
                    "Choose a later date.",
                    date=fields.Date.to_string(backdate),
                    company=company.name,
                    lock_dates=company._format_lock_dates(violations),
                ))

    def _backdate_invoices(self, invoices, backdate, remarks):
        """
        19.0 port: account.move.write() refuses invoice_date/date changes on a posted move.
        Bypassing it with `skip_readonly_check` would also bypass the lock dates (the
        accounting date is recomputed from invoice_date without being checked), so posted
        invoices are re-dated the standard way: reset to draft, change the date, post again.
        Locked dates are refused beforehand (_check_lock_dates). Posting recomputes the due
        dates and keeps payments reconciled. The journal items are
        kept: `sh_sale_backdate_keep_cogs` stops the anglo-saxon COGS lines from being deleted
        on reset to draft and created again on posting. The invoice number is kept, so the
        date must stay in its sequence period.
        """
        for invoice in invoices.with_context(sh_sale_backdate_keep_cogs=True):
            invoice.remarks_for_sale = remarks
            if invoice.invoice_date == backdate:
                continue
            if invoice.state != 'posted':
                invoice.invoice_date = backdate
                continue
            invoice.button_draft()
            invoice.invoice_date = backdate
            if not invoice._sequence_matches_date():
                raise UserError(_(
                    "Invoice %(invoice)s cannot be backdated to %(date)s: its number belongs to "
                    "another period of the journal sequence. Choose a date in the same period, "
                    "or cancel the invoice and create a new one.",
                    invoice=invoice.name,
                    date=fields.Date.to_string(backdate),
                ))
            invoice.action_post()

    def _backdate_valuation_entries(self, account_moves, backdate):
        """Re-date the stock valuation entries of the backdated transfers (real-time valuation)."""
        for account_move in account_moves:
            if account_move.date == backdate:
                continue
            posted = account_move.state == 'posted'
            if posted:
                account_move.button_draft()
            account_move.date = backdate
            # Keep the entry number unless it belongs to another sequence period.
            if not account_move._sequence_matches_date():
                account_move.name = False
            if posted:
                account_move.action_post()

