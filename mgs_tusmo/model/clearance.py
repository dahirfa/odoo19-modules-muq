from odoo import api, fields, models, _
from odoo.exceptions import UserError


class MgsTusmoClearance(models.Model):
    _name = 'mgs.tusmo.clearance'
    _description = 'Clearance'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(string='Number', readonly=True, copy=False, default='New')
    partner_id = fields.Many2one('res.partner', string='Customer', required=True, tracking=True, check_company=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company, required=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection(
        [('draft', 'Draft'), ('in_progress', 'In Progress'), ('done', 'Done')],
        default='draft', required=True, tracking=True, copy=False)

    mgs_container_type = fields.Selection(
        [('container', 'Container'), ('bill', 'Bill')], string='TYPE', tracking=True)
    container_referrence = fields.Char(string='Container No.')
    bill_referrence = fields.Char(string='Bill No.')

    analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Analytic Account', tracking=True, check_company=True, index='btree_not_null',
        help="Used on the lines of the vendor bills and the customer invoice.")

    line_ids = fields.One2many('mgs.tusmo.clearance.line', 'clearance_id', string='Service Lines', copy=True)
    total_amount = fields.Monetary(compute='_compute_total', currency_field='currency_id')
    has_unbilled = fields.Boolean(compute='_compute_has_unbilled')
    invoice_id = fields.Many2one('account.move', string='Invoice', readonly=True, copy=False, check_company=True)
    bill_count = fields.Integer(compute='_compute_bill_count')

    @api.depends('line_ids.amount')
    def _compute_total(self):
        for rec in self:
            rec.total_amount = sum(rec.line_ids.mapped('amount'))

    @api.depends('line_ids.bill_id')
    def _compute_has_unbilled(self):
        for rec in self:
            rec.has_unbilled = any(not l.bill_id for l in rec.line_ids)

    @api.depends('line_ids.bill_id')
    def _compute_bill_count(self):
        for rec in self:
            rec.bill_count = len(rec.line_ids.bill_id)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
                vals['name'] = self.env['ir.sequence'].with_company(company).next_by_code('mgs.tusmo.clearance') or 'New'
        return super().create(vals_list)

    @api.constrains('company_id')
    def _check_lines_company(self):
        # Lines get their company from the clearance, so re-check their
        # vendors, products and bills when it changes.
        self.line_ids._check_company()

    def _reference(self, line=None):
        """Container or bill number, followed by the service line reference when a line is given."""
        self.ensure_one()
        number = False
        if self.mgs_container_type == 'container':
            number = self.container_referrence
        elif self.mgs_container_type == 'bill':
            number = self.bill_referrence
        if line:
            return ' '.join(x for x in (number, line.reference) if x) or False
        return number


    def _move_common_vals(self):
        self.ensure_one()
        return {
            'company_id': self.company_id.id,
            'invoice_date': fields.Date.context_today(self),
            'ref': self._reference(),
            'invoice_origin': self.name,
            'mgs_container_type': self.mgs_container_type,
            'container_referrence': self.container_referrence,
            'bill_referrence': self.bill_referrence,
        }

    def _invoice_line_vals(self, line):
        label = line.reference or ''
        vals = {
            'product_id': line.product_id.id,
            'name': label,
            'clearance_line_id': line.id,
            'quantity': line.quantity,
            'price_unit': line.price_unit,
        }
        # Left out when empty so Odoo's analytic distribution models still apply
        if self.analytic_account_id:
            vals['analytic_distribution'] = {str(self.analytic_account_id.id): 100}
        return (0, 0, vals)

    def action_create_bill(self):
        """Create and post one vendor bill per unbilled service line."""
        for rec in self:
            Move = self.env['account.move'].with_company(rec.company_id)
            lines = rec.line_ids.filtered(lambda l: not l.bill_id)
            if not lines:
                continue
            if any(not l.vendor_id for l in lines):
                raise UserError(_("Every service line needs a vendor before creating a bill."))
            for line in lines:
                bill = Move.create(dict(
                    rec._move_common_vals(),
                    move_type='in_invoice',
                    ref=rec._reference(line),
                    partner_id=line.vendor_id.id,
                    invoice_date=line.date,
                    date=line.date,
                    invoice_line_ids=[rec._invoice_line_vals(line)],
                ))
                bill.action_post()
                line.bill_id = bill
            if rec.state == 'draft':
                rec.state = 'in_progress'
        return True

    def action_create_invoice(self):
        self.ensure_one()
        if self.invoice_id:
            raise UserError(_("An invoice was already created for this clearance."))
        if not self.line_ids:
            raise UserError(_("Add at least one service line first."))
        self.invoice_id = self.env['account.move'].with_company(self.company_id).create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'invoice_line_ids': [self._invoice_line_vals(l) for l in self.line_ids],
            **self._move_common_vals(),
        })
        self.invoice_id.action_post()
        self.state = 'done'
        return self.action_view_invoice()

    def action_view_invoice(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move',
            'res_id': self.invoice_id.id, 'view_mode': 'form',
        }

    def action_view_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Bills'), 'res_model': 'account.move',
            'view_mode': 'list,form', 'domain': [('id', 'in', self.line_ids.bill_id.ids)],
            'context': {'default_move_type': 'in_invoice'},
        }

    def action_set_draft(self):
        self.state = 'draft'

    def unlink(self):
        if any(r.state != 'draft' or r.line_ids.bill_id for r in self):
            raise UserError(_("Only draft clearances without bills can be deleted."))
        return super().unlink()


