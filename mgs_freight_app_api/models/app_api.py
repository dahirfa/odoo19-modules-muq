"""Data layer for the customer app.

Every method receives the signed-in portal user and builds its domain from that
user's own customer (commercial partner and its contacts). Records are read with
sudo() because portal users have no ACL on freight or accounting models; the
partner domain is what keeps each customer to their own data. Only the fields
listed here ever leave Odoo (no rates, vendors or other customers).
"""
import calendar
from datetime import date, timedelta

from odoo import api, fields, models, _
from odoo.tools import float_round

from .freight import VISIBLE_DELIVERY_STATES

MAX_LIMIT = 50
ITEMS_MAX_LIMIT = 100
STATEMENT_MAX_LINES = 2000
DELIVERY_STATE_LABELS = {'confirm': 'Confirmed', 'bill': 'Billed'}
# all/active/past are kept for app builds made before 19.0.1.2.0
DELIVERY_SCOPES = ('all', 'confirmed', 'billed', 'on_the_way', 'arriving', 'active', 'past')
PROFILE_FIELDS = {'phone': 32, 'street': 128, 'street2': 128, 'city': 64}
PROFILE_LABELS = {'phone': 'Phone number', 'street': 'Address line 1', 'street2': 'Address line 2', 'city': 'City'}
INVOICE_TYPES = {'out_invoice': 'invoice', 'out_refund': 'credit_note'}
PAYMENT_LABELS = {
    'not_paid': 'Not paid', 'partial': 'Partly paid', 'in_payment': 'Paid', 'paid': 'Paid',
    'reversed': 'Cancelled by credit note', 'blocked': 'On hold', 'invoicing_legacy': 'Paid',
}


class AppInputError(ValueError):
    """A problem with what the customer sent. The message is shown in the app as is."""


def _page(offset, limit):
    try:
        offset = max(int(offset or 0), 0)
        limit = int(limit or 20)
    except (TypeError, ValueError):
        offset, limit = 0, 20
    return offset, min(max(limit, 1), MAX_LIMIT)


def _date(value):
    return fields.Date.to_string(value) if value else None


def _qty(value):
    return float_round(value or 0.0, precision_digits=3)


def _parse_date(value, label):
    """Read a YYYY-MM-DD date sent by the app, with a message a customer understands."""
    if not value:
        return None
    try:
        return fields.Date.to_date(str(value).strip())
    except (TypeError, ValueError):
        raise AppInputError(_('The %s is not a valid date.', label))


def _date_range(date_from, date_to):
    start = _parse_date(date_from, _('start date'))
    end = _parse_date(date_to, _('end date'))
    if start and end and start > end:
        raise AppInputError(_('The start date must be on or before the end date.'))
    return start, end


