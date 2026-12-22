from odoo import api, fields, models, _

VISIBLE_DELIVERY_STATES = ('confirm', 'bill')
# Changes to these fields can alter what a customer sees on a confirmed delivery
DELIVERY_WATCHED_FIELDS = {'state', 'expected_date', 'container_no', 'delivery_ids'}


class FreightReceipts(models.Model):
    _inherit = 'freight.receipts'

    # Indexes for the app's per-customer lookups
    customer_id = fields.Many2one(index=True)


class FreightReceiptLine(models.Model):
    _inherit = 'freight.receipt.line'

    # Staff add goods to a customer's receipt over weeks; each new item waits here
    # until mgs.app.notification._cron_notify_received_goods sends one message
    # per receipt (see that method).
    app_notify_pending = fields.Boolean(index=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get('mgs_app_no_notify'):
            company = self.env['mgs.app.api']._app_company()
            lines.filtered(lambda l: l.receipt_id.company_id == company).sudo().write(
                {'app_notify_pending': True})
        return lines


class FreightDelivery(models.Model):
    _inherit = 'freight.delivery'

    state = fields.Selection(index=True)
    # What each customer was last told about this delivery:
    # {"<commercial partner id>": {"ctn": 36.0, "expected_date": "2026-12-28", "container": "MSCU1234567"}}
    app_snapshot = fields.Json(copy=False)

    def write(self, vals):
        watched = DELIVERY_WATCHED_FIELDS & set(vals)
        old_states = {rec.id: rec.state for rec in self} if watched else {}
        res = super().write(vals)
        if watched and not self.env.context.get('mgs_app_no_notify'):
            self._app_notify_changes(old_states)
        return res

    def _app_customer_snapshot(self):
        """Per customer (commercial partner): their cartons, the expected date and the container."""
        self.ensure_one()
        snapshot = {}
        for line in self.delivery_ids:
            partner = line.receipt_id.customer_id.commercial_partner_id
            if not partner:
                continue
            entry = snapshot.setdefault(str(partner.id), {'ctn': 0.0})
            entry['ctn'] = round(entry['ctn'] + (line.ctn or 0.0), 3)
        for entry in snapshot.values():
            entry['expected_date'] = fields.Date.to_string(self.expected_date) if self.expected_date else None
            entry['container'] = self.container_no or ''
        return snapshot

    def _app_notify_changes(self, old_states):
        """Notify each customer once per real change.

        - First confirmation for a customer: "Delivery confirmed".
        - Confirmed again after a reset to draft, or edited while confirmed: "Delivery updated",
          only for customers whose expected date, container or cartons changed. Nothing otherwise.
        - Billed: "Delivery billed" (a billed delivery cannot go back to draft).
        """
        Notification = self.env['mgs.app.notification']
        Partner = self.env['res.partner'].sudo()
        company = self.env['mgs.app.api']._app_company()
        for rec in self:
            if rec.company_id != company:
                continue
            if rec.state == 'bill' and old_states.get(rec.id) != 'bill':
                Notification._notify_customers(
                    rec.delivery_ids.receipt_id.customer_id, 'delivery', _('Delivery billed'),
                    _('The invoice for container %(container)s is now on your statement.', container=rec.container_no),
                    'freight.delivery', rec.id)
                continue
            if rec.state != 'confirm':
                continue
            current = rec._app_customer_snapshot()
            previous = rec.app_snapshot or rec._app_snapshot_from_notifications(current)
            for partner_id, now in current.items():
                before = previous.get(partner_id)
                if before == now:
                    continue
                if not before:
                    title = _('Delivery confirmed')
                    body = _('Container %(container)s has been confirmed.', container=rec.container_no)
                else:
                    title = _('Delivery updated')
                    body = rec._app_change_text(before, now)
                Notification._notify_customers(Partner.browse(int(partner_id)), 'delivery', title, body,
                                               'freight.delivery', rec.id)
            merged = {**previous, **current}
            if merged != (rec.app_snapshot or {}):
                rec.with_context(mgs_app_no_notify=True).sudo().write({'app_snapshot': merged})

    def _app_change_text(self, before, now):
        changes = []
        if before.get('expected_date') != now.get('expected_date'):
            changes.append(_('Expected arrival: %s.', _fmt_date(now.get('expected_date')) or _('not set yet')))
        if before.get('container') != now.get('container'):
            changes.append(_('Container: %s.', now.get('container') or '-'))
        if before.get('ctn') != now.get('ctn'):
            changes.append(_('Your cartons in this delivery: %s.', _fmt_qty(now.get('ctn'))))
        return _('Container %(container)s was updated. %(changes)s',
                 container=now.get('container') or '-', changes=' '.join(changes))

    def _app_snapshot_from_notifications(self, current):
        """Deliveries confirmed before this version have no snapshot. Customers who already
        received a notification for this delivery count as told, with today's values."""
        self.ensure_one()
        notified = self.env['mgs.app.notification'].sudo().search([
            ('res_model', '=', 'freight.delivery'), ('res_id', '=', self.id),
        ]).user_id.partner_id.commercial_partner_id.ids
        return {pid: values for pid, values in current.items() if int(pid) in notified}


class FreightDeliveryLine(models.Model):
    _inherit = 'freight.delivery.line'

    receipt_id = fields.Many2one(index=True)


def _fmt_qty(value):
    value = value or 0.0
    return ('%d' % value) if float(value).is_integer() else ('%.2f' % value)


def _fmt_date(value):
    day = fields.Date.to_date(value) if value else None
    return day.strftime('%d %b %Y') if day else ''
