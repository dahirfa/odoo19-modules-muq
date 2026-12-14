# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import ValidationError, UserError
from dateutil.relativedelta import relativedelta
import logging
_logger = logging.getLogger(__name__)


class truck(models.Model):
    _name = 'truck.dispatch'
    _description = 'Trucks'
    _inherit = ['mail.thread']

    @api.onchange('vendor_pays_for_expenses')
    def onchange_vendor_pays_for_expenses(self):
        if self.truck_owner != 'type1':
            if self.vendor_pays_for_expenses:
                self.commission=0.05
            else:
                self.commission=0.1
            
    @api.onchange('truck_owner')
    def onchange_truck_owner(self):
        if self.truck_owner != 'type2':
            self.commission = 0
        else:
            self.commission = 0.1
    
    active = fields.Boolean(default=True)

    company_id = fields.Many2one('res.company',string='Company', default=lambda self: self.env.company)
    name = fields.Char(string='Unit No.',tracking=True)
    eld = fields.Char(string='Eld-ID No.')
    make_id = fields.Many2one('make.dispatch', string='Make')
    plate = fields.Char(string='Plate No.',tracking=True)
    trailer_id = fields.Many2one('trailer.dispatch', string='Trailer',tracking=True)
    type_id = fields.Many2one('truck_type.dispatch', string='Type',tracking=True)
    trucking_no = fields.Char(string='Trucking No.',tracking=True)
    country = fields.Char(string='Country')
    state = fields.Char(string='State')
    vin = fields.Char(string='Vin No.')
    driver_id = fields.Many2one('res.partner', domain="[('employee_ids.is_driver', '=', True), ('employee_ids.driver_role', '=', 'driver')]", readonly=False, tracking=True, string='Driver')
    assistant_id = fields.Many2one('res.partner', domain="[('employee_ids.is_driver', '=', True), ('employee_ids.driver_role', '=', 'assistant')]", readonly=False, tracking=True, string='Assistant')
    ifta_id = fields.Many2one('ifta.dispatch', string='IFTA group')
    # tag_id  = fields.Many2one('account.analytic.tag',string='Tag')
    truck_owner = fields.Selection([ ('type1', 'Company Truck'),('type2', "Third Party Truck"),],'Truck Owner', default='type1',tracking=True)
    partner_id = fields.Many2one('res.partner', string='Vendor',tracking=True)
    commission = fields.Float(string='Commission', tracking=True)
    vendor_pays_for_expenses = fields.Boolean('Vendor Pays For Expenses',tracking=True)
    rpm_loaded = fields.Float(string='Rate/Mile (Loaded)')
    rpm_empty = fields.Float(string='Rate/Mile (Empty)')
    rph = fields.Char(string='Rate/Hour')
    Weight = fields.Char(string='Weight (Lbs)')
    is_working = fields.Boolean('Still Working',default=True,tracking=True)
    note = fields.Text('Note')
    ref     = fields.Char(string='REF', compute="_compute_ref", store=True)
    capacity = fields.Float(string="Capacity", tracking=True)
    analytic_acc_id = fields.Many2one('account.analytic.account', string='Analytic Account',tracking=True,copy=False)

        
    
    @api.model_create_multi
    def create(self, vals_list):
        result = super(truck, self).create(vals_list)
        if not self.env.company.transport_analytic_plan_id:
            raise ValidationError("Please Setup Analytic Plan in the Configuration!")
        
        for rec in result:
            analytic_id = self.env['account.analytic.account'].create({
                "name":rec.name,
                "plan_id":self.env.company.transport_analytic_plan_id.id
            })
            
            rec.analytic_acc_id = analytic_id.id
        
        return result        

    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(truck, self).unlink()
    
class Trailer(models.Model):
    _name = 'trailer.dispatch'
    _description = 'Trailers'
    _inherit = ['mail.thread']

    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    name = fields.Char(string='Unit No.')
    trucking_no = fields.Char(string='Trucking No.')
    make_id = fields.Many2one('make.dispatch', string='Make')
    plate = fields.Char(string='Plate No.')
    vin = fields.Char(string='Vin No.')
    country = fields.Char(string='Country')
    state = fields.Char(string='State')
    type_id = fields.Many2one('trailer_type.dispatch', string='Type')
    equipment = fields.Char(string='Equipment')
    weight = fields.Char(string='Weight (Lbs)')
    is_working = fields.Boolean('Still Working')
    is_third_party_trailer = fields.Boolean('Is a Third Party Trailer')
    note = fields.Text('Note')
    capacity = fields.Float(string="Capacity", tracking=True)
    analytic_acc_id = fields.Many2one('account.analytic.account', string='Analytic Account',tracking=True,copy=False)

        
    
    @api.model_create_multi
    def create(self, vals_list):
        result = super().create(vals_list)
        if not self.env.company.transport_analytic_plan_id:
            raise ValidationError("Please Setup Analytic Plan in the Configuration!")
        
        for rec in result:
            analytic_id = self.env['account.analytic.account'].create({
                "name":rec.name,
                "plan_id":self.env.company.transport_analytic_plan_id.id
            })
            
            rec.analytic_acc_id = analytic_id.id
        
        return result        


    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(Trailer, self).unlink()


class Driver(models.Model):
    _inherit = "res.partner"
    is_driver = fields.Boolean(string='Driver', help="Check this box if this contact is a Driver.")
    is_consignee = fields.Boolean(string='Is Consignee', help="Check this box if this contact is a Consignee.")


class Mgs_Employee_Extension(models.Model):
    _inherit = "hr.employee"
    is_driver = fields.Boolean(string='Driver', help="Check this box if this contact is a Driver.")
    driver_role = fields.Selection([('driver', 'Driver'), ('assistant', 'Assistant')], string="Driver Role")
    



class Make(models.Model):
    _name = 'make.dispatch'
    _description = 'Makers'
    _inherit = ['mail.thread']

    company_id = fields.Many2one('res.company', readonly=True,string='Company', default=lambda self: self.env.company)
    name = fields.Char(required=True, string="Maker ")
    code = fields.Char( string='Code')


    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(Make, self).unlink()

class TurckType(models.Model):
    _name = 'truck_type.dispatch'
    _description = 'Truck Type'
    _inherit = ['mail.thread']

    name = fields.Char(required=True, string="Type")
    code = fields.Char( string='Code')
    company_id = fields.Many2one('res.company', readonly=True,string='Company', default=lambda self: self.env.company)

    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(TurckType, self).unlink()


class TrailerType(models.Model):
    _name = 'trailer_type.dispatch'
    _description = 'Trailer Type'
    _inherit = ['mail.thread']

    name = fields.Char(required=True, string="Type")
    code = fields.Char( string='Code')
    company_id = fields.Many2one('res.company',readonly=True, string='Company', default=lambda self: self.env.company)

    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(TrailerType, self).unlink()

class IFTA(models.Model):
    _name = 'ifta.dispatch'
    _description = 'IFTA Group'
    _inherit = ['mail.thread']

    name = fields.Char(required=True, string="Group Name")
    code = fields.Char( string='Code')
    company_id = fields.Many2one('res.company', readonly=True, string='Company', default=lambda self: self.env.company)

    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(IFTA, self).unlink()