class MgsAppApi(models.AbstractModel):
    _name = 'mgs.app.api'
    _description = 'Customer App API data layer'

    # ------------------------------------------------------------------
    # Scope
    # ------------------------------------------------------------------
    @api.model
    def _app_company(self):
        """The company the app serves (system parameter mgs_app.company_id).

        The database can hold several companies; balances, statements and
        freight records are always limited to this one.
        """
        company_id = self.env['ir.config_parameter'].sudo().get_param('mgs_app.company_id')
        company = self.env['res.company'].sudo().browse(int(company_id)).exists() if company_id and company_id.isdigit() else None
        return company or self.env['freight.receipts'].sudo().search([], limit=1, order='id').company_id or self.env.company

    @api.model
    def _customer_partner_ids(self, user):
        commercial = user.partner_id.commercial_partner_id
        return self.env['res.partner'].sudo().with_context(active_test=False).search(
            [('id', 'child_of', commercial.id)]).ids

    @api.model
    def _currency_dict(self, currency):
        return {
            'code': currency.name,
            'symbol': currency.symbol,
            'position': currency.position,
            'decimals': currency.decimal_places,
        }

    @api.model
    def _money(self, currency, amount):
        return currency.round(amount or 0.0) + 0.0

    # ------------------------------------------------------------------
    # Profile
    # ------------------------------------------------------------------
    @api.model
    def profile(self, user):
        partner = user.partner_id.sudo()
        return {
            'id': user.id,
            'name': partner.name,
            'company': partner.commercial_partner_id.name if partner.parent_id else None,
            'email': partner.email or user.login,
            'phone': partner.phone or '',
            'street': partner.street or '',
            'street2': partner.street2 or '',
            'city': partner.city or '',
            'country': partner.country_id.name or '',
            'notification_settings': self.notification_settings(user),
        }

    @api.model
    def update_profile(self, user, values):
        vals = {}
        for key, max_len in PROFILE_FIELDS.items():
            if key in values:
                value = (values.get(key) or '').strip()
                if len(value) > max_len:
                    raise AppInputError(_('%(field)s is too long. Use at most %(max)s characters.',
                                          field=_(PROFILE_LABELS[key]), max=max_len))
                vals[key] = value or False
        if not vals:
            raise AppInputError(_('There are no changes to save.'))
        user.partner_id.sudo().write(vals)
        return self.profile(user)

    @api.model
    def notification_settings(self, user):
        return {
            'receipt': user.app_notify_receipt,
            'delivery': user.app_notify_delivery,
            'announcement': user.app_notify_announcement,
        }

    @api.model
    def update_notification_settings(self, user, values):
        mapping = {'receipt': 'app_notify_receipt', 'delivery': 'app_notify_delivery',
                   'announcement': 'app_notify_announcement'}
        vals = {mapping[k]: bool(v) for k, v in values.items() if k in mapping}
        if vals:
            user.sudo().write(vals)
        return self.notification_settings(user)

    # ------------------------------------------------------------------
    # Balance and statement
    # ------------------------------------------------------------------
    @api.model
    def _receivable_domain(self, partner_ids):
        return [
            ('company_id', '=', self._app_company().id),
            ('partner_id', 'in', partner_ids),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted'),
        ]

    @api.model
    def balances(self, user):
        partner_ids = self._customer_partner_ids(user)
        groups = self.env['account.move.line'].sudo()._read_group(
            self._receivable_domain(partner_ids), ['currency_id'], ['amount_currency:sum'])
        result = [{
            'currency': self._currency_dict(currency),
            'amount': self._money(currency, amount),
        } for currency, amount in groups if currency]
        company_currency = self._app_company().currency_id
        if not result:
            result = [{'currency': self._currency_dict(company_currency), 'amount': 0.0}]
        return sorted(result, key=lambda b: b['currency']['code'] != company_currency.name)

    @api.model
    def statement(self, user, currency_code=None, date_from=None, date_to=None):
        partner_ids = self._customer_partner_ids(user)
        AML = self.env['account.move.line'].sudo()
        base = self._receivable_domain(partner_ids)

        currencies = [g[0] for g in AML._read_group(base, ['currency_id']) if g[0]]
        if currency_code:
            currency = self.env['res.currency'].sudo().search([('name', '=', currency_code.upper())], limit=1)
            if not currency or (currencies and currency not in currencies):
                raise AppInputError(_('There is no statement in %s for your account.', currency_code.upper()))
        else:
            company_currency = self._app_company().currency_id
            currency = company_currency if (company_currency in currencies or not currencies) else currencies[0]

        date_from, date_to = _date_range(date_from, date_to)
        date_to = date_to or fields.Date.context_today(self)
        date_from = date_from or date_to - timedelta(days=90)
        if date_from > date_to:
            raise AppInputError(_('The start date must be on or before the end date.'))

        domain = base + [('currency_id', '=', currency.id)]
        opening = AML._read_group(domain + [('date', '<', date_from)], [], ['amount_currency:sum'])[0][0] or 0.0
        rows = AML.search_read(
            domain + [('date', '>=', date_from), ('date', '<=', date_to)],
            ['date', 'move_id', 'move_name', 'name', 'ref', 'move_type', 'amount_currency'],
            order='date asc, move_name asc, id asc', limit=STATEMENT_MAX_LINES + 1)
        truncated = len(rows) > STATEMENT_MAX_LINES
        rows = rows[:STATEMENT_MAX_LINES]

        running = opening
        total_debit = total_credit = 0.0
        lines = []
        for row in rows:
            amount = row['amount_currency'] or 0.0
            debit = amount if amount > 0 else 0.0
            credit = -amount if amount < 0 else 0.0
            running += amount
            total_debit += debit
            total_credit += credit
            lines.append({
                'date': _date(row['date']),
                'reference': row['move_name'],
                # set for invoices and credit notes: GET /invoices/<id>/pdf
                'invoice_id': row['move_id'][0] if row['move_type'] in INVOICE_TYPES else None,
                'type': {'out_invoice': 'invoice', 'out_refund': 'credit_note', 'entry': 'payment'}.get(
                    row['move_type'], row['move_type']),
                'description': row['ref'] or row['name'] or row['move_name'],
                'debit': self._money(currency, debit),
                'credit': self._money(currency, credit),
                'balance': self._money(currency, running),
            })
        return {
            'customer': user.partner_id.commercial_partner_id.name,
            'currency': self._currency_dict(currency),
            'available_currencies': [c.name for c in currencies] or [currency.name],
            'date_from': _date(date_from),
            'date_to': _date(date_to),
            'opening_balance': self._money(currency, opening),
            'total_debit': self._money(currency, total_debit),
            'total_credit': self._money(currency, total_credit),
            'closing_balance': self._money(currency, running),
            'lines': lines,
            'truncated': truncated,
        }

    # ------------------------------------------------------------------
    # Receipts
    # ------------------------------------------------------------------
    @api.model
    def _receipt_summaries(self, receipts):
        if not receipts:
            return []
        Line = self.env['freight.receipt.line'].sudo()
        stats = {
            rec: (first_date, t_qty, t_weight)
            for rec, first_date, t_qty, t_weight in Line._read_group(
                [('receipt_id', 'in', receipts.ids)], ['receipt_id'],
                ['receiver_date:min', 't_qty:sum', 't_weight:sum'])
        }
        names = {}
        for line in Line.search_read([('receipt_id', 'in', receipts.ids)], ['receipt_id', 'product_id'], order='id'):
            if line['product_id']:
                bucket = names.setdefault(line['receipt_id'][0], [])
                if line['product_id'][1] not in bucket:
                    bucket.append(line['product_id'][1])
        deliveries = {}
        for dl in self.env['freight.delivery.line'].sudo().search_read(
                [('receipt_id', 'in', receipts.ids), ('delivery_id.state', 'in', VISIBLE_DELIVERY_STATES)],
                ['receipt_id', 'delivery_id'], order='id desc'):
            deliveries.setdefault(dl['receipt_id'][0], []).append(dl['delivery_id'][0])

        result = []
        for rec in receipts:
            first_date, t_qty, t_weight = stats.get(rec, (None, 0.0, 0.0))
            product_names = names.get(rec.id, [])
            description = ', '.join(product_names[:2]) + (_(' and %s more', len(product_names) - 2) if len(product_names) > 2 else '')
            result.append({
                'id': rec.id,
                'reference': rec.name or str(rec.id),
                'date': _date(first_date or rec.create_date),
                'description': description,
                'shipping_type': rec.shipping_type,
                'total_ctn': _qty(rec.total_ctn),
                'total_pcs': _qty(t_qty),
                'total_cbm': _qty(rec.total_cbm),
                'total_weight_kg': _qty(t_weight),
                'delivery_ids': deliveries.get(rec.id, []),
            })
        return result

    @api.model
    def receipts(self, user, search=None, date_from=None, date_to=None, offset=0, limit=20):
        offset, limit = _page(offset, limit)
        domain = [('company_id', '=', self._app_company().id),
                  ('customer_id', 'in', self._customer_partner_ids(user))]
        date_from, date_to = _date_range(date_from, date_to)
        if search:
            domain.append(('name', 'ilike', search.strip()))
        if date_from:
            domain.append(('freight_receipt_ids.receiver_date', '>=', date_from))
        if date_to:
            domain.append(('freight_receipt_ids.receiver_date', '<=', date_to))
        Receipt = self.env['freight.receipts'].sudo()
        total = Receipt.search_count(domain)
        records = Receipt.search(domain, offset=offset, limit=limit, order='id desc')
        return {
            'items': self._receipt_summaries(records),
            'total': total,
            'offset': offset,
            'limit': limit,
        }

    @api.model
    def _own_receipt(self, user, receipt_id):
        return self.env['freight.receipts'].sudo().search([
            ('id', '=', receipt_id),
            ('company_id', '=', self._app_company().id),
            ('customer_id', 'in', self._customer_partner_ids(user)),
        ], limit=1)

    @api.model
    def _receipt_item(self, line):
        return {
            'id': line.id,
            'product': line.product_id.display_name or '',
            'model': line.model or '',
            'reference': line.reference or '',
            'date': _date(line.receiver_date),
            'ctn': _qty(line.ctn),
            'pcs_per_ctn': _qty(line.pcs),
            'total_pcs': _qty(line.t_qty),
            'size_ctn': line.size_ctn or '',
            'cbm_per_ctn': _qty(line.cbm),
            'total_cbm': _qty(line.t_cmb),
            'weight_kg_per_ctn': _qty(line.weight_kg),
            'total_weight_kg': _qty(line.t_weight),
            'ctn_delivered': _qty(line.ctn_delivered),
            'ctn_remaining': _qty(line.remaining),
        }

    @api.model
    def _received_dates(self, receipt):
        """One row per receiving date, newest first, with that day's totals."""
        groups = self.env['freight.receipt.line'].sudo()._read_group(
            [('receipt_id', '=', receipt.id)], ['receiver_date:day'],
            ['__count', 'ctn:sum', 't_qty:sum', 't_cmb:sum', 't_weight:sum'])
        rows = [{
            'date': _date(day),
            'items': count,
            'ctn': _qty(ctn),
            'total_pcs': _qty(pcs),
            'total_cbm': _qty(cbm),
            'total_weight_kg': _qty(weight),
        } for day, count, ctn, pcs, cbm, weight in groups]
        return sorted(rows, key=lambda r: r['date'] or '', reverse=True)

    @api.model
    def receipt_detail(self, user, receipt_id, include_items=True):
        receipt = self._own_receipt(user, receipt_id)
        if not receipt:
            return None
        data = self._receipt_summaries(receipt)[0]
        data['item_count'] = len(receipt.freight_receipt_ids)
        data['received_dates'] = self._received_dates(receipt)
        if include_items:
            # Older app builds read every item here. New builds pass items=0 and
            # page through /receipts/<id>/items instead (receipts can hold 1,000+ items).
            data['items'] = [self._receipt_item(line) for line in receipt.freight_receipt_ids]
        deliveries = self.env['freight.delivery'].sudo().browse(data['delivery_ids'])
        data['deliveries'] = [{
            'id': d.id,
            'container_no': d.container_no,
            'status': self._delivery_status(d),
            'expected_date': _date(d.expected_date),
        } for d in deliveries]
        return data

    @api.model
    def receipt_items(self, user, receipt_id, date_from=None, date_to=None, search=None, offset=0, limit=50):
        receipt = self._own_receipt(user, receipt_id)
        if not receipt:
            return None
        try:
            offset = max(int(offset or 0), 0)
            limit = min(max(int(limit or 50), 1), ITEMS_MAX_LIMIT)
        except (TypeError, ValueError):
            offset, limit = 0, 50
        date_from, date_to = _date_range(date_from, date_to)
        domain = [('receipt_id', '=', receipt.id)]
        if date_from:
            domain.append(('receiver_date', '>=', date_from))
        if date_to:
            domain.append(('receiver_date', '<=', date_to))
        if search and search.strip():
            term = search.strip()
            domain += ['|', '|', ('product_id.name', 'ilike', term), ('model', 'ilike', term), ('reference', 'ilike', term)]
        Line = self.env['freight.receipt.line'].sudo()
        totals = Line._read_group(domain, [], ['__count', 'ctn:sum', 't_qty:sum', 't_cmb:sum', 't_weight:sum'])[0]
        lines = Line.search(domain, offset=offset, limit=limit, order='receiver_date desc, id asc')
        return {
            'receipt': {'id': receipt.id, 'reference': receipt.name or str(receipt.id)},
            'items': [self._receipt_item(line) for line in lines],
            'total': totals[0],
            'totals': {
                'ctn': _qty(totals[1]),
                'total_pcs': _qty(totals[2]),
                'total_cbm': _qty(totals[3]),
                'total_weight_kg': _qty(totals[4]),
            },
            'date_from': _date(date_from),
            'date_to': _date(date_to),
            'offset': offset,
            'limit': limit,
        }

    # ------------------------------------------------------------------
    # Deliveries
    # ------------------------------------------------------------------
    @api.model
    def _delivery_status(self, delivery):
        return {'code': delivery.state, 'label': DELIVERY_STATE_LABELS.get(delivery.state, delivery.state)}

    @api.model
    def _delivery_domain(self, partner_ids, scope='all'):
        domain = [
            ('company_id', '=', self._app_company().id),
            ('state', 'in', VISIBLE_DELIVERY_STATES),
            ('delivery_ids.receipt_id.customer_id', 'in', partner_ids),
        ]
        today = fields.Date.context_today(self)
        if scope == 'confirmed':
            domain += [('state', '=', 'confirm')]
        elif scope == 'billed':
            domain += [('state', '=', 'bill')]
        elif scope in ('on_the_way', 'active'):
            domain += ['|', ('expected_date', '=', False), ('expected_date', '>=', today)]
        elif scope == 'arriving':
            month_end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
            domain += [('expected_date', '>=', today), ('expected_date', '<=', month_end)]
        elif scope == 'past':
            domain += [('expected_date', '<', today)]
        return domain

    @api.model
    def _delivery_summary(self, delivery, partner_ids):
        own_lines = delivery.delivery_ids.filtered(lambda l: l.receipt_id.customer_id.id in partner_ids)
        return {
            'id': delivery.id,
            'reference': delivery.name,
            'container_no': delivery.container_no,
            'bl_no': delivery.bl_no,
            'from_port': delivery.source_port_id.name,
            'from_country': delivery.source_port_id.country_id.code or '',
            'to_port': delivery.destination_port_id.name,
            'to_country': delivery.destination_port_id.country_id.code or '',
            'loading_date': _date(delivery.order_date),
            'expected_date': _date(delivery.expected_date),
            'status': self._delivery_status(delivery),
            'your_ctn': _qty(sum(own_lines.mapped('ctn'))),
            'your_cbm': _qty(sum(own_lines.mapped('cbm'))),
        }

    @api.model
    def deliveries(self, user, scope='all', offset=0, limit=20):
        offset, limit = _page(offset, limit)
        if scope not in DELIVERY_SCOPES:
            scope = 'all'
        partner_ids = self._customer_partner_ids(user)
        Delivery = self.env['freight.delivery'].sudo()
        domain = self._delivery_domain(partner_ids, scope)
        total = Delivery.search_count(domain)
        records = Delivery.search(domain, offset=offset, limit=limit, order='order_date desc, id desc')
        return {
            'items': [self._delivery_summary(d, partner_ids) for d in records],
            'total': total,
            'offset': offset,
            'limit': limit,
        }

    @api.model
    def delivery_being_updated(self, user, delivery_id):
        """True when a delivery the customer was told about is back in draft for changes."""
        partner_ids = self._customer_partner_ids(user)
        delivery = self.env['freight.delivery'].sudo().search([
            ('id', '=', delivery_id),
            ('company_id', '=', self._app_company().id),
            ('state', '=', 'draft'),
            ('delivery_ids.receipt_id.customer_id', 'in', partner_ids),
        ], limit=1)
        if not delivery:
            return False
        # Confirmed before: it has a snapshot, or (older deliveries) notifications were sent for it
        return bool(delivery.app_snapshot) or bool(self.env['mgs.app.notification'].sudo().search_count([
            ('res_model', '=', 'freight.delivery'), ('res_id', '=', delivery.id)], limit=1))

    @api.model
    def delivery_detail(self, user, delivery_id):
        partner_ids = self._customer_partner_ids(user)
        delivery = self.env['freight.delivery'].sudo().search(
            [('id', '=', delivery_id)] + self._delivery_domain(partner_ids), limit=1)
        if not delivery:
            return None
        data = self._delivery_summary(delivery, partner_ids)
        goods = []
        for line in delivery.delivery_ids.filtered(lambda l: l.receipt_id.customer_id.id in partner_ids):
            goods.append({
                'receipt': {'id': line.receipt_id.id, 'reference': line.receipt_id.name or str(line.receipt_id.id)},
                'description': line.description or '',
                'ctn': _qty(line.ctn),
                'cbm': _qty(line.cbm),
                'items': [{
                    'product': p.product_id.display_name or '',
                    'model': p.model or '',
                    'ctn': _qty(p.ctn),
                    'pcs_per_ctn': _qty(p.pcs),
                    'total_pcs': _qty(p.t_qty),
                    'total_cbm': _qty(p.total_cbm),
                } for p in line.product_ids],
            })
        data['goods'] = goods
        data['invoices'] = self._invoice_summaries(self._own_invoices(partner_ids, [('delivery_id', '=', delivery.id)]))
        data['tracking'] = None  # Phase 2 (ShipsGo)
        return data

    # ------------------------------------------------------------------
    # Invoices (the customer's own posted invoices and credit notes)
    # ------------------------------------------------------------------
    @api.model
    def _own_invoices(self, partner_ids, extra_domain=()):
        """Never vendor bills, drafts, other companies or other customers."""
        return self.env['account.move'].sudo().search([
            ('company_id', '=', self._app_company().id),
            ('partner_id', 'in', partner_ids),
            ('move_type', 'in', list(INVOICE_TYPES)),
            ('state', '=', 'posted'),
            *extra_domain,
        ], order='invoice_date desc, id desc')

    @api.model
    def _invoice_summaries(self, moves):
        return [{
            'id': move.id,
            'number': move.name,
            'type': INVOICE_TYPES[move.move_type],
            'date': _date(move.invoice_date),
            'due_date': _date(move.invoice_date_due),
            'currency': self._currency_dict(move.currency_id),
            'amount_total': self._money(move.currency_id, move.amount_total),
            'amount_due': self._money(move.currency_id, move.amount_residual),
            'payment_status': {
                'code': move.payment_state,
                'label': _(PAYMENT_LABELS.get(move.payment_state, 'Not paid')),
            },
        } for move in moves]

    @api.model
    def invoice_pdf(self, user, invoice_id):
        """(filename, pdf bytes) of the customer's own invoice, or None."""
        move = self._own_invoices(self._customer_partner_ids(user), [('id', '=', invoice_id)])
        if not move:
            return None
        move = move.with_company(move.company_id)
        # The official PDF once the invoice has been sent; otherwise print it now
        # (a normal invoice print, not Odoo's "pro forma" fallback).
        official = move._get_invoice_legal_documents('pdf')
        if official:
            return official['filename'], official['content']
        # Same template choice as Odoo's own sending and portal (partner > journal > default)
        report = self.env['account.move.send'].sudo()._get_default_pdf_report_id(move)
        content, _type = self.env['ir.actions.report'].sudo().with_company(move.company_id)._render_qweb_pdf(
            report.report_name, move.ids)
        return move._get_invoice_report_filename(report=report), content

    # ------------------------------------------------------------------
    # Home
    # ------------------------------------------------------------------
    @api.model
    def dashboard(self, user):
        partner_ids = self._customer_partner_ids(user)
        Delivery = self.env['freight.delivery'].sudo()
        active = Delivery.search_count(self._delivery_domain(partner_ids, 'on_the_way'))
        arriving = Delivery.search_count(self._delivery_domain(partner_ids, 'arriving'))
        unread = self.env['mgs.app.notification'].sudo().search_count(
            [('user_id', '=', user.id), ('is_read', '=', False)])
        return {
            'customer': user.partner_id.commercial_partner_id.name,
            'balances': self.balances(user),
            'on_the_way': active,
            'active_deliveries': active,  # same value, kept for older app builds
            'arriving_this_month': arriving,  # list: GET /deliveries?scope=arriving
            'latest_receipts': self.receipts(user, limit=3)['items'],
            'unread_notifications': unread,
            'server_time': fields.Datetime.to_string(fields.Datetime.now()),
        }

    # ------------------------------------------------------------------
    # App config
    # ------------------------------------------------------------------
    @api.model
    def config(self, app_version=None):
        ICP = self.env['ir.config_parameter'].sudo()
        min_version = ICP.get_param('mgs_app.min_version', '1.0.0')
        latest_version = ICP.get_param('mgs_app.latest_version', min_version)

        def parse(v):
            try:
                return tuple(int(p) for p in str(v).strip().split('.'))
            except ValueError:
                return (0,)

        update_required = bool(app_version) and parse(app_version) < parse(min_version)
        branches = self.env['mgs.app.branch'].sudo().search_read([], ['name', 'phone', 'whatsapp', 'address'])
        return {
            'min_version': min_version,
            'latest_version': latest_version,
            'update_required': update_required,
            'update_available': bool(app_version) and parse(app_version) < parse(latest_version),
            'store_url_android': ICP.get_param('mgs_app.store_url_android', ''),
            'store_url_ios': ICP.get_param('mgs_app.store_url_ios', ''),
            'branches': [{k: b[k] or '' for k in ('name', 'phone', 'whatsapp', 'address')} for b in branches],
        }
