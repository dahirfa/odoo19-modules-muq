from odoo import api, fields, models
from odoo.http import request

EMAIL_CODE_PARAM = 'mgs_app.customer_email_code'


class ResUsers(models.Model):
    _inherit = 'res.users'

    app_notify_receipt = fields.Boolean('App: receipt updates', default=True)
    app_notify_delivery = fields.Boolean('App: delivery updates', default=True)
    app_notify_announcement = fields.Boolean('App: announcements', default=True)

    # ------------------------------------------------------------------
    # Email code for the app company's customers only
    # ------------------------------------------------------------------
    def _mfa_type(self):
        """Odoo's own policy is "employees" or "all users". This adds a third case:
        portal users who are customers of the app company get the email code,
        while staff and other companies' portal users are unchanged."""
        r = super()._mfa_type()
        if r is not None:
            return r
        if self._app_email_code_required():
            return 'totp_mail'

    def _app_email_code_required(self):
        self.ensure_one()
        # Runs during sign-in, before anyone is signed in: read with sudo
        user = self.sudo()
        if not user.share or not user.env['ir.config_parameter'].get_param(EMAIL_CODE_PARAM):
            return False
        return user._is_app_company_customer()

    def _is_app_company_customer(self):
        """A customer of the app company: the contact belongs to that company, or the
        customer has freight receipts there."""
        self.ensure_one()
        company = self.env['mgs.app.api'].sudo()._app_company()
        commercial = self.sudo().partner_id.commercial_partner_id
        if commercial.company_id == company:
            return True
        return bool(self.env['freight.receipts'].sudo().search_count([
            ('company_id', '=', company.id), ('customer_id', 'child_of', commercial.id)], limit=1))

    def _notify_security_new_connection(self, auth_info):
        # The app's sign-in already emails a code; skip the extra "new device" email there.
        if request and request.httprequest.path.startswith('/api/app/'):
            return
        return super()._notify_security_new_connection(auth_info)
