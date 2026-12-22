import logging
from datetime import timedelta

from odoo import api, fields, models, modules, SUPERUSER_ID, _

from . import fcm

_logger = logging.getLogger(__name__)

KINDS = [
    ('receipt', 'Receipt'),
    ('delivery', 'Delivery'),
    ('announcement', 'Announcement'),
    ('account', 'Account & security'),
]
TARGET_TYPES = {'freight.receipts': 'receipt', 'freight.delivery': 'delivery'}
# kind -> res.users preference field; kinds not listed here are always sent
PREF_FIELDS = {
    'receipt': 'app_notify_receipt',
    'delivery': 'app_notify_delivery',
    'announcement': 'app_notify_announcement',
}


class MgsAppNotification(models.Model):
    _name = 'mgs.app.notification'
    _description = 'Customer App Notification'
    _order = 'id desc'

    user_id = fields.Many2one('res.users', required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(related='user_id.partner_id', store=True)
    kind = fields.Selection(KINDS, required=True, default='account', index=True)
    title = fields.Char(required=True)
    body = fields.Text()
    res_model = fields.Char()
    res_id = fields.Integer()
    announcement_id = fields.Many2one('mgs.app.announcement', ondelete='set null', index=True)
    is_read = fields.Boolean(default=False, index=True)
    push_sent = fields.Boolean(readonly=True)

    # ------------------------------------------------------------------
    # Recipients
    # ------------------------------------------------------------------
    @api.model
    def _customer_users(self, partners):
        """Portal users belonging to the given customers (company or contacts)."""
        commercial = partners.commercial_partner_id
        if not commercial:
            return self.env['res.users']
        return self.env['res.users'].sudo().search([
            ('share', '=', True),
            ('partner_id', 'child_of', commercial.ids),
        ])

    # ------------------------------------------------------------------
    # Creation + push
    # ------------------------------------------------------------------
    @api.model
    def _notify_users(self, users, kind, title, body='', res_model=False, res_id=False, announcement=False):
        """Create one in-app notification per user and queue push messages."""
        if not users or self.env.context.get('mgs_app_no_notify'):
            return self.browse()
        vals_list = [{
            'user_id': user.id,
            'kind': kind,
            'title': title,
            'body': body,
            'res_model': res_model,
            'res_id': res_id or 0,
            'announcement_id': announcement.id if announcement else False,
        } for user in users]
        notifications = self.sudo().create(vals_list)
        notifications._queue_push()
        return notifications

    @api.model
    def _notify_customers(self, partners, kind, title, body='', res_model=False, res_id=False):
        return self._notify_users(self._customer_users(partners), kind, title, body, res_model, res_id)

    def _queue_push(self):
        """Prepare push payloads now, send them after the transaction commits."""
        service_account = self.env['ir.config_parameter'].sudo().get_param('mgs_app.fcm_service_account')
        if not service_account:
            return
        messages = []
        for notif in self:
            pref = PREF_FIELDS.get(notif.kind)
            if pref and not notif.user_id[pref]:
                continue
            devices = self.env['mgs.app.device'].sudo().search([('user_id', '=', notif.user_id.id)])
            for device in devices:
                messages.append({
                    'token': device.token,
                    'title': notif.title,
                    'body': notif.body or '',
                    'data': {
                        'notification_id': notif.id,
                        'kind': notif.kind,
                        'res_model': notif.res_model or '',
                        'res_id': notif.res_id or 0,
                    },
                })
        if not messages:
            return
        notif_ids = self.ids
        dbname = self.env.cr.dbname
        registry = self.env.registry

        @self.env.cr.postcommit.add
        def _send():
            invalid = fcm.send_messages(service_account, messages)
            try:
                with registry.cursor() as cr:
                    env = api.Environment(cr, SUPERUSER_ID, {})
                    env['mgs.app.notification'].browse(notif_ids).exists().write({'push_sent': True})
                    if invalid:
                        env['mgs.app.device'].search([('token', 'in', invalid)]).write({'active': False})
            except Exception:
                _logger.exception('FCM: could not update push state on %s', dbname)

    # ------------------------------------------------------------------
    # Goods received on a receipt (sent by cron)
    # ------------------------------------------------------------------
    @api.model
    def _cron_notify_received_goods(self, quiet_minutes=10):
        """One "Goods received" message per receipt for the items staff added.

        A receipt is a customer's running record: staff add items to it over weeks.
        Items wait until nothing has been added to that receipt for `quiet_minutes`,
        so a data-entry session becomes one message instead of one per save.
        Items moved between customers (transfer wizard) are not new and send nothing.
        """
        Line = self.env['freight.receipt.line'].sudo()
        company = self.env['mgs.app.api']._app_company()
        cutoff = fields.Datetime.now() - timedelta(minutes=quiet_minutes)
        groups = Line._read_group([('app_notify_pending', '=', True)], ['receipt_id'], ['create_date:max'])
        for receipt, last_added in groups:
            if receipt and last_added and last_added > cutoff:
                continue  # staff may still be adding items
            lines = Line.search([('app_notify_pending', '=', True), ('receipt_id', '=', receipt.id)])
            if receipt and receipt.company_id == company and receipt.customer_id:
                self._notify_customers(
                    receipt.customer_id, 'receipt', _('Goods received'),
                    self._received_goods_text(receipt, lines), 'freight.receipts', receipt.id)
            lines.write({'app_notify_pending': False})
            if not modules.module.current_test:
                self.env.cr.commit()  # one receipt at a time: a later failure never re-sends these

    @api.model
    def _received_goods_text(self, receipt, lines):
        count = len(lines)
        ctn = sum(lines.mapped('ctn'))
        dates = sorted(d for d in lines.mapped('receiver_date') if d)
        items = _('1 item') if count == 1 else _('%s items', count)
        cartons = _('%s cartons', ('%d' % ctn) if float(ctn).is_integer() else ('%.2f' % ctn))
        reference = receipt.name or str(receipt.id)
        if not dates:
            return _('%(items)s (%(cartons)s) added to receipt %(ref)s.', items=items, cartons=cartons, ref=reference)
        first, last = dates[0].strftime('%d %b %Y'), dates[-1].strftime('%d %b %Y')
        when = first if first == last else _('%(first)s to %(last)s', first=first, last=last)
        return _('%(items)s (%(cartons)s) received on %(when)s, receipt %(ref)s.',
                 items=items, cartons=cartons, when=when, ref=reference)

    # ------------------------------------------------------------------
    # API helpers
    # ------------------------------------------------------------------
    def _to_api(self):
        return [{
            'id': n.id,
            'kind': n.kind,
            'title': n.title,
            'body': n.body or '',
            'target': {'type': TARGET_TYPES.get(n.res_model), 'id': n.res_id or None},
            'is_read': n.is_read,
            'date': fields.Datetime.to_string(n.create_date),
        } for n in self]