class MgsTusmoClearanceLine(models.Model):
    _name = 'mgs.tusmo.clearance.line'
    _description = 'Clearance Service Line'
    _order = 'date, id'
    _check_company_auto = True

    clearance_id = fields.Many2one('mgs.tusmo.clearance', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='clearance_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='clearance_id.currency_id')
    date = fields.Date(default=fields.Date.context_today, required=True)
    reference = fields.Char()
    vendor_id = fields.Many2one('res.partner', string='Vendor', check_company=True)
    product_id = fields.Many2one('product.product', string='Product', required=True, check_company=True)
    quantity = fields.Float(default=1.0, required=True)
    price_unit = fields.Monetary(string='Price', currency_field='currency_id')
    amount = fields.Monetary(compute='_compute_amount', store=True, currency_field='currency_id')
    bill_id = fields.Many2one('account.move', string='Bill', readonly=True, copy=False, check_company=True)
    bill_state = fields.Selection(related='bill_id.state')

    @api.depends('quantity', 'price_unit')
    def _compute_amount(self):
        for line in self:
            line.amount = line.quantity * line.price_unit

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            company = self.company_id or self.env.company
            self.price_unit = self.product_id.with_company(company).standard_price
            self.reference = self.reference or self.product_id.display_name

    def action_draft_bill(self):
        """Reset the line's bill to draft so the line and the bill line can be edited."""
        for line in self:
            if line.bill_id.state == 'posted':
                line.bill_id.button_draft()
        return True

    def action_post_bill(self):
        for line in self:
            if line.bill_id.state == 'draft':
                line.bill_id.action_post()
        return True

    def _label(self):
        self.ensure_one()
        number = self.clearance_id._reference()
        return ' - '.join(x for x in (number, self.reference) if x) or self.product_id.display_name

    def write(self, vals):
        sync = {'product_id', 'quantity', 'price_unit', 'reference', 'vendor_id', 'date'}
        if not self.env.context.get('clr_sync'):
            for line in self.filtered('bill_id'):
                if sync & set(vals) and line.bill_id.state != 'draft':
                    raise UserError(_("Set the bill to draft (pencil button) before changing a billed line."))
        res = super().write(vals)
        if not self.env.context.get('clr_sync') and sync & set(vals):
            for line in self.filtered('bill_id'):
                bill = line.bill_id
                bline = bill.invoice_line_ids.filtered(lambda l: l.clearance_line_id == line)[:1]
                if bline:
                    bline.with_context(clr_sync=True).write({
                        'product_id': line.product_id.id, 'quantity': line.quantity,
                        'price_unit': line.price_unit, 'name': line._label(),
                    })
                if line.vendor_id and bill.partner_id != line.vendor_id:
                    bill.with_context(clr_sync=True).partner_id = line.vendor_id
                if bill.invoice_date != line.date or bill.date != line.date:
                    bill.with_context(clr_sync=True).write({'invoice_date': line.date, 'date': line.date})
        return res

    def unlink(self):
        if any(l.bill_id for l in self):
            raise UserError(_("Billed service lines cannot be deleted."))
        return super().unlink()


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    clearance_line_id = fields.Many2one(
        'mgs.tusmo.clearance.line', copy=False, index='btree_not_null', ondelete='set null',
        check_company=True)

    def _related_analytic_distribution(self):
        # Keep the distribution of a clearance's bill/invoice line when Odoo
        # recomputes it (vendor, product or account change)
        res = super()._related_analytic_distribution()
        account = self.clearance_line_id.clearance_id.analytic_account_id
        if account:
            res = res | (self.analytic_distribution or {str(account.id): 100})
        return res

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('clr_sync') and {'product_id', 'quantity', 'price_unit', 'name'} & set(vals):
            for bline in self.filtered('clearance_line_id'):
                cline = bline.clearance_line_id
                number = cline.clearance_id._reference()
                name = bline.name or ''
                if number and name.startswith(number + ' - '):
                    name = name[len(number) + 3:]
                elif name == number:
                    name = ''
                cline.with_context(clr_sync=True).write({
                    'product_id': bline.product_id.id, 'quantity': bline.quantity,
                    'price_unit': bline.price_unit, 'reference': name,
                })
        return res


class AccountMove(models.Model):
    _inherit = 'account.move'

    def write(self, vals):
        res = super().write(vals)
        if 'invoice_date' in vals and not self.env.context.get('clr_sync'):
            for move in self.filtered(lambda m: m.move_type == 'in_invoice'):
                for cline in move.invoice_line_ids.clearance_line_id:
                    if move.invoice_date and cline.date != move.invoice_date:
                        cline.with_context(clr_sync=True).date = move.invoice_date
        if 'partner_id' in vals and not self.env.context.get('clr_sync'):
            for move in self:
                for cline in move.invoice_line_ids.clearance_line_id:
                    if move.move_type == 'in_invoice' and cline.vendor_id != move.partner_id:
                        cline.with_context(clr_sync=True).vendor_id = move.partner_id
        return res
