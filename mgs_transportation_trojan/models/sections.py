# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import ValidationError, UserError
from dateutil.relativedelta import relativedelta

import logging
_logger = logging.getLogger(__name__)



class Mgs_Sections(models.Model):
    _name = 'mgs.transportation.trojan.sections'
    _description = 'Sections'
    _order="id DESC"
    _inherit = ['mail.thread']
    
    name = fields.Char(string="Sections", tracking=True, required=True)
    
    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(Mgs_Sections, self).unlink()
    
    
    
class Mgs_Sub_Sections(models.Model):
    _name = 'mgs.transportation.trojan.sub.sections'
    _description = 'Sections'
    _order="id DESC"
    _inherit = ['mail.thread']  


    name = fields.Char(string="Sub Section", tracking=True, required=True)
    section_id = fields.Many2one(string="Section", comodel_name="mgs.transportation.trojan.sections", required=True, tracking=True)

    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(Mgs_Sub_Sections, self).unlink()

    
    
    
