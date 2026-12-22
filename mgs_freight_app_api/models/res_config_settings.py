from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    mgs_app_customer_email_code = fields.Boolean(
        'Email code for app customers', config_parameter='mgs_app.customer_email_code',
        help="Customers of the app company get a one-time code by email when they sign in "
             "(app and customer website). Staff and other companies' portal users are not affected.")
