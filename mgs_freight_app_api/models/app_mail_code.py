import hashlib
import hmac
import math
import secrets
from datetime import timedelta

from odoo import api, fields, models

CODE_TTL = 600      # a code works for 10 minutes
RESEND_WAIT = 60    # a new code only after 60 seconds


class MgsAppMailCode(models.Model):
    """The current sign-in code of an app customer (one per user, stored hashed).

    Replaces Odoo's hourly email code for customers of the app company:
    a new code each time, valid 10 minutes, usable once."""
    _name = 'mgs.app.mail.code'
    _description = 'Customer app sign-in code'

    user_id = fields.Many2one('res.users', required=True, ondelete='cascade', index=True)
    code_hash = fields.Char(required=True)
    sent_at = fields.Datetime(required=True)
    expires_at = fields.Datetime(required=True)

    @api.model
    def _new_code(self):
        return f'{secrets.randbelow(10 ** 6):06d}'

    @api.model
    def _hash(self, user, code):
        key = self.env['ir.config_parameter'].sudo().get_param('database.secret') or ''
        return hmac.new(key.encode(), f'{user.id}:{code}'.encode(), hashlib.sha256).hexdigest()

    @api.model
    def _current(self, user):
        return self.sudo().search([('user_id', '=', user.id)], limit=1)

    @api.model
    def _seconds_until_resend(self, user):
        rec = self._current(user)
        if not rec:
            return 0
        left = (rec.sent_at + timedelta(seconds=RESEND_WAIT) - fields.Datetime.now()).total_seconds()
        return max(0, math.ceil(left))

    @api.model
    def _timing(self, user):
        rec = self._current(user)
        if not rec:
            return {}
        now = fields.Datetime.now()
        return {
            'resend_after': self._seconds_until_resend(user),
            'expires_in': max(0, math.ceil((rec.expires_at - now).total_seconds())),
        }

    @api.model
    def _issue(self, user):
        """A new code for the user; any earlier code stops working."""
        code = self._new_code()
        now = fields.Datetime.now()
        self.sudo().search([('user_id', '=', user.id)]).unlink()
        self.sudo().create({
            'user_id': user.id,
            'code_hash': self._hash(user, code),
            'sent_at': now,
            'expires_at': now + timedelta(seconds=CODE_TTL),
        })
        return code

    @api.model
    def _consume(self, user, token):
        """'ok' (code used up), 'wrong' or 'expired' (no valid code: expired or already used)."""
        rec = self._current(user)
        if not rec:
            return 'expired'
        code = str(token or '').strip().zfill(6)
        if not hmac.compare_digest(rec.code_hash, self._hash(user, code)):
            return 'wrong'
        expired = rec.expires_at < fields.Datetime.now()
        rec.unlink()
        return 'expired' if expired else 'ok'

    @api.autovacuum
    def _gc_old_codes(self):
        self.sudo().search([('expires_at', '<', fields.Datetime.now() - timedelta(days=1))]).unlink()
