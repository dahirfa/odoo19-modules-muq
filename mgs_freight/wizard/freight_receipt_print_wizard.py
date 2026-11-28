from odoo import api, fields, models
from odoo.exceptions import UserError


class FreightReceiptPrintWizard(models.TransientModel):
    _name = 'freight.receipt.print.wizard'
    _description = 'Freight Receipt Print Wizard'

    receipt_id = fields.Many2one(
        comodel_name='freight.receipts',
        string='Receipt',
        required=True,
        readonly=True,
        ondelete='cascade',
    )
    date_from = fields.Date(
        string='From Date',
        required=True,
        default=fields.Date.context_today,
    )
    date_to = fields.Date(
        string='To Date',
        required=True,
        default=fields.Date.context_today,
    )

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for wizard in self:
            if wizard.date_to < wizard.date_from:
                raise UserError(self.env._(
                    "The To Date cannot be earlier than the From Date."
                ))

    def action_print(self):
        self.ensure_one()
        lines = self.receipt_id.freight_receipt_ids.filtered(
            lambda line: line.receiver_date and self.date_from <= line.receiver_date <= self.date_to
        )
        if not lines:
            raise UserError(self.env._(
                "There are no receipt lines dated between %(date_from)s and %(date_to)s on this receipt.",
                date_from=self.date_from,
                date_to=self.date_to,
            ))
        # The web client drops docids from the report URL whenever `data` is
        # set, so the receipt ids must travel inside `data` itself.
        data = {
            'receipt_ids': self.receipt_id.ids,
            'date_from': fields.Date.to_string(self.date_from),
            'date_to': fields.Date.to_string(self.date_to),
        }
        return self.env.ref(
            'mgs_freight.freight_consignment_note_report'
        ).report_action(self.receipt_id, data=data)
