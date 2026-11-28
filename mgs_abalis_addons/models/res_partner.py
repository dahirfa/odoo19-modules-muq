from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    document_ids = fields.One2many(
        comodel_name='res.partner.document',
        inverse_name='partner_id',
        string='Documents',
    )

    user_type = fields.Selection(
        selection_add=[('owner', 'Owner'), ('customer_owner', 'Customer & Owner')],
        ondelete={'owner': 'set null', 'customer_owner': 'set null'},
    )

    customer_house_count = fields.Integer(
        string='Houses',
        compute='_compute_customer_house_count',
        help="Properties this partner rents (rent contracts) or bought/booked (sale contracts), "
             "cancelled and refunded contracts excluded.",
    )
    owned_house_count = fields.Integer(
        string='Owned Houses',
        compute='_compute_owned_house_count',
    )

    def _get_customer_houses(self):
        """Properties linked to these partners through a rent or sale contract."""
        if not self.ids:
            return self.env['property.details']
        rent_contracts = self.env['tenancy.details'].search([
            ('tenancy_id', 'in', self.ids),
            ('contract_type', '==', 'running_contract'),
        ])
        sale_contracts = self.env['property.vendor'].search([
            ('customer_id', 'in', self.ids),
            ('stage', 'not in', ('cancel', 'refund')),
        ])
        return rent_contracts.property_id | sale_contracts.property_id

    def _compute_customer_house_count(self):
        for partner in self:
            partner.customer_house_count = len(partner._get_customer_houses())

    def _compute_owned_house_count(self):
        counts = dict(self.env['property.details']._read_group(
            domain=[('owner_id', 'in', self.ids)],
            groupby=['owner_id'],
            aggregates=['__count'],
        ))
        for partner in self:
            partner.owned_house_count = counts.get(partner, 0)

    def action_view_customer_houses(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Houses"),
            'res_model': 'property.details',
            'domain': [('id', 'in', self._get_customer_houses().ids)],
            'context': {'create': False},
            'view_mode': 'list,kanban,form',
        }

    def action_view_owned_houses(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Owned Houses"),
            'res_model': 'property.details',
            'domain': [('owner_id', '=', self.id)],
            'context': {'default_owner_id': self.id},
            'view_mode': 'list,kanban,form',
        }
