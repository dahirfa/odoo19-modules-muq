from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    """Upgrade from 19.0.1.2.0: record existing confirmed and billed deliveries as already
    notified, so resetting and reconfirming one later does not notify its customers again.
    (Deliveries without this record are also covered at runtime from the notifications
    already sent: FreightDelivery._app_snapshot_from_notifications.)"""
    env = api.Environment(cr, SUPERUSER_ID, {})
    for delivery in env['freight.delivery'].search([('state', 'in', ('confirm', 'bill'))]):
        delivery.with_context(mgs_app_no_notify=True).write({'app_snapshot': delivery._app_customer_snapshot()})
