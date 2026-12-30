import json
import re
from datetime import timedelta
from unittest.mock import patch

from odoo.exceptions import UserError

from odoo import fields
from odoo.tests import HttpCase, tagged

PREFIX = '/api/app/v1'


@tagged('post_install', '-at_install')
class TestCustomerAppApi(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env['ir.config_parameter'].sudo().set_param('auth_totp.policy', False)
        env.company.analytic_plan_id = env['account.analytic.plan'].create({'name': 'Freight'})
        country = env.ref('base.so')
        cls.port_from = env['freight.port'].create({'name': 'Guangzhou', 'country_id': env.ref('base.cn').id})
        cls.port_to = env['freight.port'].create({'name': 'Mogadishu', 'country_id': country.id})
        cls.shipper = env['res.partner'].create({'name': 'Shipper'})
        cls.vendor = env['res.partner'].create({'name': 'Shipping Line'})
        cls.product = env['product.template'].create({'name': 'Sofa set'})

        portal = env.ref('base.group_portal')
        cls.cust_a = env['res.partner'].create({'name': 'Customer A Ltd', 'is_company': True})
        cls.cust_b = env['res.partner'].create({'name': 'Customer B Ltd', 'is_company': True})
        cls.user_a = env['res.users'].create({
            'name': 'Ali A', 'login': 'a@example.com', 'email': 'a@example.com',
            'password': 'Customer-A-pass1', 'group_ids': [(6, 0, [portal.id])],
        })
        cls.user_a.partner_id.parent_id = cls.cust_a
        cls.user_b = env['res.users'].create({
            'name': 'Bilan B', 'login': 'b@example.com', 'email': 'b@example.com',
            'password': 'Customer-B-pass1', 'group_ids': [(6, 0, [portal.id])],
        })
        cls.user_b.partner_id.parent_id = cls.cust_b

        Receipt = env['freight.receipts']
        cls.rec_a = Receipt.create({
            'name': 'REC/A/1', 'customer_id': cls.cust_a.id,
            'freight_receipt_ids': [(0, 0, {
                'product_id': cls.product.id, 'ctn': 10, 'pcs': 3,
                'length': 100, 'width': 50, 'height': 40, 'weight_kg': 20})],
        })
        cls.rec_b = Receipt.create({
            'name': 'REC/B/1', 'customer_id': cls.cust_b.id,
            'freight_receipt_ids': [(0, 0, {
                'product_id': cls.product.id, 'ctn': 5, 'pcs': 2,
                'length': 100, 'width': 100, 'height': 100, 'weight_kg': 30})],
        })

        def delivery(container, receipts, state):
            d = env['freight.delivery'].create({
                'container_no': container, 'bl_no': 'BL-' + container,
                'shipper_id': cls.shipper.id, 'vendor_id': cls.vendor.id,
                'source_port_id': cls.port_from.id, 'destination_port_id': cls.port_to.id,
                'customer_rate': 123.0, 'vendor_rate': 99.0,
                'expected_date': fields.Date.add(fields.Date.today(), days=10),
                'delivery_ids': [(0, 0, {
                    'receipt_id': r.id,
                    'product_ids': [(0, 0, {'product_id': cls.product.id, 'ctn': 2, 'cbm': 0.2, 'select': True})],
                }) for r in receipts],
            })
            if state == 'confirm':
                d.action_confirm()
            return d

        # One shared container (A and B), one draft container with A only
        cls.shared = delivery('MSCU1234567', cls.rec_a | cls.rec_b, 'confirm')
        cls.draft = delivery('TGHU7654321', cls.rec_a, 'draft')

    def setUp(self):
        super().setUp()
        self._codes = iter([])
        self.sent = []
        Codes = type(self.env['mgs.app.mail.code'])
        test = self

        def fake_code(_self):
            return next(test._codes)
        self.startPatcher(patch.object(Codes, '_new_code', fake_code))
        MailMail = type(self.env['mail.mail'])
        original = MailMail.create

        def capture(model, vals_list):
            for vals in (vals_list if isinstance(vals_list, list) else [vals_list]):
                test.sent.append(dict(vals))
            return original(model, vals_list)
        self.startPatcher(patch.object(MailMail, 'create', capture))

    def _mail_text(self, mail):
        return str(mail.get('body_html') or mail.get('body') or '')

    # helpers ---------------------------------------------------------
    def _login(self, login, password):
        res = self.url_open(f'{PREFIX}/auth/login', json={'login': login, 'password': password}, method='POST')
        return res, res.json()

    def _get(self, path, **params):
        res = self.url_open(f'{PREFIX}{path}', params=params, method='GET')
        return res, res.json()

    # tests -----------------------------------------------------------
    def test_01_requires_login(self):
        res, body = self._get('/dashboard')
        self.assertEqual(res.status_code, 401)
        self.assertEqual(body['error']['code'], 'not_authenticated')

    def test_02_wrong_password(self):
        res, body = self._login('a@example.com', 'wrong')
        self.assertEqual(res.status_code, 401)
        self.assertFalse(body['ok'])

    def test_03_internal_user_refused(self):
        self.env['res.users'].create({
            'name': 'Staff', 'login': 'staff@example.com', 'password': 'Staff-pass-123',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        res, body = self._login('staff@example.com', 'Staff-pass-123')
        self.assertEqual(res.status_code, 403)
        self.assertEqual(body['error']['code'], 'not_customer')

    def test_04_login_and_dashboard(self):
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(body['data']['status'], 'authenticated')
        res, body = self._get('/dashboard')
        self.assertEqual(res.status_code, 200, body)
        data = body['data']
        self.assertEqual(data['active_deliveries'], 1)
        self.assertEqual([r['reference'] for r in data['latest_receipts']], ['REC/A/1'])

    def test_05_isolation_receipts(self):
        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get('/receipts')
        refs = [r['reference'] for r in body['data']['items']]
        self.assertEqual(refs, ['REC/A/1'])
        res, body = self._get(f'/receipts/{self.rec_b.id}')
        self.assertEqual(res.status_code, 404)
        res, body = self._get(f'/receipts/{self.rec_a.id}')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(body['data']['items'][0]['ctn'], 10)
        self.assertEqual([d['container_no'] for d in body['data']['deliveries']], ['MSCU1234567'])

    def test_06_isolation_shared_container(self):
        self._login('b@example.com', 'Customer-B-pass1')
        res, body = self._get(f'/deliveries/{self.shared.id}')
        self.assertEqual(res.status_code, 200, body)
        data = body['data']
        self.assertEqual([g['receipt']['reference'] for g in data['goods']], ['REC/B/1'])
        raw = json.dumps(data)
        self.assertNotIn('REC/A/1', raw)
        self.assertNotIn('rate', raw)
        self.assertNotIn('123.0', raw)
        self.assertNotIn('Shipping Line', raw)

    def test_07_draft_delivery_hidden(self):
        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get('/deliveries')
        self.assertEqual([d['container_no'] for d in body['data']['items']], ['MSCU1234567'])
        res, _body = self._get(f'/deliveries/{self.draft.id}')
        self.assertEqual(res.status_code, 404)

    def test_08_profile_update(self):
        self._login('a@example.com', 'Customer-A-pass1')
        res = self.url_open(f'{PREFIX}/me', json={'phone': '+252610000000', 'city': 'Mogadishu', 'name': 'Hacker'}, method='PUT')
        body = res.json()
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(body['data']['phone'], '+252610000000')
        self.assertEqual(self.user_a.partner_id.name, 'Ali A')  # name is not editable

    def _line(self, ctn, **extra):
        return (0, 0, dict({'product_id': self.product.id, 'ctn': ctn, 'pcs': 2,
                            'length': 10, 'width': 10, 'height': 10, 'weight_kg': 1}, **extra))

    def test_09_notification_on_receipt_and_read(self):
        self.env['freight.receipt.line'].search([]).write({'app_notify_pending': False})
        self.env['freight.receipts'].create({'name': 'REC/A/2', 'customer_id': self.cust_a.id,
                                             'freight_receipt_ids': [self._line(3)]})
        self.env['mgs.app.notification']._cron_notify_received_goods(quiet_minutes=0)
        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get('/notifications')
        received = [n for n in body['data']['items'] if n['title'] == 'Goods received']
        self.assertEqual(len(received), 1)
        self.assertIn('REC/A/2', received[0]['body'])
        self.assertEqual(received[0]['target']['type'], 'receipt')
        self.assertGreaterEqual(body['data']['unread'], 1)
        res = self.url_open(f'{PREFIX}/notifications/read', json={'all': True}, method='POST')
        self.assertEqual(res.json()['data']['unread'], 0)
        # customer B never sees A's notifications
        self._login('b@example.com', 'Customer-B-pass1')
        _res, body = self._get('/notifications')
        self.assertFalse([n for n in body['data']['items'] if 'REC/A/2' in (n['body'] or '')])

    def test_10_statement_matches_invoices(self):
        currency = self.env.company.currency_id
        account = self.env['account.account'].search([('account_type', '=', 'income')], limit=1)
        journal = self.env['account.journal'].search([('type', '=', 'sale')], limit=1)
        if not (account and journal):
            self.skipTest('No chart of accounts installed')
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.cust_a.id, 'journal_id': journal.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [(0, 0, {'name': 'Freight', 'quantity': 1, 'price_unit': 250.0,
                                         'account_id': account.id, 'tax_ids': [(6, 0, [])]})],
        })
        move.action_post()
        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get('/statement', currency=currency.name)
        data = body['data']
        self.assertEqual(data['closing_balance'], 250.0)
        self.assertEqual(data['lines'][-1]['balance'], 250.0)
        self._login('b@example.com', 'Customer-B-pass1')
        _res, body = self._get('/statement', currency=currency.name)
        self.assertEqual(body['data']['closing_balance'], 0.0)
        self.assertEqual(body['data']['lines'], [])

    def test_11_config_public(self):
        self.env['mgs.app.branch'].create({'name': 'Main branch', 'phone': '+252610000001'})
        res, body = self._get('/config', version='0.9.0')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(body['data']['update_required'])
        self.assertEqual(body['data']['branches'][0]['name'], 'Main branch')

    def test_12_email_code_flow(self):
        self.env['ir.config_parameter'].sudo().set_param('auth_totp.policy', 'all_required')
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(body['data']['status'], 'code_required')
        self.assertEqual(body['data']['method'], 'email')
        res, _body = self._get('/dashboard')
        self.assertEqual(res.status_code, 401)  # not signed in until the code is verified
        res = self.url_open(f'{PREFIX}/auth/verify', json={'code': '000000'}, method='POST')
        self.assertEqual(res.status_code, 401)
        code, _exp = self.user_a.sudo()._get_totp_mail_code()
        res = self.url_open(f'{PREFIX}/auth/verify', json={'code': code}, method='POST')
        self.assertEqual(res.status_code, 200, res.text)
        res, _body = self._get('/dashboard')
        self.assertEqual(res.status_code, 200)

    def test_13_other_company_excluded(self):
        """Records of another company in the same database never reach the app."""
        other = self.env['res.company'].create({'name': 'Other Company'})
        self.env['ir.config_parameter'].sudo().set_param('mgs_app.company_id', str(other.id))
        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get('/receipts')
        self.assertEqual(body['data']['items'], [])
        _res, body = self._get('/deliveries')
        self.assertEqual(body['data']['items'], [])
        res, _body = self._get(f'/receipts/{self.rec_a.id}')
        self.assertEqual(res.status_code, 404)
        self.env['ir.config_parameter'].sudo().set_param('mgs_app.company_id', str(self.env.company.id))
        _res, body = self._get('/receipts')
        self.assertEqual([r['reference'] for r in body['data']['items']], ['REC/A/1'])

    def test_14_push_token_on_login_and_devices(self):
        """The app sends its push token at sign-in and again on /devices."""
        res = self.url_open(f'{PREFIX}/auth/login', json={
            'login': 'a@example.com', 'password': 'Customer-A-pass1',
            'push_token': 'tok-a-1', 'platform': 'android', 'device_name': 'Phone', 'app_version': '1.0.0'}, method='POST')
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()['data']['status'], 'authenticated')
        res = self.url_open(f'{PREFIX}/devices', json={'push_token': 'tok-a-1', 'platform': 'ios'}, method='POST')
        self.assertEqual(res.status_code, 200, res.text)
        Device = self.env['mgs.app.device'].with_context(active_test=False)
        device = Device.search([('token', '=', 'tok-a-1')])
        self.assertEqual(len(device), 1)
        self.assertEqual((device.user_id, device.platform), (self.user_a, 'ios'))
        res = self.url_open(f'{PREFIX}/auth/logout', json={'push_token': 'tok-a-1'}, method='POST')
        self.assertEqual(res.status_code, 200, res.text)
        device.invalidate_recordset()
        self.assertFalse(device.active)

    def test_15_change_password_keeps_session(self):
        self._login('a@example.com', 'Customer-A-pass1')
        res = self.url_open(f'{PREFIX}/auth/password', json={'old_password': 'wrong', 'new_password': 'New-pass-2027'}, method='POST')
        self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(res.json()['error']['code'], 'wrong_password')
        res = self.url_open(f'{PREFIX}/auth/password', json={'old_password': 'Customer-A-pass1', 'new_password': 'New-pass-2027'}, method='POST')
        self.assertEqual(res.status_code, 200, res.text)
        res, _body = self._get('/me')
        self.assertEqual(res.status_code, 200)  # still signed in after the change
        res, _body = self._login('a@example.com', 'New-pass-2027')
        self.assertEqual(res.status_code, 200)

    def test_16_access_groups(self):
        """No group: module hidden. User: drafts only. Administrator: send."""
        from odoo.exceptions import AccessError
        Users = self.env['res.users'].with_context(no_reset_password=True)
        base_user = self.env.ref('base.group_user')
        nobody = Users.create({'name': 'Cashier', 'login': 'cashier@example.com',
                               'group_ids': [(6, 0, [base_user.id])]})
        app_user = Users.create({'name': 'App user', 'login': 'appuser@example.com',
                                 'group_ids': [(6, 0, [self.env.ref('mgs_freight_app_api.group_app_user').id])]})
        manager = Users.create({'name': 'App admin', 'login': 'appadmin@example.com',
                                'group_ids': [(6, 0, [self.env.ref('mgs_freight_app_api.group_app_manager').id])]})
        Ann = self.env['mgs.app.announcement']
        menu = self.env.ref('mgs_freight_app_api.menu_mgs_app_root')

        # no group: no menu, no access
        self.assertNotIn(menu.id, self.env['ir.ui.menu'].with_user(nobody)._visible_menu_ids())
        with self.assertRaises(AccessError):
            Ann.with_user(nobody).search([])

        # user: sees the menu, prepares drafts, cannot send or schedule
        self.assertIn(menu.id, self.env['ir.ui.menu'].with_user(app_user)._visible_menu_ids())
        draft = Ann.with_user(app_user).create({'name': 'Holiday hours', 'body': 'Closed on Friday.'})
        draft.write({'body': 'Closed on Friday and Saturday.'})
        with self.assertRaises(AccessError):
            draft.action_send_now()
        with self.assertRaises(AccessError):
            draft.write({'state': 'sent'})
        with self.assertRaises(AccessError):
            Ann.with_user(app_user).create({'name': 'x', 'body': 'y', 'state': 'scheduled'})
        with self.assertRaises(AccessError):
            self.env['mgs.app.branch'].with_user(app_user).create({'name': 'New branch'})

        # administrator: sends; afterwards the user can no longer edit it
        draft.with_user(manager).action_send_now()
        self.assertEqual(draft.state, 'sent')
        self.assertTrue(self.env['mgs.app.notification'].search_count([('announcement_id', '=', draft.id)]))
        with self.assertRaises(AccessError):
            draft.with_user(app_user).write({'body': 'changed after sending'})

    def test_17_notifications_work_for_staff_without_group(self):
        """Staff without Customer App access still trigger customer notifications."""
        nobody = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Warehouse', 'login': 'warehouse@example.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        notes = self.env['mgs.app.notification'].with_user(nobody)._notify_customers(
            self.cust_a, 'receipt', 'New receipt', 'test', 'freight.receipts', self.rec_a.id)
        self.assertEqual(notes.sudo().user_id, self.user_a)

    # 19.0.1.2.0 -------------------------------------------------------
    def test_18_delivery_status_filters(self):
        """All / Confirmed / Billed by status, and the Home 'arriving this month' list."""
        self.shared.write({'expected_date': fields.Date.today()})
        self._login('a@example.com', 'Customer-A-pass1')
        ids = lambda scope: [d['id'] for d in self._get('/deliveries', scope=scope)[1]['data']['items']]
        self.assertEqual(ids('confirmed'), [self.shared.id])
        self.assertEqual(ids('billed'), [])
        self.assertEqual(ids('arriving'), [self.shared.id])
        self.assertEqual(ids('on_the_way'), [self.shared.id])
        self.shared.write({'state': 'bill'})
        self.assertEqual(ids('confirmed'), [])
        self.assertEqual(ids('billed'), [self.shared.id])
        self.assertNotIn(self.draft.id, ids('all'))
        _res, body = self._get('/dashboard')
        self.assertEqual(body['data']['arriving_this_month'], 1)
        self.assertEqual(body['data']['on_the_way'], 1)

    def test_19_receipt_items_by_date(self):
        """Large receipts: summary by date first, items 50 at a time, date filter and search."""
        today = fields.Date.today()
        days = [fields.Date.subtract(today, days=d) for d in (0, 10, 20)]
        big = self.env['freight.receipts'].create({
            'name': 'REC/A/BIG', 'customer_id': self.cust_a.id,
            'freight_receipt_ids': [(0, 0, {
                'product_id': self.product.id, 'ctn': 1, 'pcs': 2, 'model': 'MODEL-%s' % i,
                'receiver_date': days[i % 3], 'length': 10, 'width': 10, 'height': 10, 'weight_kg': 1,
            }) for i in range(120)],
        })
        self._login('a@example.com', 'Customer-A-pass1')
        res, body = self._get(f'/receipts/{big.id}', items='0')
        self.assertEqual(res.status_code, 200, body)
        data = body['data']
        self.assertNotIn('items', data)
        self.assertEqual(data['item_count'], 120)
        self.assertEqual([r['date'] for r in data['received_dates']], [fields.Date.to_string(d) for d in days])
        self.assertEqual([r['items'] for r in data['received_dates']], [40, 40, 40])

        _res, body = self._get(f'/receipts/{big.id}/items')
        self.assertEqual((body['data']['total'], len(body['data']['items'])), (120, 50))
        self.assertEqual(body['data']['items'][0]['date'], fields.Date.to_string(days[0]))
        _res, body = self._get(f'/receipts/{big.id}/items', offset=100)
        self.assertEqual(len(body['data']['items']), 20)
        day = fields.Date.to_string(days[1])
        _res, body = self._get(f'/receipts/{big.id}/items', date_from=day, date_to=day)
        self.assertEqual(body['data']['total'], 40)
        self.assertEqual(body['data']['totals']['ctn'], 40)
        _res, body = self._get(f'/receipts/{big.id}/items', search='MODEL-119')
        self.assertEqual([i['model'] for i in body['data']['items']], ['MODEL-119'])
        # older app builds still get every item in the detail
        _res, body = self._get(f'/receipts/{big.id}')
        self.assertEqual(len(body['data']['items']), 120)

        # customer B never sees A's receipt items
        self._login('b@example.com', 'Customer-B-pass1')
        res, body = self._get(f'/receipts/{big.id}/items')
        self.assertEqual(res.status_code, 404)
        self.assertEqual(body['error']['message'], 'This receipt is no longer available.')

    def _invoice(self, partner, delivery, move_type='out_invoice', post=True, amount=100.0):
        account = self.env['account.account'].search(
            [('account_type', '=', 'income' if move_type.startswith('out') else 'expense')], limit=1)
        journal = self.env['account.journal'].search(
            [('type', '=', 'sale' if move_type.startswith('out') else 'purchase')], limit=1)
        if not (account and journal):
            self.skipTest('No chart of accounts installed')
        move = self.env['account.move'].create({
            'move_type': move_type, 'partner_id': partner.id, 'journal_id': journal.id,
            'invoice_date': fields.Date.today(), 'delivery_id': delivery.id,
            'invoice_line_ids': [(0, 0, {'name': 'Freight', 'quantity': 1, 'price_unit': amount,
                                         'account_id': account.id, 'tax_ids': [(6, 0, [])]})],
        })
        if post:
            move.action_post()
        return move

    def test_20_delivery_invoices_own_only(self):
        """A shared container's invoices: each customer sees only their own posted invoices."""
        inv_a = self._invoice(self.cust_a, self.shared, amount=250.0)
        inv_b = self._invoice(self.cust_b, self.shared, amount=999.0)
        draft_a = self._invoice(self.cust_a, self.shared, post=False)
        bill = self._invoice(self.vendor, self.shared, move_type='in_invoice', amount=77.0)

        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get(f'/deliveries/{self.shared.id}')
        invoices = body['data']['invoices']
        self.assertEqual([i['id'] for i in invoices], [inv_a.id])
        self.assertEqual(invoices[0]['amount_total'], 250.0)
        self.assertEqual(invoices[0]['payment_status']['label'], 'Not paid')
        raw = json.dumps(body['data'])
        self.assertNotIn('999', raw)
        self.assertNotIn(bill.name or 'no-bill-name', raw)

        res = self.url_open(f'{PREFIX}/invoices/{inv_a.id}/pdf')
        self.assertEqual(res.status_code, 200, res.text[:300])
        self.assertEqual(res.headers['Content-Type'], 'application/pdf')
        for other in (inv_b, draft_a, bill):
            res = self.url_open(f'{PREFIX}/invoices/{other.id}/pdf')
            self.assertEqual(res.status_code, 404, other.move_type)

        # the statement links the invoice line to the same PDF
        _res, body = self._get('/statement', currency=inv_a.currency_id.name)
        self.assertIn(inv_a.id, [line['invoice_id'] for line in body['data']['lines']])

        self._login('b@example.com', 'Customer-B-pass1')
        _res, body = self._get(f'/deliveries/{self.shared.id}')
        self.assertEqual([i['id'] for i in body['data']['invoices']], [inv_b.id])
        res = self.url_open(f'{PREFIX}/invoices/{inv_a.id}/pdf')
        self.assertEqual(res.status_code, 404)

    def test_21_plain_messages(self):
        """Errors are written for customers, never Python or Odoo internals."""
        self._login('a@example.com', 'Customer-A-pass1')
        res, body = self._get('/statement', date_from='31-12-2026')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(body['error']['message'], 'The start date is not a valid date.')
        res, body = self._get('/receipts', date_from='2026-12-31', date_to='2026-01-01')
        self.assertEqual(body['error']['message'], 'The start date must be on or before the end date.')
        res = self.url_open(f'{PREFIX}/me', json={'phone': '1' * 40}, method='PUT')
        self.assertEqual(res.json()['error']['message'], 'Phone number is too long. Use at most 32 characters.')
        res = self.url_open(f'{PREFIX}/me', json={}, method='PUT')
        self.assertEqual(res.json()['error']['message'], 'There are no changes to save.')
        res, body = self._get('/receipts', offset='abc')
        self.assertEqual(res.status_code, 200)  # bad paging falls back to the first page

    # 19.0.1.3.0 -------------------------------------------------------
    def test_22_goods_received_once_per_receipt(self):
        """Items added to an existing receipt notify once per data-entry session."""
        Notification = self.env['mgs.app.notification']
        self.env['freight.receipt.line'].search([]).write({'app_notify_pending': False})
        received = lambda user: Notification.search([('user_id', '=', user.id), ('title', '=', 'Goods received')])

        self.rec_a.write({'freight_receipt_ids': [self._line(4), self._line(6)]})
        Notification._cron_notify_received_goods(quiet_minutes=10)
        self.assertFalse(received(self.user_a), 'waits while staff may still be adding items')

        Notification._cron_notify_received_goods(quiet_minutes=0)
        notes = received(self.user_a)
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes.body.startswith('2 items (10 cartons) received on'), notes.body)
        self.assertIn('REC/A/1', notes.body)
        self.assertEqual((notes.res_model, notes.res_id), ('freight.receipts', self.rec_a.id))
        self.assertFalse(received(self.user_b))

        Notification._cron_notify_received_goods(quiet_minutes=0)
        self.assertEqual(len(received(self.user_a)), 1, 'never sent twice')

        # a receipt in another company of the database never notifies app customers
        other = self.env['res.company'].create({'name': 'Tusmo Clearance (test)'})
        self.env['freight.receipts'].create({'name': 'REC/OTHER/1', 'company_id': other.id,
                                             'customer_id': self.cust_a.id, 'freight_receipt_ids': [self._line(9)]})
        Notification._cron_notify_received_goods(quiet_minutes=0)
        self.assertEqual(len(received(self.user_a)), 1)

    def test_23_delivery_reset_and_reconfirm(self):
        """Reset to draft and confirmed again: no duplicates; real changes say "Delivery updated"."""
        Notification = self.env['mgs.app.notification']

        def titles(user, delivery):
            return sorted(Notification.search([
                ('user_id', '=', user.id), ('res_model', '=', 'freight.delivery'),
                ('res_id', '=', delivery.id)]).mapped('title'))

        self.assertEqual(titles(self.user_a, self.shared), ['Delivery confirmed'])
        # like a delivery confirmed before 19.0.1.3.0: no snapshot, only past notifications
        self.shared.with_context(mgs_app_no_notify=True).write({'app_snapshot': False})
        self.shared.reset_to_draft()

        self._login('a@example.com', 'Customer-A-pass1')
        res, body = self._get(f'/deliveries/{self.shared.id}')
        self.assertEqual((res.status_code, body['error']['code']), (404, 'being_updated'))
        self.assertEqual(body['error']['message'],
                         'This delivery is being updated by Maanshiil. Please check again soon.')
        res, body = self._get(f'/deliveries/{self.draft.id}')  # never confirmed
        self.assertEqual(body['error']['code'], 'not_found')

        self.shared.action_confirm()
        self.assertEqual(titles(self.user_a, self.shared), ['Delivery confirmed'])
        self.assertEqual(titles(self.user_b, self.shared), ['Delivery confirmed'])

        new_date = fields.Date.add(fields.Date.today(), days=20)
        self.shared.write({'expected_date': new_date})
        self.assertEqual(titles(self.user_a, self.shared), ['Delivery confirmed', 'Delivery updated'])
        update = Notification.search([('user_id', '=', self.user_a.id), ('title', '=', 'Delivery updated')])
        self.assertIn(new_date.strftime('%d %b %Y'), update.body)

        # a customer added before reconfirming gets "confirmed"; the others hear nothing
        self.draft.action_confirm()
        self.assertEqual(titles(self.user_a, self.draft), ['Delivery confirmed'])
        self.draft.reset_to_draft()
        self.draft.write({'delivery_ids': [(0, 0, {
            'receipt_id': self.rec_b.id,
            'product_ids': [(0, 0, {'product_id': self.product.id, 'ctn': 1, 'cbm': 0.1, 'select': True})],
        })]})
        self.draft.action_confirm()
        self.assertEqual(titles(self.user_a, self.draft), ['Delivery confirmed'])
        self.assertEqual(titles(self.user_b, self.draft), ['Delivery confirmed'])

    def test_24_email_code_for_app_customers_only(self):
        """The switch asks the app company's customers for an email code; staff and
        other companies' portal users are unchanged, and Odoo's own policy stays off."""
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('mgs_app.company_id', str(self.env.company.id))
        portal = self.env.ref('base.group_portal')
        staff = self.env['res.users'].create({
            'name': 'Staff', 'login': 'staff@example.com', 'email': 'staff@example.com',
            'password': 'Staff-pass-123', 'group_ids': [(6, 0, [self.env.ref('base.group_user').id])],
        })
        other_co = self.env['res.company'].create({'name': 'Other Company'})
        other_partner = self.env['res.partner'].create({'name': 'Other Co Customer', 'is_company': True,
                                                        'company_id': other_co.id})
        outsider = self.env['res.users'].create({
            'name': 'Outsider', 'login': 'o@example.com', 'email': 'o@example.com',
            'password': 'Outsider-pass1', 'group_ids': [(6, 0, [portal.id])],
            'company_id': other_co.id, 'company_ids': [(6, 0, [other_co.id])],
        })
        outsider.partner_id.parent_id = other_partner
        # A customer of the app company with no receipts yet: their contact belongs to it
        new_cust = self.env['res.partner'].create({'name': 'New Customer', 'is_company': True,
                                                   'company_id': self.env.company.id})
        newcomer = self.env['res.users'].create({
            'name': 'Newcomer', 'login': 'n@example.com', 'email': 'n@example.com',
            'password': 'Newcomer-pass1', 'group_ids': [(6, 0, [portal.id])],
        })
        newcomer.partner_id.parent_id = new_cust

        # Switch off (default): nobody gets a code
        self.assertFalse(ICP.get_param('auth_totp.policy'))
        for user in (self.user_a, newcomer, outsider, staff):
            self.assertIsNone(user._mfa_type(), user.login)
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(body['data']['status'], 'authenticated', body)
        self.url_open(f'{PREFIX}/auth/logout', json={}, method='POST')

        # Switch on
        ICP.set_param('mgs_app.customer_email_code', 'True')
        self.assertEqual(self.user_a._mfa_type(), 'totp_mail')     # has receipts
        self.assertEqual(self.user_b._mfa_type(), 'totp_mail')
        self.assertEqual(newcomer._mfa_type(), 'totp_mail')        # contact of the app company
        self.assertIsNone(outsider._mfa_type())                    # other company's portal user
        self.assertIsNone(staff._mfa_type())                       # staff unchanged
        self.assertEqual(self.user_a._mfa_url(), '/web/login/totp')  # website asks too (one account)

        # Full app flow: code email sent, no extra "new device" email, wrong code refused, right code works
        Mail = self.env['mail.mail'].sudo()
        before = Mail.search([]).ids
        self._codes = iter(['424242'])
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(body['data']['status'], 'code_required', body)
        self.assertEqual(body['data']['method'], 'email')
        res, _body = self._get('/dashboard')
        self.assertEqual(res.status_code, 401)
        new_mails = Mail.search([('id', 'not in', before)])
        self.assertFalse(new_mails.filtered(lambda m: 'New Connection' in (m.subject or '')))
        res = self.url_open(f'{PREFIX}/auth/verify', json={'code': '000000'}, method='POST')
        self.assertEqual(res.status_code, 401, res.text)
        res = self.url_open(f'{PREFIX}/auth/verify', json={'code': '424242'}, method='POST')
        self.assertEqual(res.status_code, 200, res.text)
        res, _body = self._get('/dashboard')
        self.assertEqual(res.status_code, 200)
        self.url_open(f'{PREFIX}/auth/logout', json={}, method='POST')
        self.env['mgs.app.mail.code'].sudo().search([]).unlink()

        # Website login form: the app customer is sent to the code page,
        # the other company's portal user and staff are signed straight in
        def web_login(login, password):
            self.url_open('/web/session/logout')
            page = self.url_open('/web/login').text
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
            return self.url_open('/web/login', data={'login': login, 'password': password, 'csrf_token': csrf},
                                 allow_redirects=False)
        res = web_login('a@example.com', 'Customer-A-pass1')
        self.assertIn('/web/login/totp', res.headers.get('Location', ''))
        for login, password in (('o@example.com', 'Outsider-pass1'), ('staff@example.com', 'Staff-pass-123')):
            res = web_login(login, password)
            self.assertEqual(res.status_code, 303, login)
            self.assertNotIn('/web/login', res.headers.get('Location', ''), login)

    def test_25_code_wait_expiry_single_use(self):
        """App customers: a new code each time, 60 s between sends, valid 10 minutes, usable once."""
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('mgs_app.company_id', str(self.env.company.id))
        ICP.set_param('mgs_app.customer_email_code', 'True')
        Codes = self.env['mgs.app.mail.code'].sudo()
        self._codes = iter(['111111', '222222', '333333', '444444'])

        def verify(code):
            res = self.url_open(f'{PREFIX}/auth/verify', json={'code': code}, method='POST')
            return res, res.json()

        def resend():
            res = self.url_open(f'{PREFIX}/auth/resend', json={}, method='POST')
            return res, res.json()

        # Sign-in sends the first code; the email carries it and says 10 minutes
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(body['data']['status'], 'code_required', body)
        self.assertEqual(body['data']['resend_after'], 60)
        self.assertEqual(body['data']['expires_in'], 600)
        self.assertEqual(len(self.sent), 1)
        text = self._mail_text(self.sent[0])
        self.assertIn('111111', text)
        self.assertIn('10 minutes', text)
        self.assertEqual(self.sent[0].get('email_to'), 'a@example.com')

        # Resend straight away: refused with the seconds to wait, nothing sent
        res, body = resend()
        self.assertEqual(res.status_code, 429, body)
        self.assertEqual(body['error']['code'], 'resend_wait')
        self.assertTrue(0 < body['error']['retry_after'] <= 60)
        self.assertEqual(len(self.sent), 1)

        # Signing in again within the minute: no new email, the first code still works
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(body['data']['status'], 'code_required', body)
        self.assertTrue(0 < body['data']['resend_after'] <= 60)
        self.assertEqual(len(self.sent), 1)

        # After the minute: a new code, and the old one stops working
        Codes.search([]).write({'sent_at': fields.Datetime.now() - timedelta(seconds=61)})
        res, body = resend()
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(body['data']['resend_after'], 60)
        self.assertEqual(len(self.sent), 2)
        self.assertIn('222222', self._mail_text(self.sent[1]))
        res, body = verify('111111')
        self.assertEqual(res.status_code, 401, body)
        self.assertEqual(body['error']['code'], 'invalid_code')

        # Expired after 10 minutes
        Codes.search([]).write({'expires_at': fields.Datetime.now() - timedelta(seconds=1)})
        res, body = verify('222222')
        self.assertEqual(res.status_code, 400, body)
        self.assertEqual(body['error']['code'], 'code_expired')

        # A fresh code works once
        res, body = resend()
        self.assertEqual(res.status_code, 200, body)
        res, body = verify('333333')
        self.assertEqual(res.status_code, 200, body)
        self.assertFalse(Codes.search([]))
        self.url_open(f'{PREFIX}/auth/logout', json={}, method='POST')
        res, body = self._login('a@example.com', 'Customer-A-pass1')   # sends 444444
        self.assertEqual(body['data']['status'], 'code_required', body)
        res, body = verify('333333')
        self.assertEqual(res.status_code, 401, body)
        self.assertEqual(body['error']['code'], 'invalid_code')

        # Odoo's limit of wrong codes still applies (5 per hour), then 429
        codes = []
        for _i in range(5):
            res, body = verify('999999')
            codes.append(res.status_code)
        self.assertEqual(codes[-1], 429, body)
        self.assertEqual(body['error']['code'], 'too_many_requests')

        # Staff and other users keep Odoo's behaviour; nothing stored for them
        self.assertFalse(Codes.search([('user_id', '!=', self.user_a.id)]))

    def test_26_app_access_screen(self):
        """App Access: only the app company's customers, give access on the existing contact with the
        Maanshiil invitation, skip customers without an email, resend, remove; the new account sees only its data."""
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('mgs_app.company_id', str(self.env.company.id))
        ICP.set_param('mgs_app.store_url_android', 'https://play.google.com/store/apps/details?id=com.maanshiil.customer')
        Partner = self.env['res.partner']
        new_cust = Partner.create({'name': 'New Customer Co', 'is_company': True, 'email': 'orders@newcust.example'})
        no_email = Partner.create({'name': 'No Email Co', 'is_company': True})
        taken = Partner.create({'name': 'Taken Email Co', 'is_company': True, 'email': 'a@example.com'})
        other_co = self.env['res.company'].create({'name': 'Other Company'})
        outsider = Partner.create({'name': 'Other Company Customer', 'is_company': True,
                                   'email': 'x@other.example', 'company_id': other_co.id})
        for cust in (new_cust, no_email, taken):
            self.env['freight.receipts'].create({'name': 'REC/' + cust.name, 'customer_id': cust.id})

        # The screen lists the app company's customers only
        action = Partner.action_open_app_access()
        listed = Partner.search(action['domain'])
        self.assertTrue({self.cust_a, self.cust_b, new_cust, no_email, taken} <= set(listed))
        self.assertNotIn(outsider, listed)
        self.assertNotIn(self.vendor, listed)

        # Access states and filters
        self.assertEqual(self.cust_a.app_access_state, 'invited')       # portal user, never signed in
        self.assertEqual(new_cust.app_access_state, 'none')
        none_ids = Partner.search(action['domain'] + [('app_access_state', '=', 'none')]).ids
        self.assertIn(new_cust.id, none_ids)
        self.assertNotIn(self.cust_a.id, none_ids)
        self.assertIn(self.cust_a.id, Partner.search(action['domain'] + [('app_access_state', '!=', 'none')]).ids)

        # Only Customer App administrators, and only app customers
        clerk = self.env['res.users'].create({
            'name': 'Clerk', 'login': 'clerk@example.com', 'password': 'Clerk-pass-123',
            'group_ids': [(6, 0, [self.env.ref('mgs_freight_app_api.group_app_user').id])]})
        with self.assertRaises(UserError):
            new_cust.with_user(clerk).action_app_grant_access()
        with self.assertRaises(UserError):
            outsider.action_app_grant_access()

        # Give access: one account, the invitation, the others skipped with a reason
        self.sent.clear()
        result = (new_cust | no_email | taken).action_app_grant_access()
        message = result['params']['message']
        self.assertIn('New Customer Co', message)
        self.assertIn('No Email Co (no valid email)', message)
        self.assertIn('Taken Email Co', message)
        user = self.env['res.users'].search([('login', '=', 'orders@newcust.example')])
        self.assertTrue(user and user.share)
        self.assertEqual(user.partner_id, new_cust)                     # the existing contact, no copy
        self.assertEqual(user.company_id, self.env.company)
        self.assertTrue(user.has_group('base.group_portal'))
        self.assertFalse(self.env['res.users'].search([('partner_id', 'in', (no_email | taken).ids)]))
        invitations = [m for m in self.sent if 'app account' in (m.get('subject') or '')]
        self.assertEqual(len(invitations), 1)
        body = self._mail_text(invitations[0])
        self.assertIn('Set your password', body)
        self.assertIn('play.google.com', body)
        self.assertNotIn('App Store', body)                             # no iOS link set yet
        self.assertIn('orders@newcust.example', body)
        recipients = invitations[0].get('recipient_ids') or []
        to_ids = {c[1] if len(c) == 2 else None for c in recipients} | {i for c in recipients if len(c) == 3 for i in c[2]}
        self.assertTrue(new_cust.id in to_ids or 'orders@newcust.example' in (invitations[0].get('email_to') or ''),
                        invitations[0])
        new_cust.invalidate_recordset()
        self.assertEqual(new_cust.app_access_state, 'invited')

        # Giving access twice changes nothing
        result = new_cust.action_app_grant_access()
        self.assertIn('already has access', result['params']['message'])

        # Resend while invited
        self.sent.clear()
        new_cust.action_app_resend_invitation()
        self.assertEqual(len([m for m in self.sent if 'app account' in (m.get('subject') or '')]), 1)

        # The new account signs in and sees only its own data
        user.password = 'New-Cust-pass-1'
        res, body = self._login('orders@newcust.example', 'New-Cust-pass-1')
        self.assertEqual(body['data']['status'], 'authenticated', body)
        res, body = self._get('/receipts')
        refs = [r['reference'] for r in body['data']['items']]
        self.assertEqual(refs, ['REC/New Customer Co'])
        res, body = self._get(f'/receipts/{self.rec_a.id}')
        self.assertEqual(res.status_code, 404)
        self.url_open(f'{PREFIX}/auth/logout', json={}, method='POST')
        new_cust.invalidate_recordset()
        self.assertEqual(new_cust.app_access_state, 'active')
        self.assertTrue(new_cust.app_last_signin)

        # Remove access: account archived, cannot sign in; can be given again later
        new_cust.action_app_revoke_access()
        self.assertFalse(user.active)
        new_cust.invalidate_recordset()
        self.assertEqual(new_cust.app_access_state, 'none')
        res, body = self._login('orders@newcust.example', 'New-Cust-pass-1')
        self.assertEqual(res.status_code, 401, body)
        new_cust.action_app_grant_access()
        self.assertTrue(user.active)

    def test_27_store_review_account(self):
        """The store review account signs in without the email code; other customers still get it."""
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('mgs_app.company_id', str(self.env.company.id))
        ICP.set_param('mgs_app.customer_email_code', 'True')
        self.assertEqual(self.user_a._mfa_type(), 'totp_mail')
        settings = self.env['res.config.settings'].create({'mgs_app_review_user_id': self.user_a.id})
        settings.execute()
        self.assertEqual(ICP.get_param('mgs_app.review_user_id'), str(self.user_a.id))
        self.assertIsNone(self.user_a._mfa_type())
        self.assertEqual(self.user_b._mfa_type(), 'totp_mail')
        res, body = self._login('a@example.com', 'Customer-A-pass1')
        self.assertEqual(body['data']['status'], 'authenticated', body)
        self.url_open(f'{PREFIX}/auth/logout', json={}, method='POST')
        self._codes = iter(['555555'])
        res, body = self._login('b@example.com', 'Customer-B-pass1')
        self.assertEqual(body['data']['status'], 'code_required', body)

    def test_28_app_access_hand_created_customers(self):
        """A customer created by hand in the app company appears in App Access straight away
        (no receipt, sale or invoice needed); vendors, staff, sub-contacts and other companies do not."""
        ICP = self.env['ir.config_parameter'].sudo()
        company = self.env.company
        ICP.set_param('mgs_app.company_id', str(company.id))
        Partner = self.env['res.partner']
        person = Partner.create({'name': 'Walk-in Person', 'email': 'walkin@example.com', 'company_id': company.id})
        firm = Partner.create({'name': 'Hand Made Co', 'is_company': True, 'company_id': company.id})
        self.assertEqual((person | firm).mapped('customer_rank'), [0, 0])
        vendor = Partner.create({'name': 'Pure Vendor', 'is_company': True, 'company_id': company.id,
                                 'supplier_rank': 1})
        both = Partner.create({'name': 'Vendor And Customer', 'is_company': True, 'company_id': company.id,
                               'supplier_rank': 1, 'customer_rank': 1})
        child = Partner.create({'name': 'Firm Employee', 'parent_id': firm.id, 'company_id': company.id})
        staff = self.env['res.users'].create({
            'name': 'Staff Member', 'login': 'staff28@example.com', 'password': 'Staff-pass-1234',
            'company_id': company.id, 'company_ids': [(6, 0, company.ids)],
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        staff.partner_id.company_id = company
        no_company = Partner.create({'name': 'Shared Contact', 'is_company': True, 'company_id': False})
        other_co = self.env['res.company'].create({'name': 'Other Company 28'})
        outsider = Partner.create({'name': 'Other Co Contact', 'is_company': True, 'company_id': other_co.id})

        ids = set(Partner._app_customer_ids())
        for p in (person, firm, both, self.cust_a, self.cust_b):
            self.assertIn(p.id, ids, p.name)
        for p in (vendor, child, staff.partner_id, no_company, outsider, company.partner_id, other_co.partner_id):
            self.assertNotIn(p.id, ids, p.name)

        # The hand-made person can be given access right away
        result = person.action_app_grant_access()
        self.assertIn('Walk-in Person', result['params']['message'])
        user = self.env['res.users'].search([('login', '=', 'walkin@example.com')])
        self.assertTrue(user.share)
        self.assertEqual(user.partner_id, person)
        # ... and still sees nothing of other customers
        user.password = 'Walk-in-pass-1'
        res, body = self._login('walkin@example.com', 'Walk-in-pass-1')
        self.assertEqual(body['data']['status'], 'authenticated', body)
        res, body = self._get('/receipts')
        self.assertEqual(body['data']['items'], [])
        res, body = self._get(f'/receipts/{self.rec_a.id}')
        self.assertEqual(res.status_code, 404)
        # Staff cannot be given app access through the screen
        with self.assertRaises(UserError):
            staff.partner_id.action_app_grant_access()
