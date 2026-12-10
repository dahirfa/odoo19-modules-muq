from odoo import api, fields, models


class MgsAppDevice(models.Model):
    _name = 'mgs.app.device'
    _description = 'Customer App Device'
    _order = 'last_seen desc, id desc'

    user_id = fields.Many2one('res.users', required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(related='user_id.partner_id', store=True)
    token = fields.Char('Push Token', required=True, index=True)
    platform = fields.Selection([('android', 'Android'), ('ios', 'iOS')])
    device_name = fields.Char()
    app_version = fields.Char()
    last_seen = fields.Datetime(default=fields.Datetime.now)
    active = fields.Boolean(default=True)

    _token_unique = models.Constraint('UNIQUE(token)', 'This push token is already registered.')

    @api.model
    def _app_register(self, user, token, platform=None, device_name=None, app_version=None):
        """Attach a push token to a user. A token moves to the latest user that signs in on that phone."""
        device = self.sudo().with_context(active_test=False).search([('token', '=', token)], limit=1)
        vals = {
            'user_id': user.id,
            'platform': platform if platform in ('android', 'ios') else False,
            'device_name': (device_name or '')[:128],
            'app_version': (app_version or '')[:32],
            'last_seen': fields.Datetime.now(),
            'active': True,
        }
        if device:
            device.write(vals)
        else:
            device = self.sudo().create(dict(vals, token=token))
        return device
