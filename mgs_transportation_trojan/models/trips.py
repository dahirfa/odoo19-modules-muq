# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import ValidationError, UserError
from dateutil.relativedelta import relativedelta


class LoadLines(models.Model):
    _name = 'load.line.dispatch'
    _description = 'Waybills'
    _inherit = ['mail.thread']



    name = fields.Char(string='No.',tracking=True, copy=False)
    company_id = fields.Many2one('res.company',readonly=True, string='Company', default=lambda self: self.env.company,tracking=True)
    load_id = fields.Many2one('load.dispatch', string='Batch',tracking=True)
    pickup_state = fields.Many2one('res.country.state', related='consignee_id.state_id', string='Consignee State', tracking=True,  store=True)
    pickup_city = fields.Many2one('city.dispatch', string='Consignee City', required=True,tracking=True)
    pickup_address = fields.Char(string='Consignee address', required=True,tracking=True)
    pickup_address2 = fields.Char(string='Consignee address 2',tracking=True)
    consignee_id = fields.Many2one(comodel_name="res.partner", domain=[('is_consignee','=', True)], string='Consignee',tracking=True)
    consignee_phone = fields.Char(string='Consignee Phone', related='consignee_id.phone', tracking=True)
    truck_id = fields.Many2one('truck.dispatch', string='Truck',tracking=True)
    driver_id = fields.Many2one('res.partner', string='Driver',tracking=True)
    trailer_id = fields.Many2one('trailer.dispatch', string='Trailer',tracking=True)
    notes_for_pickup = fields.Text(string='Consignee Notes',tracking=True)
    pickup_master_Note = fields.Text(string='Consignee Master Notes',tracking=True)
    pickup_start_time = fields.Datetime(string='Start Time',tracking=True)
    pickup_end_time = fields.Datetime(string='End Time',tracking=True)

    tons = fields.Float(string='Weight/Distance/Days',tracking=True)
    currency_id = fields.Many2one('res.currency', "Currency",related='load_id.currency_id',readonly=True)
    vendor_id = fields.Many2one('res.partner', "Sub-contractor",related='truck_id.partner_id',readonly=True,store=True)
    partner_id = fields.Many2one('res.partner', "Customer",related='load_id.customer_id',readonly=True,store=True)
    amount_total=fields.Float(string='Total',compute='compute_amount_total',store=True, digits=(16, 7),readonly=False)
    amount_commission=fields.Float(string='Total Commission',compute='compute_amount_total',store=True, digits=(16, 7))
    rate = fields.Float(string='Rate',compute='_get_rate',readonly=True,store=True,tracking=True, digits=(16, 7))
    date = fields.Date(tracking=True,default=fields.Date.today(), copy=False)
    
    bill_id = fields.Many2one('account.move',domain=['move_type','=','in_invoice'],string='Bill', copy=False,tracking=True)
    invoice_line_id= fields.Many2one('account.move.line',domain=['move_id.move_type','=','out_invoice'],string='Invoice Line', copy=False)


    delivery_state = fields.Many2one('res.country.state', string='D-State', required=True,tracking=True)
    delivery_city = fields.Many2one('city.dispatch', string='D-City', required=True,tracking=True)
    delivery_address = fields.Char(string='Delivery address', required=True,tracking=True)
    delivery_address2 = fields.Char(string='Delivery address 2',tracking=True)
    delivery_contact_Name = fields.Char(string='Contact Name(Delivery)',tracking=True)
    delivery_contact_Phone = fields.Char(string='Contact Phone(Delivery)',tracking=True)
    notes_for_delivery = fields.Text(string='Delivery Notes',tracking=True)
    delivery_master_Note = fields.Text(string='Delivery Master Notes',tracking=True)
    delivery_start_time = fields.Datetime(string='D Start Time',tracking=True)
    delivery_end_time = fields.Datetime(string='D End Time',tracking=True)
    document_type = fields.Selection(string="Document Type", selection=[("Waybill", "Waybill"), ("ATL", "ATL")], tracking=True, store=True)
    waybill = fields.Char(string="Waybill", tracking=True)
    atl = fields.Char(string="ATL", tracking=True)
    is_subcontractor = fields.Boolean(string="Subcontractor?", default=False)
    subcontractor_rate_type = fields.Selection(string="Subcontractor Rate Type", selection=[("fixed", "Fixed Amount"), ("rate", "Rate")], help="Choose 'Fixed Amount' if the subcontractor rate is Fixed. Choose 'Rate' if the subcontractor rate is being calculated from the Weight/Distance")
    subcontractor_fixed_amount = fields.Float(string="Fixed Amount")
    subcontractor_rate = fields.Float(string="Subcontractor Rate")
    dispatched_time = fields.Datetime(string='Transported On',tracking=True)
    loaded_on_time = fields.Datetime(string='Loaded On',tracking=True)
    
    arrived_on_time = fields.Datetime(string='Arrived On',tracking=True)
    finished_on_time = fields.Datetime(string='Offloaded On',tracking=True)
    trip_to_batch_rate = fields.Float(string="Trip Rate", digits=(16, 7), tracking=True)

    analytic_line_ids = fields.Many2many('account.analytic.line', compute='get_analytic_line_ids')
    service_order = fields.Char(string="Service Order", tracking=True)

    state = fields.Selection([('new', 'New'),
                                ('dispatched','Transported'),
                                ('loaded','Loaded'),
                                ('on_road', 'On Road'),
                                ('arrived','Arrived'), 
                                ('cancel', 'Canceled'), 
                                ('finished', 'Offloaded'),
                                ('completed', 'Completed'),
                                ('invoiced', 'Invoiced'),
                            ], string='Status', readonly=True, default='new',tracking=True)
    bill_trailer = fields.Boolean(string="Bill Trailer?", default=False)
    
    
    switch_ids = fields.One2many("load.line.dispatch.switch", "load_line_dispatch_id", string="Switch Lines", readonly=True)
    is_transportation_manager = fields.Boolean(string="Is Transportation Manager?", default=False, compute="_get_user_group")
    is_switch = fields.Boolean(string="Switch?", default=False)
    
    pricing_type = fields.Selection(string="Pricing Type", selection=[('weight', 'By Weight'), ('distance', 'By Distance')], )
    rate_by_distance = fields.Float(string="Rate by Distance", digits=(16, 7))
    rate_by_weight = fields.Float(string="Rate by Weight", digits=(16, 7))
    rate_by_day = fields.Float(string="Rate by Day", digits=(16, 7))
    batch_type = fields.Selection(string="Batch Type", selection=[('local', 'Local'),('long distance', 'Long Distance')])
    
    truck_capacity = fields.Float(
        string="Truck Capacity",
        tracking=True,
    )

    trailer_capacity = fields.Float(
        string="Trailer Capacity",
        tracking=True,
    )
    lti_no = fields.Char(string="LTI No", tracking=True)
    @api.onchange('truck_id')
    def _onchange_truck_id(self):
        if self.truck_id:
            self.truck_capacity = self.truck_id.capacity
        else:
            self.truck_capacity = 0.0


    @api.onchange('trailer_id')
    def _onchange_trailer_id(self):
        if self.trailer_id:
            self.trailer_capacity = self.trailer_id.capacity
        else:
            self.trailer_capacity = 0.0
    
    def _get_user_group(self):
        self.ensure_one()
        self.is_transportation_manager = self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager')
    
    
    def get_analytic_line_ids(self):
        # try:
        for r in self:
            result = self.analytic_line_ids.search([('account_id.id','=',r.load_id.analytic_acc_id.id),('amount','<',0.0),('category','!=','invoice'),('truck_id.id','=',r.truck_id.id)],order='date')
            r.analytic_line_ids = [(6,0,result.ids)]
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code('load.dispatch.line') or 'New'
        result = super(LoadLines, self).create(vals_list)
        return result
    def name_get(self):
        result = []
        for record in self:
            name = record.name
            if record.truck_id:
                name = "".join((record.truck_id.name,'|',record.name))
            result.append((record.id, name))
        return result
    
    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(LoadLines, self).unlink()
    
    
    @api.onchange('truck_id')
    def _get_check_if_truck_is_subcontractor(self):
        for rec in self:
            if rec.truck_id and rec.truck_id.truck_owner == 'type2':
                rec.is_subcontractor = True
            else:
                rec.is_subcontractor = False
    
    @api.depends('rate_by_day', 'rate_by_distance', 'rate_by_weight')
    def _get_rate(self):
        for rec in self:            
            if rec.batch_type == "long distance":
                if rec.pricing_type == "distance":
                    rec.rate = rec.rate_by_distance
                else:
                    rec.rate = rec.rate_by_weight
            
            if rec.batch_type == "local":
                rec.rate = rec.rate_by_day            
            
    
    @api.depends('rate', 'tons', 'batch_type', 'pricing_type', 'bill_trailer', 'truck_id', 'trailer_id','trailer_capacity', 'truck_capacity')
    def compute_amount_total(self):
        for r in self:
            rate = r.rate
            if r.batch_type == 'local':
                r.amount_total = rate * r.tons
                
            if r.batch_type == 'long distance':                 
                if r.pricing_type == "weight":
                    r.amount_total = rate * r.tons
                                    
                if r.pricing_type == "distance":              
                    capacity = 0
                    if not r.bill_trailer:
                        truck_capacity = r.truck_capacity
                        trailer_capacity = r.trailer_capacity
                        capacity = truck_capacity + trailer_capacity
                    else:
                        capacity = r.trailer_capacity
                                            
                    r.amount_total = rate * r.tons * capacity           
            
    def dispatch_trip(self):
        # return self.write({'state': 'dispatched','dispatched_time':fields.datetime.now()})
        return self.write({'state': 'dispatched'})

    def mark_as_loaded(self):
        # return self.write({'state': 'loaded','loaded_on_time':fields.datetime.now()})
        return self.write({'state': 'loaded'})

    def mark_as_arrived(self):
        # return self.write({'state': 'arrived','arrived_on_time':fields.datetime.now()})
        return self.write({'state': 'arrived'})
    
    def start_trip(self):
        return self.write({'state': 'on_road'})

    def mark_as_finished(self):
        # return self.write({'state': 'finished','finished_on_time':fields.datetime.now()})
        return self.write({'state': 'finished'})

    def cancel_load(self):
        return self.write({'state': 'cancel'})
    def complete_load(self):
        return self.write({'state': 'completed'})
    def reset_to_new(self):
        return self.write({'state': 'new'})

    @api.onchange('truck_id')
    def onchange_driver(self):
        for r in self:
            r.driver_id = r.truck_id.driver_id
            r.trailer_id = r.truck_id.trailer_id


    def action_open_switch_wizard(self):
        """Open the Switch Wizard"""
        return {
            'name': 'Switch Trip',
            'type': 'ir.actions.act_window',
            'res_model': 'trips.switch.wizard',
            'view_mode': 'form',
            'target': 'new',            
        }


class LoadLineDispatchSwitch(models.Model):
    _name = "load.line.dispatch.switch"
    _description = "Load Line Dispatch Switch"

    load_line_dispatch_id = fields.Many2one("load.line.dispatch", string="Trip", ondelete="cascade")
    truck_id = fields.Many2one("truck.dispatch", string="Truck", required=True)
    distance = fields.Float(string="Weight/Distance/Days")







