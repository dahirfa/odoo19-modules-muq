from datetime import timedelta

import babel.dates

from odoo import api, fields, models, _
from odoo.exceptions import AccessDenied
from odoo.http import request
from odoo.tools.misc import babel_locale_parse

from .app_mail_code import CODE_TTL, RESEND_WAIT

EMAIL_CODE_PARAM = 'mgs_app.customer_email_code'
REVIEW_USER_PARAM = 'mgs_app.review_user_id'


class AppCodeWait(AccessDenied):
    """A code was sent less than a minute ago."""
    def __init__(self, message, seconds):
        super().__init__(message)
        self.seconds = seconds


class AppCodeExpired(AccessDenied):
    """No valid code: it expired or was already used."""


class AppCodeLimit(AccessDenied):
    """Too many wrong codes (Odoo's limit)."""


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
        ICP = user.env['ir.config_parameter']
        if not user.share or not ICP.get_param(EMAIL_CODE_PARAM):
            return False
        # The account given to Apple and Google reviewers signs in without the code
        if str(user.id) == (ICP.get_param(REVIEW_USER_PARAM) or ''):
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

    # ------------------------------------------------------------------
    # Their code: new each time, 10 minutes, once, 60 s between sends
    # ------------------------------------------------------------------
    def _send_totp_mail_code(self):
        self.ensure_one()
        if not self._app_email_code_required():
            return super()._send_totp_mail_code()
        Codes = self.env['mgs.app.mail.code'].sudo()
        wait = Codes._seconds_until_resend(self)
        if wait:
            raise AppCodeWait(_("A code was sent less than a minute ago. Use that code, or ask for a new one "
                                "in %s seconds.", wait), wait)
        # Saved before sending: callers use a savepoint, so a failed send keeps the previous code
        code = Codes._issue(self)
        return super(ResUsers, self.with_context(mgs_app_mail_code=code))._send_totp_mail_code()

    def _get_totp_mail_code(self):
        code = self.env.context.get('mgs_app_mail_code')
        if code and self._app_email_code_required():
            lang = babel_locale_parse(self.env.context.get('lang') or self.lang)
            return code, babel.dates.format_timedelta(timedelta(seconds=CODE_TTL), locale=lang)
        return super()._get_totp_mail_code()

    def _check_credentials(self, credentials, env):
        if credentials.get('type') != 'totp_mail' or not self._app_email_code_required():
            return super()._check_credentials(credentials, env)
        try:
            self._totp_rate_limit('code_check')
        except AccessDenied as e:
            raise AppCodeLimit(str(e))
        status = self.env['mgs.app.mail.code'].sudo()._consume(self.sudo(), credentials.get('token'))
        if status == 'expired':
            raise AppCodeExpired(_("This code has expired or was already used. Ask for a new code."))
        if status != 'ok':
            raise AccessDenied(_("That code is not correct. Please check the latest email and try again."))
        self._totp_rate_limit_purge('code_check')
        self._totp_rate_limit_purge('send_email')
        return {'uid': self.env.user.id, 'auth_method': 'totp_mail', 'mfa': 'default'}

    def _app_code_timing(self, fresh=False):
        """Seconds until a new code may be sent, and until the code expires.
        fresh: a code was sent just now (full times, not rounded down by stored seconds)."""
        self.ensure_one()
        if not self._app_email_code_required():
            return {}
        if fresh:
            return {'resend_after': RESEND_WAIT, 'expires_in': CODE_TTL}
        return self.env['mgs.app.mail.code'].sudo()._timing(self)

    def _notify_security_new_connection(self, auth_info):
        # The app's sign-in already emails a code; skip the extra "new device" email there.
        if request and request.httprequest.path.startswith('/api/app/'):
            return
        return super()._notify_security_new_connection(auth_info)
