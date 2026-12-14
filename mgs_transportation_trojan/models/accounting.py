# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.exceptions import ValidationError
from dateutil.relativedelta import relativedelta

import logging
_logger = logging.getLogger(__name__)




# Account.move inherit
class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    truck_id = fields.Many2one('truck.dispatch',related='move_line_id.truck_id',store=True)
    billed = fields.Boolean(string='billed',related='move_line_id.trip_bill_line',store=True)
    load_id=fields.Many2one('load.dispatch',related='move_line_id.load_id',store=True)
    waybill = fields.Char(string="Waybill")
    atl = fields.Char(string="ATL")


class AccountMove(models.Model):
    _inherit = 'account.move'
    
    load_id=fields.Many2one('load.dispatch')
    analytic_account_id = fields.Many2one("account.analytic.account",
    related='load_id.analytic_acc_id',
    readonly=True,
    store=True
    )
    waybill = fields.Char(string="Waybill", tracking=True)
    atl = fields.Char(string="ATL", tracking=True)

    def _mgs_amount_total_words(self):
        """Total in words for the UNICEF / WFP invoice reports,
        e.g. 'one thousand, two hundred and thirty-one point six eight Dollars only'."""
        self.ensure_one()
        try:
            from num2words import num2words
        except ImportError:
            return 'Manual'
        words = num2words(self.amount_total, lang='en')
        return '%s %s only' % (words, self.currency_id.currency_unit_label or self.currency_id.name)


class HEXP(models.Model):
    _inherit = 'hr.expense'

    load_id = fields.Many2one('load.dispatch')
    truck_id = fields.Many2one('truck.dispatch')
    trailer_id =  fields.Many2one('trailer.dispatch')
    bill_trailer = fields.Boolean(string="Bill Trailer?", default=False)
    
   
    
    @api.onchange("truck_id", "load_id", 'trailer_id', 'bill_trailer')
    def onchange_truck_id(self):
        for rec in self:
            if rec.load_id:
                
                analytic_distribution = {
                    str(rec.load_id.analytic_acc_id.id): 100
                }

                if rec.bill_trailer and rec.truck_id.trailer_id and rec.truck_id.trailer_id.analytic_acc_id:
                    # Use trailer account only
                    analytic_distribution[str(rec.truck_id.trailer_id.analytic_acc_id.id)] = 100
                else:
                    # Use truck account only
                    if rec.truck_id.analytic_acc_id:
                        analytic_distribution[str(rec.truck_id.analytic_acc_id.id)] = 100

                rec.analytic_distribution = analytic_distribution
                
                # rec.analytic_distribution = {str(rec.load_id.analytic_acc_id.id): 100, str(rec.truck_id.analytic_acc_id.id): 100, str(rec.truck_id.trailer_id.id): 100}
                employee_id = self.env['res.partner'].search([('id', '=', rec.truck_id.driver_id.id), ('employee_ids.driver_role', '=', 'driver')], limit=1).employee_ids[:1]

                rec.employee_id = employee_id
    
    
    

class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    exp_truck_id    =fields.Many2one('truck.dispatch',readonly=False,related='expense_id.truck_id', string='Expense Truck',store=True)
    trip_bill_line  =fields.Boolean(string='billed',default=False)
    load_id         =fields.Many2one('load.dispatch',related='move_id.load_id',readonly=True,store=True)
    trip_id         =fields.Many2one('load.line.dispatch')
    truck_id        =fields.Many2one('truck.dispatch',readonly=False,compute='get_exp_truck_id',store=True)
    trailer_id      =fields.Many2one('trailer.dispatch',readonly=False,store=True)
    waybill = fields.Char(string="Waybill", tracking=True)
    atl = fields.Char(string="ATL", tracking=True)

    def _search_truck_id(self, operator, value):
        return ['|',('truck_id.name', 'ilike', value), ('truck_id.ref', 'ilike', value)]
    
    def _search_load_id(self, operator, value):
        return ['|',('load_id.name', 'ilike', value), ('load_id.reference', 'ilike', value)]
    
    @api.depends('exp_truck_id')
    def get_exp_truck_id(self):
        for r in self:
            if r.exp_truck_id and not r.truck_id:
                r.truck_id=r.exp_truck_id.id
            else:
                r.truck_id=None

    # @api.onchange('analytic_distribution')
    # def _onchange_analytic_account_id(self):
    #     for r in self:
    #         if r.move_id.move_type != 'entry' and r.move_id.analytic_account_id:
    #             r.analytic_distribution = {str(r.move_id.analytic_account_id.id) :100.0}
