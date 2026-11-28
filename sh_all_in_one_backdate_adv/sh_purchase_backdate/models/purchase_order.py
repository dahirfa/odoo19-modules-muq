# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

from odoo import fields, models, api
from datetime import date


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    remarks = fields.Text(string="Remarks")
    is_remarks = fields.Boolean(
        related="company_id.remark_for_purchase_order", string="Is Remarks")
    is_remarks_mandatory = fields.Boolean(
        related="company_id.remark_mandatory_for_purchase_order", string="Is remarks mandatory")
    is_boolean = fields.Boolean()

    @api.onchange('date_order')
    def onchange_date_order(self):
        if self.date_order:
            if str(self.date_order.date()) < str(date.today()):
                self.is_boolean = True
            else:
                self.is_boolean = False

    def button_approve(self, force=False):
        # The confirmation date takes the order date. Done in button_approve rather than
        # button_confirm (17.0) so that orders approved later (double validation) and
        # orders confirmed together each keep their own order date.
        res = super().button_approve(force=force)
        for order in self.filtered(lambda po: po.state == 'purchase' and po.company_id.backdate_for_purchase_order):
            order.date_approve = order.date_order
        return res

    def _prepare_invoice(self):
        """Prepare the dict of values to create the new invoice for a purchase order.

        19.0 port: extend core instead of replacing it. The 17.0 full copy read
        `self.notes` (renamed `note` in 19) and would override 19 core keys.
        `invoice_user_id` is kept as the 17.0 module set it.
        """
        invoice_vals = super()._prepare_invoice()
        invoice_vals.update({
            'invoice_user_id': self.user_id and self.user_id.id or self.env.user.id,
            'remarks_for_purchase': self.remarks if self.remarks else False,
        })
        # Without the backdate, the bill date is left to core (set on posting, in the
        # user's timezone): the 17.0 version set the server date at bill creation.
        if self.company_id.backdate_for_bill:
            # date_approve is stored in UTC: take its date in the user's timezone. The
            # accounting date is computed from the bill date.
            invoice_vals['invoice_date'] = fields.Date.context_today(
                self, self.date_approve or self.date_order)
        return invoice_vals


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    def _prepare_stock_move_vals(self, picking, price_unit, product_uom_qty, product_uom):
        res = super()._prepare_stock_move_vals(
            picking, price_unit, product_uom_qty, product_uom)
        if self.company_id.backdate_for_stock_move:
            res.update({
                'date': self.order_id.date_order,
                'date_deadline': self.order_id.date_order,
            })
        return res
