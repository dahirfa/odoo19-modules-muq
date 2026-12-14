# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.exceptions import ValidationError, UserError
from dateutil.relativedelta import relativedelta

import logging
_logger = logging.getLogger(__name__)



class Mgs_Quotation_Types(models.Model):
    _name = 'mgs.quoation.types'
    _description = 'Quotation Types'
    _order="id ASC"
    _inherit = ['mail.thread']
    
    name = fields.Char(string="Quotation Type", tracking=True, required=True)
    

    def unlink(self):
        for record in self:
            if not self.env.user.has_group('mgs_transportation_trojan.group_dispatching_manager'):
                raise UserError("You are not allowed to the delete transportation records.")
        return super(Mgs_Quotation_Types, self).unlink()

