from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    app_notify_receipt = fields.Boolean('App: receipt updates', default=True)
    app_notify_delivery = fields.Boolean('App: delivery updates', default=True)
    app_notify_announcement = fields.Boolean('App: announcements', default=True)
