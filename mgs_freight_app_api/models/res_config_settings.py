from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    mgs_app_customer_email_code = fields.Boolean(
        'Email code for app customers', config_parameter='mgs_app.customer_email_code',
        help="Customers of the app company get a one-time code by email when they sign in "
             "(app and customer website). Staff and other companies' portal users are not affected.")
    mgs_app_review_user_id = fields.Many2one(
        'res.users', string='Store review account', config_parameter='mgs_app.review_user_id',
        domain=[('share', '=', True)],
        help="One customer account that signs in without the email code, for Apple and Google app review. "
             "Use a test customer with a strong password, and clear this after the review.")
