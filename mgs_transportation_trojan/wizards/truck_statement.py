# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import ValidationError
from dateutil.relativedelta import relativedelta

import logging
_logger = logging.getLogger(__name__)


class TruckStatement(models.TransientModel):
    _name = 'mgs_transportation_trojan.truck_statement.wizard'
    _description = 'truck_statement'

    batch_id = fields.Many2one('load.dispatch',string='Batch',required=True)
    truck_id = fields.Many2one('truck.dispatch', required=True)
    
    
    
    def confirm(self):
        data = {
                'ids': self.ids,
                'model': self._name,
                'form': {
                    'batch_id': [self.batch_id.id, self.batch_id.name, self.batch_id.rate_by_weight if self.batch_id.pricing_type == 'weight' else self.batch_id.rate_by_distance],
                    'truck_id': [self.truck_id.id, self.truck_id.name, self.truck_id.partner_id.name],
                    }
                }
        return self.env.ref('mgs_transportation_trojan.action_report_truck_statement').report_action(self, data=data)


class TruckSReport(models.AbstractModel):
    _name           = "report.mgs_transportation_trojan.truck_statement"
    _description    = "Truck Report"

    def _exps(self, batch_id, truck_id):
        load_obj    = self.env['load.dispatch']
        exp_lines   = load_obj._prepare_other_deductions(self.env['truck.dispatch'].browse(truck_id), load_obj.browse(batch_id).analytic_acc_id)
        return exp_lines
    
    
    def _trips(self, batch_id, truck_id):
        trips       = self.env['load.dispatch'].search([('id','=',batch_id)]).load_line_ids.filtered(lambda x: x.truck_id.id == truck_id)
        return trips
    
    # def _sales(self, batch_id, truck_id):
    #     truck_id = self.env['truck.dispatch'].browse(truck_id)
    #     sales       = self.env['sale.order'].search([('invoice_ids','!=', False), ('partner_id.id', '=', truck_id.partner_id.id), ('state', 'in', ('sale', 'done'))]).invoice_ids.invoice_line_ids.filtered(lambda x: x.truck_id.id == truck_id.id and x.load_id.id == batch_id)
    #     return sales
    
    @api.model
    def _get_report_values(self, docids, data=None):
        model = self.env.context.get('active_model')
        docs = self.env[model].browse(self.env.context.get('active_id'))
        return {
            'batch_id': data['form']['batch_id'],
            'truck_id': data['form']['truck_id'],
            'trips': self._trips,
            'exps': self._exps,
            # 'sales': self._sales,
        }
