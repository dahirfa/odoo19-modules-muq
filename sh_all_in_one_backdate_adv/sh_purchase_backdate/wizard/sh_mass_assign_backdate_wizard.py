# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import models, fields, api, _
from odoo.exceptions import UserError
from datetime import date


class BackdateWizard(models.TransientModel):
    _name = 'sh.purchase.backdate.wizard'
    _description = "Purchase Backdate Wizard"

    purchase_order_ids = fields.Many2many('purchase.order')
    date_planned = fields.Datetime(
        string="Receipt Date", required=True, default=fields.Datetime.now)
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company)
    remarks = fields.Text(string="Remarks")
    is_remarks = fields.Boolean(
        related="company_id.remark_for_purchase_order", string="Is Remarks")
    is_remarks_mandatory = fields.Boolean(
        related="company_id.remark_mandatory_for_purchase_order", string="Is remarks mandatory")
    is_boolean = fields.Boolean()

    @api.onchange('date_planned')
    def onchange_date_planned(self):
        if self.date_planned:
            if str(self.date_planned.date()) < str(date.today()):
                self.is_boolean = True
            else:
                self.is_boolean = False

    def open_backdate_wizard(self):
        active_ids = self.env.context.get('active_ids')

        return {
            'name': 'Assign Backdate',
            'res_model': 'sh.purchase.backdate.wizard',
            'view_mode': 'form',
            'view_id': self.env.ref('sh_all_in_one_backdate_adv.purchase_order_backdate_wizard_view_form').id,
            'context': {
                    'default_purchase_order_ids': [(6, 0, active_ids)],
            },
            'target': 'new',
            'type': 'ir.actions.act_window'
        }

    def assign_backdate(self):
        # Accounting dates are dates in the user's timezone, not the UTC date of date_planned.
        backdate = fields.Date.context_today(self, self.date_planned)
        remarks = self.remarks if self.remarks else ''
        if self.company_id.backdate_for_bill or self.company_id.backdate_for_stock_move:
            self._check_lock_dates(backdate)
        for purchase_order in self.purchase_order_ids:

            if self.company_id.backdate_for_purchase_order:
                vals = {'date_planned': self.date_planned, 'remarks': remarks}
                # Only a confirmed order has a confirmation date.
                if purchase_order.date_approve:
                    vals['date_approve'] = self.date_planned
                purchase_order.write(vals)

            if self.company_id.backdate_for_bill:
                self._backdate_bills(purchase_order.invoice_ids, backdate, remarks)

            if self.company_id.backdate_for_stock_move:
                for picking in purchase_order.picking_ids:
                    stock_moves = picking.move_ids
                    picking.remarks_for_purchase = remarks
                    # Core refuses a new scheduled date on a cancelled transfer.
                    if picking.state != 'cancel':
                        picking.scheduled_date = self.date_planned
                    # Only a done transfer has an effective date. The wizard date is forced:
                    # the stock.picking override would otherwise use the confirmation date,
                    # which is not changed when "Enable Backdate for Purchase Order" is off.
                    if picking.state == 'done':
                        picking.with_context(sh_purchase_backdate_force_date_done=True).date_done = self.date_planned
                    stock_moves.write({'date': self.date_planned})
                    stock_moves.move_line_ids.write({'date': self.date_planned})
                    stock_moves.analytic_account_line_ids.write({'date': backdate})

                    # 19.0: link is now stock.move.account_move_id
                    self._backdate_valuation_entries(stock_moves.account_move_id, backdate)

    def _check_lock_dates(self, backdate):
        """
        Posting moves an accounting date of a locked period to the first open date, while
        the purchase order, receipts and bill date would keep the new date: the stock and
        purchase reports would no longer match the accounting ones. Such dates are refused.
        """
        for company in self.purchase_order_ids.company_id:
            violations = company._get_lock_date_violations(backdate, sale=False)
            if violations:
                raise UserError(_(
                    "%(date)s is in a locked accounting period of %(company)s (%(lock_dates)s). "
                    "Choose a later date.",
                    date=fields.Date.to_string(backdate),
                    company=company.name,
                    lock_dates=company._format_lock_dates(violations),
                ))

    def _backdate_bills(self, bills, backdate, remarks):
        """
        19.0 port: account.move.write() refuses invoice_date/date changes on a posted move
        (the 17.0 version wrote them directly). Posted bills are re-dated the standard way:
        reset to draft, change the date, post again. Locked dates are refused beforehand
        (_check_lock_dates). Posting recomputes the due dates and the price difference lines
        and keeps payments reconciled. The bill number is kept unless it belongs to another
        period of the journal sequence: the bill then takes the next number of its new period,
        as the stock valuation entries do (the old number is left as a gap).
        """
        for bill in bills:
            bill.remarks_for_purchase = remarks
            if bill.invoice_date == backdate:
                continue
            if bill.state != 'posted':
                bill.invoice_date = backdate
                continue
            bill.button_draft()
            bill.invoice_date = backdate
            if not bill._sequence_matches_date():
                bill.name = False
            bill.action_post()

    def _backdate_valuation_entries(self, account_moves, backdate):
        """Re-date the stock valuation entries of the backdated receipts (real-time valuation)."""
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
