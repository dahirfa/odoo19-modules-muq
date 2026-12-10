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
STATEMENT_MAX_LINES = 2000
DELIVERY_STATE_LABELS = {'confirm': 'Confirmed', 'bill': 'Billed'}
PROFILE_FIELDS = {'phone': 32, 'street': 128, 'street2': 128, 'city': 64}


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
                    raise ValueError(_('%(field)s is too long (max %(max)s characters).', field=key, max=max_len))
                vals[key] = value or False
        if not vals:
            raise ValueError(_('Nothing to update. Allowed fields: %s', ', '.join(PROFILE_FIELDS)))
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
            if not currency:
                raise ValueError(_('Unknown currency %s', currency_code))
        else:
            company_currency = self._app_company().currency_id
            currency = company_currency if (company_currency in currencies or not currencies) else currencies[0]

        date_to = fields.Date.to_date(date_to) if date_to else fields.Date.context_today(self)
        date_from = fields.Date.to_date(date_from) if date_from else date_to - timedelta(days=90)
        if date_from > date_to:
            raise ValueError(_('date_from must be on or before date_to.'))

        domain = base + [('currency_id', '=', currency.id)]
        opening = AML._read_group(domain + [('date', '<', date_from)], [], ['amount_currency:sum'])[0][0] or 0.0
        rows = AML.search_read(
            domain + [('date', '>=', date_from), ('date', '<=', date_to)],
            ['date', 'move_name', 'name', 'ref', 'move_type', 'amount_currency'],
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
        if search:
            domain.append(('name', 'ilike', search.strip()))
        if date_from:
            domain.append(('freight_receipt_ids.receiver_date', '>=', fields.Date.to_date(date_from)))
        if date_to:
            domain.append(('freight_receipt_ids.receiver_date', '<=', fields.Date.to_date(date_to)))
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
    def receipt_detail(self, user, receipt_id):
        receipt = self.env['freight.receipts'].sudo().search([
            ('id', '=', receipt_id),
            ('company_id', '=', self._app_company().id),
            ('customer_id', 'in', self._customer_partner_ids(user)),
        ], limit=1)
        if not receipt:
            return None
        data = self._receipt_summaries(receipt)[0]
        data['items'] = [{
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
        } for line in receipt.freight_receipt_ids]
        deliveries = self.env['freight.delivery'].sudo().browse(data['delivery_ids'])
        data['deliveries'] = [{
            'id': d.id,
            'container_no': d.container_no,
            'status': self._delivery_status(d),
            'expected_date': _date(d.expected_date),
        } for d in deliveries]
        return data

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
        if scope == 'active':
            domain += ['|', ('expected_date', '=', False), ('expected_date', '>=', today)]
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
        if scope not in ('all', 'active', 'past'):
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
        data['tracking'] = None  # Phase 2 (ShipsGo)
        return data

    # ------------------------------------------------------------------
    # Home
    # ------------------------------------------------------------------
    @api.model
    def dashboard(self, user):
        partner_ids = self._customer_partner_ids(user)
        Delivery = self.env['freight.delivery'].sudo()
        today = fields.Date.context_today(self)
        month_end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
        active = Delivery.search_count(self._delivery_domain(partner_ids, 'active'))
        arriving = Delivery.search_count(self._delivery_domain(partner_ids) + [
            ('expected_date', '>=', today), ('expected_date', '<=', month_end)])
        unread = self.env['mgs.app.notification'].sudo().search_count(
            [('user_id', '=', user.id), ('is_read', '=', False)])
        return {
            'customer': user.partner_id.commercial_partner_id.name,
            'balances': self.balances(user),
            'active_deliveries': active,
            'arriving_this_month': arriving,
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
