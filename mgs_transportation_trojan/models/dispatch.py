# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import ValidationError, UserError
from dateutil.relativedelta import relativedelta
from odoo.tools.safe_eval import safe_eval

import logging
_logger = logging.getLogger(__name__)



class Load(models.Model):
    _name = 'load.dispatch'
    _description = 'Batch'
    _order="id DESC"
    _inherit = ['mail.thread']

    name = fields.Char(string='Batch No.',tracking=True, copy=False)
    date = fields.Date(default=fields.Date.today(),tracking=True, copy=False)
    reference = fields.Char(string='Reference',tracking=True, copy=False)
    company_id = fields.Many2one('res.company', string='Company',tracking=True, default=lambda self: self.env.company)
    customer_id = fields.Many2one('res.partner', string='Customer', required=True, tracking=True)
    section_id = fields.Many2one(string='Section', comodel_name="mgs.transportation.trojan.sections", tracking=True)
    sub_section_id = fields.Many2one(string='Sub Section', comodel_name="mgs.transportation.trojan.sub.sections", tracking=True, domain="[('section_id', '=', section_id)]")
    bill_count = fields.Integer(compute='_compute_invoice',tracking=True, string='# of Bills', copy=False, default=0)
    refund_count = fields.Integer(compute='_compute_invoice',tracking=True, string='# of Refunds', copy=False, default=0)
        
    expense_count = fields.Integer(compute='_compute_expenses',tracking=True, string='# of Expenses', copy=False, default=0)
    invoice_count = fields.Integer(compute="_compute_invoice",tracking=True, string='# of Invoices', copy=False, default=0)
    load_line_ids = fields.One2many('load.line.dispatch','load_id', copy=False)
    analytic_acc_id = fields.Many2one('account.analytic.account', string='Analytic Account',tracking=True,copy=False)
    state = fields.Selection([('new', 'New'), ('running', 'Running'), ('closed', 'Closed'), ('canceled', 'Canceled')], string='Status', readonly=True , default='new',tracking=True)
    trip_count= fields.Integer(compute='compute_trips', string='Waybill', default=0,tracking=True)
    invoice_id = fields.Many2one('account.move',string='Customer Invoice' ,domain=[('move_type','=','out_invoice')], copy=False)
    billed = fields.Boolean(default=False)
    currency_id = fields.Many2one('res.currency', "Currency",default=lambda self: self.env.company.currency_id,readonly=True)
    pricing_type = fields.Selection(string="Pricing Type", selection=[('weight', 'By Weight'), ('distance', 'By Distance')], tracking=True)
    rate_by_distance = fields.Monetary(string="Rate by Distance", tracking=True)
    rate_by_weight = fields.Monetary(string="Rate by Weight", tracking=True)
    rate_by_day = fields.Monetary(string="Rate by Day", tracking=True)
    batch_type = fields.Selection(string="Batch Type", selection=[('local', 'Local'),('long distance', 'Long Distance')])
    quotation_line_ids = fields.One2many("mgs.batch.quotation.line", "batch_id", string="Quotation Lines")
    quotation_num = fields.Char(string="Quotation No.", tracking=True, copy=False)
    contract_num = fields.Char(string="Contract #", tracking=True)
    
    
    @api.depends('load_line_ids')
    def compute_trips(self):
        for r in self:
            r.trip_count=len(r.load_line_ids)

    def start_load(self):
        if not self.pricing_type and self.batch_type == "long distance":
            raise ValidationError("Please Set the Pricing Type for the Batch!")
        if (self.pricing_type == 'distance' and self.rate_by_distance == 0.00 and self.batch_type == "long distance") or (self.pricing_type == 'weight' and self.rate_by_weight == 0.00 and self.batch_type == "long distance") or (self.batch_type == "local" and self.rate_by_day == 0.00):
            raise ValidationError("Please Set the Rate for the Batch!")
        return self.write({'state': 'running'})

    def cancel_load(self):
        return self.write({'state': 'canceled'})

    def close_load(self):
        return self.write({'state': 'closed'})

    def reset_to_new(self):
        return self.write({'state': 'new'})

    # VIEWS
    def view_debit_notes(self):
        action = self.env.ref('account.action_move_in_refund_type')
        result = action.sudo().read()[0]
        result['context'] = {}
        result['context']['default_move_type'] = 'in_refund'
        result['context']['default_analytic_account_id'] = self.analytic_acc_id.id
        result['context']['default_load_id'] = self.id
        result['context']['default_invoice_origin'] = self.name
        result['domain'] = [('load_id', '=', self.id), ('move_type', '=', 'in_refund')]
        return result

    def view_bill(self):
        action = self.env.ref('account.action_move_in_invoice_type')
        result = action.sudo().read()[0]
        result['context'] = {}
        result['context']['default_move_type'] = 'in_invoice'
        result['context']['default_analytic_account_id'] = self.analytic_acc_id.id
        result['context']['default_load_id'] = self.id
        journal_domain = [('type', '=', 'purchase'),('company_id', '=', self.company_id.id)]
        default_journal_id = self.env['account.journal'].search(journal_domain, limit=1)
        if default_journal_id:
            result['context']['default_journal_id'] = default_journal_id.id
        result['context']['default_invoice_origin'] = self.name
        result['domain'] = "[('analytic_account_id', '=', " + str(self.analytic_acc_id.id) + "), ('move_type', '=', 'in_invoice')]"
        return result

    def view_invoice(self):
        action = self.env.ref('account.action_move_out_invoice_type')
        result = action.sudo().read()[0]

        result['context'] = {}
        result['context']['default_move_type'] = 'out_invoice'
        result['context']['default_analytic_account_id'] = self.analytic_acc_id.id
        result['context']['default_load_id'] = self.id
        journal_domain = [
            ('type', '=', 'sale'),
            ('company_id', '=', self.company_id.id)
        ]
        default_journal_id = self.env['account.journal'].search(journal_domain, limit=1)
        if default_journal_id:
            result['context']['default_journal_id'] = default_journal_id.id

        result['context']['default_invoice_origin'] = self.name
        if self.customer_id:
            result['context']['default_partner_id'] = self.customer_id.id
        result['domain'] = "[('analytic_account_id', '=', " + str(self.analytic_acc_id.id) + "), ('move_type', '=', 'out_invoice')]"
        return result

    def view_expense(self):
        return {
            "name": "Expense",
            "type": "ir.actions.act_window",
            "view_mode": "list,form",
            "res_model": "hr.expense",
            'context': {'default_analytic_distribution': {str(self.analytic_acc_id.id): 100}, "default_payment_mode":'company_account', "default_load_id":self.id},
            "domain": [("load_id.id", "=", self.id)],
        }

    def view_trips(self):
        action = self.env.ref('mgs_transportation_trojan.trip_list_action')
        result = action.sudo().read()[0]
        result['context'] = {}
        result['context']['default_load_id'] = self.id
        result['domain'] = "[('load_id', '=', " + str(self.id) + ")]"
        result['context']['create']=False if self.state in ('closed','canceled') else True
        return result
    
    def view_cost_and_revenue_analytic(self):
        """
        View analytic lines for the current analytic account
        Based on Odoo 18's actual implementation using auto_account_id
        """
        action = self.env.ref('analytic.account_analytic_line_action')

        result = action.read()[0]

        result['domain'] = [('auto_account_id', '=', self.analytic_acc_id.id)]
        
        result['context'] = {
            'search_default_group_date': 1,  # Keep Odoo's default grouping
            'default_auto_account_id': self.analytic_acc_id.id,
        }
        
        return result
    
    
    
    
    
    # COMPUTE FUNCTIONS
    @api.depends('analytic_acc_id')
    def _compute_invoice(self):
        for r in self:
            r.bill_count = self.env['account.move'].sudo().search_count([('analytic_account_id', '=', r.analytic_acc_id.id), ('move_type', '=', 'in_invoice')])
            r.invoice_count = self.env["account.move"].sudo().search_count([('analytic_account_id', '=', r.analytic_acc_id.id), ('move_type', '=', 'out_invoice')])
            r.refund_count = self.env["account.move"].sudo().search_count([('analytic_account_id', '=', r.analytic_acc_id.id), ('move_type', '=', 'in_refund')])
    
    # @api.depends('analytic_acc_id')
    def _compute_expenses(self):
        obj=self.env['hr.expense']
        for r in self:
            # r.expense_count = obj.search_count(['|',('load_id.id','=',r.id),('analytic_distribution','=',r.analytic_acc_id)])
            r.expense_count = obj.search_count([('load_id.id','=',r.id)])
            
           
    #  OVERRIDES
            
    @api.model_create_multi
    def create(self, vals_list):
        # Validate Settings
        if not self.env.company.transport_product_id or not  self.env.company.commision_product_id or not  self.env.company.transport_analytic_plan_id:
            raise ValidationError("Please Setup Configuration Parameters!")


        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code('load.dispatch') or 'New'
            vals['quotation_num'] = self.env['ir.sequence'].next_by_code('quotation.number') or 'New'
        result = super(Load, self).create(vals_list)

        analytic_account_obj=self.env['account.analytic.account']
        for rec in result:
            if rec.name:
                new_analytic_acc=analytic_account_obj.create({
                    'name':rec.name,
                    'plan_id':self.env.company.transport_analytic_plan_id.id
                })

            rec.write({
                'analytic_acc_id': new_analytic_acc.id,
            })
        return result

    def name_get(self):
        result = []
        for record in self:
            if record.reference:
                name =  f"{record.name} - {record.reference}"
            if record.customer_id:
                name+=  f' - {record.customer_id.name}'
            else:
                name = record.name
            result.append((record.id, name))
        return result
    
    
    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(Load, self).unlink()
        

    
    #  BILL FUNICTIONS
    
    
    def create_vendor_bills(self):
        account_move_obj=self.env['account.move']
        product_id=self.env.company.transport_product_id
        commision_product_id = self.env.company.commision_product_id
        truck_obj = self.env['truck.dispatch']
        trucks = truck_obj.browse(self.get_third_party_trucks())
        for truck in trucks:
            lines = self._prepare_lines(truck,product_id,commision_product_id)
            if lines:            
                bill                    = self._prepare_bill_data(truck)
                bill['invoice_line_ids']=lines
                new_bill                =account_move_obj.create(bill)
                new_bill.invoice_line_ids.filtered(lambda l: l.trip_id != False).mapped('trip_id').write({'bill_id':new_bill.id,}) 
            bill_note = self._prepare_debit_note(truck)               
            if bill_note['invoice_line_ids']:
                refund = account_move_obj.create(bill_note)
    
    def get_third_party_trucks(self):
        ids=self.load_line_ids.search([('load_id','=',self.id),('truck_id.truck_owner','=','type2')])
        trucks=set(ids.mapped('truck_id.id'))
        return trucks
   
    def _prepare_lines(self, truck_id, product_id, commision_product_id):
        product__id = product_id.id
        product_name = product_id.name
        commision_product__id = commision_product_id.id
        commision_product_account_id = (
            commision_product_id.property_account_income_id.id
            or commision_product_id.categ_id.property_account_income_categ_id.id
        )
        commision_product_name = commision_product_id.name
        lst_price = 0
        if self.pricing_type == "distance" and self.batch_type == "long distance":
            lst_price = self.rate_by_distance
        if self.pricing_type == "weight" and self.batch_type == "long distance":
            lst_price = self.rate_by_weight
        if self.batch_type == "local":
            lst_price = self.rate_by_day
        
        analytic_account_id = self.analytic_acc_id
        bill_lines = []
        sequence = 1

        for trip in self.load_line_ids.filtered(
            lambda x: x.state in ('completed', 'invoiced') and not x.bill_id and x.truck_id.id == truck_id.id
        ):
            subcontractor_amount = 0

            # --- Determine if we bill trailer or truck for name/analytic ---
            if trip.bill_trailer:
                trailer = trip.truck_id.trailer_id
                if not trailer or not trailer.is_third_party_trailer:
                    continue  # skip billing
                line_name = f"{product_name} | {trailer.name} | {trip.date}"
                vehicle_analytic_id = trailer.analytic_acc_id.id if trailer.analytic_acc_id else False
            else:
                line_name = f"{product_name} | {trip.truck_id.name} | {trip.date}"
                vehicle_analytic_id = trip.truck_id.analytic_acc_id.id if trip.truck_id.analytic_acc_id else False

            # --- Validate subcontractor billing ---
            if trip.is_subcontractor:
                if not trip.subcontractor_rate_type:
                    raise ValidationError("Please set subcontractor 'Subcontractor Rate Type' !") 
                
                if trip.subcontractor_rate_type == 'rate':
                    if trip.subcontractor_rate == 0.00:
                        raise ValidationError("Subcontractor 'Rate' cannot be 0.00 !")
                    
                    if trip.batch_type == 'local':
                        subcontractor_amount = trip.subcontractor_rate * trip.tons
                    if trip.batch_type == 'long distance':
                        if trip.pricing_type == 'weight':
                            subcontractor_amount = trip.subcontractor_rate * trip.tons
                        if trip.pricing_type == 'distance':
                            capacity = trip.truck_id.capacity + trip.trailer_id.capacity if trip.truck_id.trailer_id else 0
                            subcontractor_amount = capacity * trip.tons * trip.subcontractor_rate
                    
                    
                    # subcontractor_amount = trip.subcontractor_rate * trip.tons
                
                if trip.subcontractor_rate_type == 'fixed':
                    if trip.subcontractor_fixed_amount == 0.00:
                        raise ValidationError("Subcontractor 'Fixed Amount' cannot be 0.00 !")
                    subcontractor_amount = trip.subcontractor_fixed_amount

            # --- Build analytic distribution ---
            analytic_distribution = {}
            if analytic_account_id:
                analytic_distribution[analytic_account_id.id] = 100
            if vehicle_analytic_id:
                analytic_distribution[vehicle_analytic_id] = 100

            bill_lines.append(
                (
                    0, 0, {
                        'trip_bill_line': True,
                        'sequence': sequence,
                        'product_id': product__id,
                        'name': line_name,
                        'analytic_distribution': analytic_distribution,
                        'quantity': 1,
                        'truck_id': trip.truck_id.id,         # always truck
                        'trailer_id': trip.truck_id.trailer_id.id if trip.truck_id.trailer_id else False,  # always truck's trailer
                        'trip_id': trip.id,
                        'price_unit': subcontractor_amount,
                        'partner_id': trip.truck_id.partner_id.id if trip.truck_id.partner_id else False,  # truck's vendor
                    }
                )
            )
            sequence += 1

        return bill_lines

    def _prepare_bill_data(self,truck, move_type='in_invoice'):
        return {
            'move_type': move_type,
            'load_id': self.id,
            'partner_id': truck.partner_id.id,
            'currency_id': self.env.company.currency_id.id,
            'invoice_origin': self.name,
        }
    
    
    # DEDUCTION FUNICTIONS
    
    def _prepare_debit_note(self, truck_id):
        analytic_account_id=self.analytic_acc_id
        refund_lines=self._prepare_other_deductions(truck_id, analytic_account_id)
        refund_data = self._prepare_bill_data(truck_id, 'in_refund')
        refund_data['invoice_line_ids'] = refund_lines
        return refund_data
   
    def _prepare_other_deductions(self,truck_id,analytic_account_id):
        deduction_lines = []
        domain = [('billed','=',False),('amount','<',0.0),('category','!=','invoice'),('truck_id','=',truck_id.id)]
        processed_lines = analytic_account_id.line_ids.search(domain, order='date')
        processed_lines = processed_lines.filtered(
            lambda r: str(analytic_account_id.id) in map(str, (r.move_line_id.expense_id.analytic_distribution or {}).keys())
        )
        for line in processed_lines:            
            date=line.date
            line_product_id = line.product_id
            move_line_id    = line.move_line_id
            name = line.name  if not move_line_id.expense_id else line.name.split(': ')[1] if ': ' in line.name else line.name
            if ' - ' in name:
                name = name.split(' - ')[1]
            if 'Rounding Adjustment' in name:
                name = name.split('Rounding Adjustment')[0]
                
            if move_line_id.expense_id.bill_trailer and truck_id.trailer_id and truck_id.trailer_id.analytic_acc_id:
                vehicle_analytic_id = truck_id.trailer_id.analytic_acc_id.id
            else:
                vehicle_analytic_id = truck_id.analytic_acc_id.id if truck_id.analytic_acc_id else False
                
            deduction_lines.append((0,0,{
                'date'          : date,
                'trip_bill_line': True,
                'product_id'    : line_product_id.id or None,
                'account_id'    : move_line_id.account_id.id,
                'name'          : name,
                'analytic_distribution': {
                        analytic_account_id.id: 100,
                        vehicle_analytic_id: 100 if vehicle_analytic_id else 0,
                },
                'truck_id': truck_id.id,
                'trailer_id': truck_id.trailer_id.id,
                'tax_ids': [(6,0,move_line_id.tax_ids.ids)] or None,
                'quantity': 1.0,
                'price_unit': abs(line.amount)
                }))
        processed_lines.write({'billed': True})
                
        return deduction_lines
    
    
             
             
    #  INVOICE FUNICTIONS             
    def create_invoice(self):
        product_id=self.env.company.transport_product_id
        if not product_id:
            raise ValidationError("Configure Products")
        account_move_obj=self.env['account.move']
        for record in self:
            analytic_account_id=record.analytic_acc_id.id
            origin=record.name
            created_invoice=None
            rate = 0
            if record.pricing_type == "distance" and record.batch_type == "long distance":
                rtae = record.rate_by_distance
            if record.pricing_type == "weight" and record.batch_type == "long distance":
                rate = record.rate_by_weight
            if record.batch_type == "local":
                rate = record.rate_by_day
            
            if (record.load_line_ids and record.load_line_ids.filtered(lambda trip: trip.state=='completed' and not trip.invoice_line_id) ):
                created_invoice=account_move_obj.create({
                    'partner_id': record.customer_id.id,
                    'load_id': record.id,
                    'journal_id': self.env['account.journal'].search([('type', '=', 'sale'),('company_id', '=', record.company_id.id), ('active', '!=', False)], limit=1).id,
                    'invoice_date': fields.Date.today(),
                    'move_type': 'out_invoice',
                    'invoice_origin': origin,
                    'narration': origin,
                    'invoice_line_ids':record._prepare_invoice_lines(product_id,analytic_account_id,rate)})
                
                record._update_trip_lines(created_invoice.invoice_line_ids.filtered(lambda l: l.trip_id != False))
                created_invoice.action_post()
                record.invoice_id=created_invoice.id

    def _update_trip_lines(self,invoice_line_ids):
        for line in invoice_line_ids:
            line.trip_id.write({'invoice_line_id':line.id,'state':'invoiced'})
            # .invoice_line_id=

    def _prepare_invoice_lines(self,product_id,analytic_account_id,rate):
        lines=[]
        for trip in self.load_line_ids.filtered(lambda t: t.state=='completed' and not t.invoice_line_id):
            
            if (trip.bill_trailer and not trip.trailer_id.analytic_acc_id) or (not trip.truck_id.analytic_acc_id and not trip.bill_trailer):
                raise ValidationError("Please set Analytic Account for the Trailers and Trucks!")
            
            name = " ".join([product_id.name,"|",trip.truck_id.name if not trip.bill_trailer else trip.trailer_id.name,"|",str(trip.date)])
            total_trip_income = trip.tons * trip.rate
            truck_trip_income = trip.tons * trip.trip_to_batch_rate
            analytic_distribution = {}
            
            if analytic_account_id:
                truck_income_percent = 0
                if total_trip_income:
                    truck_income_percent = (truck_trip_income / total_trip_income) * 100
                
                analytic_distribution[str(analytic_account_id)] = 100 - truck_income_percent

            if trip.truck_id.analytic_acc_id:
                total_distance = trip.tons
                switch_lines = trip.switch_ids
                
                total_switch_distance = sum(s.distance for s in switch_lines)
                main_truck_distance = total_distance - total_switch_distance
                
                # Calculate truck_income_percent if not already calculated
                truck_income_percent = 0
                if total_trip_income:
                    truck_income_percent = (truck_trip_income / total_trip_income) * 100
                
                if total_distance > 0:
                    # Main truck gets its share of the truck_income_percent
                    main_truck_share = (main_truck_distance / total_distance) * truck_income_percent
                    analytic_distribution[str(
                        trip.truck_id.analytic_acc_id.id if not trip.bill_trailer else trip.trailer_id.analytic_acc_id.id
                    )] = main_truck_share
                    
                    # Each switch truck gets its share of the truck_income_percent
                    for switch in switch_lines:
                        if not switch.truck_id.analytic_acc_id:
                            continue
                        switch_share = (switch.distance / total_distance) * truck_income_percent
                        analytic_distribution[str(switch.truck_id.analytic_acc_id.id)] = switch_share

            
            price_unit = 0
            if trip.batch_type == 'local':
                price_unit = trip.rate
            if trip.batch_type == 'long distance': 
                if trip.pricing_type == "distance":
                    capacity = 0
                    if not trip.bill_trailer:
                        truck_capacity = trip.truck_capacity
                        trailer_capacity = trip.trailer_capacity
                        capacity = truck_capacity + trailer_capacity
                    else:
                        capacity = trip.trailer_capacity
                    price_unit = trip.rate * capacity
                if trip.pricing_type == "weight":
                    price_unit = trip.rate
                
            
            
            
            lines.append((0,0, {
                        'product_id': product_id.id,
                        'name': name,                        
                        'analytic_distribution': analytic_distribution,
                        'truck_id': trip.truck_id.id,
                        'trailer_id': trip.trailer_id.id,
                        'trip_id': trip.id,
                        'quantity': trip.tons,
                        'price_unit': price_unit
            }))
        return lines


