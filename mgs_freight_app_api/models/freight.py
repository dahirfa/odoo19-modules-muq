from odoo import api, fields, models, _

VISIBLE_DELIVERY_STATES = ('confirm', 'bill')


class FreightReceipts(models.Model):
    _inherit = 'freight.receipts'

    # Indexes for the app's per-customer lookups
    customer_id = fields.Many2one(index=True)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        Notification = self.env['mgs.app.notification']
        for rec in records:
            Notification._notify_customers(
                rec.customer_id, 'receipt',
                _('New receipt %s', rec.name or rec.id),
                _('%(ctn)s CTN recorded for you.', ctn=_fmt_qty(rec.total_ctn)),
                'freight.receipts', rec.id)
        return records


class FreightDelivery(models.Model):
    _inherit = 'freight.delivery'

    state = fields.Selection(index=True)

    def write(self, vals):
        old_states = {rec.id: rec.state for rec in self} if 'state' in vals else {}
        res = super().write(vals)
        if old_states:
            Notification = self.env['mgs.app.notification']
            for rec in self:
                if rec.state == old_states.get(rec.id) or rec.state not in VISIBLE_DELIVERY_STATES:
                    continue
                if rec.state == 'confirm':
                    title = _('Delivery confirmed')
                    body = _('Container %(container)s has been confirmed.', container=rec.container_no)
                else:
                    title = _('Delivery billed')
                    body = _('The invoice for container %(container)s is now on your statement.', container=rec.container_no)
                Notification._notify_customers(
                    rec.delivery_ids.receipt_id.customer_id, 'delivery', title, body,
                    'freight.delivery', rec.id)
        return res


class FreightDeliveryLine(models.Model):
    _inherit = 'freight.delivery.line'

    receipt_id = fields.Many2one(index=True)


def _fmt_qty(value):
    value = value or 0.0
    return ('%d' % value) if float(value).is_integer() else ('%.2f' % value)
