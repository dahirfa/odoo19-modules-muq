import json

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

    def test_09_notification_on_receipt_and_read(self):
        self.env['freight.receipts'].create({'name': 'REC/A/2', 'customer_id': self.cust_a.id})
        self._login('a@example.com', 'Customer-A-pass1')
        _res, body = self._get('/notifications')
        titles = [n['title'] for n in body['data']['items']]
        self.assertIn('New receipt REC/A/2', titles)
        self.assertGreaterEqual(body['data']['unread'], 1)
        res = self.url_open(f'{PREFIX}/notifications/read', json={'all': True}, method='POST')
        self.assertEqual(res.json()['data']['unread'], 0)
        # customer B never sees A's notifications
        self._login('b@example.com', 'Customer-B-pass1')
        _res, body = self._get('/notifications')
        self.assertNotIn('New receipt REC/A/2', [n['title'] for n in body['data']['items']])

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