class City(models.Model):
    _name = 'city.dispatch'
    _description = 'Cities'
    _inherit = ['mail.thread']

    name = fields.Char(required=True, string="Name")
    code = fields.Char( string='Code')
    company_id = fields.Many2one('res.company',readonly=True, string='Company', default=lambda self: self.env.company)
    state_id = fields.Many2one('res.country.state', string='State')



class Mgs_Batch_Quotation_Line(models.Model):
    _name = "mgs.batch.quotation.line"
    _description = 'Quotation Lines'
    _order="id DESC"
    _inherit = ['mail.thread']
    
    
    #! RFQ INFO FIELDS
    quotation_type = fields.Many2one(string="Quotation Type", comodel_name="mgs.quoation.types", )
    release_order = fields.Char(string="Release Order no(s)", )
    no_of_trucks = fields.Integer(string="No. of Trucks", )
    truck_capacity = fields.Float(string="Capacity",)
    rate = fields.Float(string="Rate")
    origin_id = fields.Many2one(string="Origin", comodel_name="city.dispatch", )
    dest_id = fields.Many2one(string="Destination", comodel_name="city.dispatch", )
    distance = fields.Float(string="Distance", )
    sn = fields.Char(string="S/N", )
    # contract_no = fields.Char(string="Contract #", )
    batch_id = fields.Many2one("load.dispatch")
    currency_id = fields.Many2one('res.currency', "Currency",default=lambda self: self.env.company.currency_id,readonly=True)
    pricing_type = fields.Selection(string="Pricing Type", selection=[('weight', 'By Weight'), ('distance', 'By Distance')], )
    rate_by_distance = fields.Monetary(string="Rate by Distance", )
    rate_by_weight = fields.Monetary(string="Rate by Weight", )
    rate_by_day = fields.Monetary(string="Rate by Day", )
    batch_type = fields.Selection(string="Batch Type", selection=[('local', 'Local'),('long distance', 'Long Distance')])
    # truck_id = fields.Char(string='Truck')
    subtotal = fields.Monetary(string="Subtotal", compute="_compute_subtotal")
    # bill_trailer = fields.Boolean(string="Bill Trailer", help="Check if you want to bill the trailer instead of the truck for this trip.")
    
    def _compute_subtotal(self):
        for rec in self:
            if rec.batch_type == 'local':
                rec.subtotal = rec.rate * rec.distance * rec.no_of_trucks
            
            if rec.batch_type == 'long distance':
                if rec.pricing_type == 'weight':
                    rec.subtotal = rec.rate * rec.distance * rec.no_of_trucks
                
                if rec.pricing_type == 'distance':                    
                    capacity = rec.truck_capacity                    
                    rec.subtotal = rec.rate * rec.distance * capacity * rec.no_of_trucks
            
            if not rec.batch_type:
                rec.subtotal = rec.rate
            
           
            
    
    


