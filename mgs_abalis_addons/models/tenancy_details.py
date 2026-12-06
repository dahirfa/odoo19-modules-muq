from odoo import api, fields, models


class TenancyDetails(models.Model):
    _inherit = 'tenancy.details'

    tenancy_id = fields.Many2one(domain=[('user_type', 'in', ['customer', 'customer_owner'])])

    agreement_date = fields.Date(
        string='Agreement Date',
        default=fields.Date.context_today,
        copy=False,
        help="Date the contract was signed, printed on the rent contract.",
    )
    tenant_id_number = fields.Char(string='Tenant ID No.', compute='_compute_tenant_id_number')

    def _init_column(self, column_name):
        # The signing date of contracts that predate the field is unknown: leave it
        # empty instead of filling in the installation date.
        if column_name != 'agreement_date':
            super()._init_column(column_name)

    @api.depends('tenancy_id.document_ids.id_card_number', 'tenancy_id.document_ids.valid_to')
    def _compute_tenant_id_number(self):
        """Number of the tenant's identity document, a still valid one if possible."""
        today = fields.Date.context_today(self)
        for contract in self:
            documents = contract.tenancy_id.document_ids.filtered('id_card_number')
            valid = documents.filtered(lambda d: not d.valid_to or d.valid_to >= today)
            contract.tenant_id_number = (valid or documents)[:1].id_card_number

    def _get_rent_collection(self):
        """Return ``(invoiced, paid)`` rent amounts (tax included) of these contracts.

        Only the rent lines (the contract's installment item, i.e. Property Payment)
        are counted: deposit, maintenance, broker and any other line is ignored. An
        invoice mixing rent with other items is paid in proportion to its total, so
        the paid share of a rent line is ``line total * paid / invoice total``.
        """
        invoiced = paid = 0.0
        for contract in self:
            rent_product = contract.installment_item_id
            if not rent_product:
                continue
            moves = contract.rent_invoice_ids.rent_invoice_id.filtered(lambda m: m.state != 'cancel')
            for move in moves:
                rent_total = sum(move.invoice_line_ids.filtered(
                    lambda line: line.display_type == 'product' and line.product_id == rent_product
                ).mapped('price_total'))
                if not rent_total or not move.amount_total:
                    continue
                invoiced += rent_total
                paid += rent_total * (move.amount_total - move.amount_residual) / move.amount_total
        return invoiced, paid
