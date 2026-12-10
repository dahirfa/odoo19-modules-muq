from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

MANAGER_GROUP = 'mgs_freight_app_api.group_app_manager'


class MgsAppAnnouncement(models.Model):
    _name = 'mgs.app.announcement'
    _description = 'Customer App Announcement'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Title', required=True, tracking=True)
    body = fields.Text('Message', required=True)
    audience = fields.Selection(
        [('all', 'All customers'), ('selected', 'Selected customers')],
        required=True, default='all', tracking=True)
    partner_ids = fields.Many2many('res.partner', string='Customers')
    scheduled_at = fields.Datetime('Send at', tracking=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('scheduled', 'Scheduled'), ('sent', 'Sent'), ('cancel', 'Cancelled')],
        default='draft', required=True, tracking=True)
    sent_at = fields.Datetime(readonly=True)
    recipient_count = fields.Integer(compute='_compute_recipient_count')
    notification_ids = fields.One2many('mgs.app.notification', 'announcement_id')
    sent_count = fields.Integer(compute='_compute_sent_count')

    def _recipient_users(self):
        self.ensure_one()
        Users = self.env['res.users'].sudo()
        if self.audience == 'all':
            return Users.search([('share', '=', True)])
        return self.env['mgs.app.notification']._customer_users(self.partner_ids)

    @api.depends('audience', 'partner_ids')
    def _compute_recipient_count(self):
        for rec in self:
            rec.recipient_count = len(rec._recipient_users())

    def _compute_sent_count(self):
        data = dict(self.env['mgs.app.notification'].sudo()._read_group(
            [('announcement_id', 'in', self.ids)], ['announcement_id'], ['__count']))
        for rec in self:
            rec.sent_count = data.get(rec, 0)

    def _check_manager(self):
        if not self.env.su and not self.env.user.has_group(MANAGER_GROUP):
            raise AccessError(_('Only Customer App administrators can send, schedule or cancel announcements.'))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('state', 'draft') != 'draft' or vals.get('sent_at') for vals in vals_list):
            self._check_manager()
        return super().create(vals_list)

    def write(self, vals):
        if 'state' in vals or 'sent_at' in vals:
            self._check_manager()
        return super().write(vals)

    def action_send_now(self):
        self._check_manager()
        for rec in self:
            if rec.state not in ('draft', 'scheduled'):
                raise UserError(_('Only draft or scheduled announcements can be sent.'))
            rec._send()

    def action_schedule(self):
        self._check_manager()
        for rec in self:
            if not rec.scheduled_at:
                raise UserError(_('Set the date and time to send first.'))
            if rec.scheduled_at <= fields.Datetime.now():
                raise UserError(_('The send time must be in the future.'))
            rec.state = 'scheduled'

    def action_cancel(self):
        self._check_manager()
        self.filtered(lambda r: r.state in ('draft', 'scheduled')).write({'state': 'cancel'})

    def action_reset_draft(self):
        self._check_manager()
        self.filtered(lambda r: r.state == 'cancel').write({'state': 'draft'})

    def _send(self):
        self.ensure_one()
        users = self._recipient_users()
        if not users:
            raise UserError(_('This announcement has no recipients.'))
        self.env['mgs.app.notification']._notify_users(
            users, 'announcement', self.name, self.body, announcement=self)
        self.write({'state': 'sent', 'sent_at': fields.Datetime.now()})

    @api.model
    def _cron_send_scheduled(self):
        due = self.search([('state', '=', 'scheduled'), ('scheduled_at', '<=', fields.Datetime.now())])
        for rec in due:
            rec._send()
            self.env.cr.commit()
