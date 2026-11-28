from odoo import api, fields, models
from odoo.exceptions import UserError


class FreightConsignmentNoteReport(models.AbstractModel):
    _name = 'report.mgs_freight.consignment_note_template'
    _description = 'Freight Shipping Consignment Note'

    @api.model
    def _get_report_values(self, docids, data=None):
        data = data or {}
        if not data.get('date_from') or not data.get('date_to'):
            raise UserError(self.env._(
                "Print the consignment note from the Print Receipt button on the receipt."
            ))
        date_from = fields.Date.to_date(data['date_from'])
        date_to = fields.Date.to_date(data['date_to'])
        if date_to < date_from:
            raise UserError(self.env._(
                "The To Date cannot be earlier than the From Date."
            ))

        receipts = self.env['freight.receipts'].browse(data.get('receipt_ids') or docids)
        if not receipts:
            raise UserError(self.env._("No receipt was selected to print."))

        shipping_labels = dict(
            receipts._fields['shipping_type']._description_selection(self.env)
        )
        notes = []
        for receipt in receipts:
            lines = receipt.freight_receipt_ids.filtered(
                lambda line: line.receiver_date and date_from <= line.receiver_date <= date_to
            ).sorted('id')
            notes.append({
                'receipt': receipt,
                'shipping_label': shipping_labels.get(receipt.shipping_type, ''),
                'lines': lines,
                'total_ctn': sum(lines.mapped('ctn')),
                'total_qty_per_ctn': sum(lines.mapped('pcs')),
                'total_t_qty': sum(lines.mapped('t_qty')),
                'total_weight': sum(lines.mapped('t_weight')),
                'total_cbm': sum(lines.mapped('t_cmb')),
                'total_delivered': sum(lines.mapped('ctn_delivered')),
                'total_remaining': sum(lines.mapped('remaining')),
            })

        return {
            'doc_ids': receipts.ids,
            'doc_model': 'freight.receipts',
            'docs': receipts,
            'notes': notes,
            'date_from': date_from,
            'date_to': date_to,
        }
