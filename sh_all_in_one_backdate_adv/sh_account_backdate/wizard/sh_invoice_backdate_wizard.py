# -*- coding: utf-8 -*-
from odoo import models, fields, api
from datetime import date

class InvoiceBackdateWizard(models.TransientModel):

    _name = 'sh.invoice.backdate.wizard'
    _description = "Invoice Backdate Wizard"

    account_move_ids = fields.Many2many('account.move')
    invoice_date = fields.Datetime(
        string="Invoice Date", required=True, default=fields.Date.today)
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company)
    remarks = fields.Text(string="Remarks")
    is_remarks = fields.Boolean(related="company_id.remark_for_move")
    is_remarks_mandatory = fields.Boolean(
        related="company_id.remark_mandatory_move")
    is_boolean = fields.Boolean()

    @api.onchange('invoice_date')
    def onchange_invoice_date(self):
        if str(self.invoice_date) < str(date.today()):
            self.is_boolean = True
        else:
            self.is_boolean = False

    def open_invoice_backdate_wizard(self):
        active_ids = self.env.context.get('active_ids')
        return{
                'name': 'Assign Backdate',
                'res_model': 'sh.invoice.backdate.wizard',
                'view_mode': 'form',
                'view_id': self.env.ref('sh_all_in_one_backdate_adv.invoice_backdate_wizard_view_form').id,
                'context': {
                    'default_account_move_ids': [(6, 0, active_ids)],
                },
                'target': 'new',
                'type': 'ir.actions.act_window'
            }

    def assign_backdate(self):

        if self.company_id.enable_backdate_for_move:

            # 19.0: account.move.write() now rejects changes to invoice_date/date on
            # posted moves unless `skip_readonly_check` is set. It is set here to keep
            # the 17.0 behaviour (posted invoices re-dated in place, number kept, due
            # date and foreign-currency amounts recomputed for the new date).
            moves = self.account_move_ids.with_context(skip_readonly_check=True)

            moves.write({
                'invoice_date': self.invoice_date,
                'remarks': self.remarks
            })

            moves.line_ids.write({
                'date': self.invoice_date,
            })
