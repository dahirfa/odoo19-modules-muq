from odoo import fields, models


class MgsAppBranch(models.Model):
    _name = 'mgs.app.branch'
    _description = 'Customer App Branch Contact'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    phone = fields.Char()
    whatsapp = fields.Char('WhatsApp number', help='International format, e.g. +252610000000')
    address = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
