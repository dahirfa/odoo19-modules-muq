import json

from odoo.tests import HttpCase, tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from .common import TrojanCommon


@tagged('post_install', '-at_install')
class TestUi(TrojanCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        analytic = cls.env.ref('analytic.group_analytic_accounting')
        cls.http_manager = cls._create_user('ui_manager', cls.group_manager + analytic + cls.env.ref('account.group_account_invoice')
                                            + cls.env.ref('hr.group_hr_user'))
        cls.http_admin = cls._create_user('ui_admin', cls.group_manager + analytic + cls.env.ref('account.group_account_invoice')
                                          + cls.env.ref('hr.group_hr_user') + cls.env.ref('base.group_system'))
        cls.http_officer = cls._create_user('ui_officer', cls.group_own + analytic)
        cls.http_plain = cls._create_user('ui_plain', cls.env.ref('base.group_user'))
        cls.batch = cls._create_batch()
        cls.batch.start_load()
        cls.trip = cls._create_trip(cls.batch, cls.truck)

    def _login(self, user):
        self.authenticate(user.login, user.login + 'x' * (8 - len(user.login)))

    def _menu_actions(self, root_xmlid):
        root = self.env.ref(root_xmlid)
        menus = self.env['ir.ui.menu'].search([('id', 'child_of', root.id)])
        return menus, menus.filtered('action')

    def test_menus_visible_by_group(self):
        root = self.env.ref('mgs_transportation_trojan.dispatch_main')
        for user, visible in ((self.http_manager, True), (self.http_officer, True), (self.http_plain, False)):
            with self.subTest(user=user.login):
                self._login(user)
                menus = self.url_open('/web/webclient/load_menus').json()
                self.assertEqual(str(root.id) in menus or root.id in [m.get('id') for m in menus.values()], visible)

    def test_every_menu_action_and_view_loads(self):
        self._login(self.http_admin)
        menus, with_action = self._menu_actions('mgs_transportation_trojan.dispatch_main')
        self.assertGreaterEqual(len(with_action), 17)
        for menu in with_action:
            action = menu.action
            with self.subTest(menu=menu.complete_name):
                loaded = self.make_jsonrpc_request('/web/action/load', {'action_id': action.id})
                self.assertEqual(loaded['id'], action.id)
                model = loaded['res_model']
                views = [[False, vt] for vt in loaded['view_mode'].split(',')]
                if loaded.get('search_view_id'):
                    views.append([loaded['search_view_id'][0], 'search'])
                else:
                    views.append([False, 'search'])
                result = self.make_jsonrpc_request(f'/web/dataset/call_kw/{model}/get_views', {
                    'model': model, 'method': 'get_views', 'args': [],
                    'kwargs': {'views': views, 'options': {'load_filters': True, 'toolbar': True}},
                })
                for view_type in loaded['view_mode'].split(','):
                    self.assertIn(view_type, result['views'])
                if model != 'res.config.settings':
                    self.make_jsonrpc_request(f'/web/dataset/call_kw/{model}/web_search_read', {
                        'model': model, 'method': 'web_search_read', 'args': [],
                        'kwargs': {'domain': [], 'specification': {'display_name': {}}, 'limit': 5},
                    })

    def test_batch_and_trip_forms_read_through_rpc(self):
        self._login(self.http_manager)
        for record, view_xmlid in ((self.batch, 'load_form_view'), (self.trip, 'load_line_dispatch_form'),
                                   (self.truck, 'truck_form_view')):
            view = self.env.ref('mgs_transportation_trojan.%s' % view_xmlid)
            views = self.make_jsonrpc_request(f'/web/dataset/call_kw/{record._name}/get_views', {
                'model': record._name, 'method': 'get_views', 'args': [],
                'kwargs': {'views': [[view.id, 'form']], 'options': {}},
            })
            fields_spec = {name: {} for name in views['models'][record._name]['fields']
                           if views['models'][record._name]['fields'][name]['type'] not in ('one2many', 'many2many')}
            result = self.make_jsonrpc_request(f'/web/dataset/call_kw/{record._name}/web_read', {
                'model': record._name, 'method': 'web_read', 'args': [record.ids],
                'kwargs': {'specification': fields_spec},
            })
            self.assertEqual(result[0]['id'], record.id)

    def _call_button(self, model, method, record):
        return self.make_jsonrpc_request('/web/dataset/call_button/%s/%s' % (model, method), {
            'model': model, 'method': method, 'args': [record.ids], 'kwargs': {},
        })

    @mute_logger('odoo.http')
    def test_button_calls_through_rpc(self):
        self._login(self.http_manager)
        for method in ('view_trips', 'view_bill', 'view_invoice', 'view_debit_notes', 'view_expense'):
            with self.subTest(method=method):
                action = self._call_button('load.dispatch', method, self.batch)
                self.assertEqual(action['type'], 'ir.actions.act_window')
        with self.assertRaisesRegex(JsonRpcException, 'AccessError'):
            self._call_button('load.dispatch', 'view_cost_and_revenue_analytic', self.batch)
        self._login(self.http_admin)
        action = self._call_button('load.dispatch', 'view_cost_and_revenue_analytic', self.batch)
        self.assertEqual(action['res_model'], 'account.analytic.line')
        self._login(self.http_manager)
        self.make_jsonrpc_request('/web/dataset/call_button/load.line.dispatch/dispatch_trip', {
            'model': 'load.line.dispatch', 'method': 'dispatch_trip', 'args': [self.trip.ids], 'kwargs': {},
        })
        self.assertEqual(self.trip.state, 'dispatched')

    @mute_logger('odoo.http')
    def test_menus_requiring_extra_rights(self):
        transport_only = self._create_user('ui_transport_only', self.group_manager + self.env.ref('analytic.group_analytic_accounting'))
        self._login(transport_only)
        menus = self.url_open('/web/webclient/load_menus').json()
        for xmlid in ('configutation', 'driver_menu'):
            self.assertNotIn(str(self.env.ref('mgs_transportation_trojan.%s' % xmlid).id), menus)
        self.assertIn(str(self.env.ref('mgs_transportation_trojan.truck_menu').id), menus)
        self._login(self.http_admin)
        menus = self.url_open('/web/webclient/load_menus').json()
        for xmlid in ('configutation', 'driver_menu'):
            self.assertIn(str(self.env.ref('mgs_transportation_trojan.%s' % xmlid).id), menus)
        self._login(transport_only)
        with self.assertRaisesRegex(JsonRpcException, 'AccessError'):
            self.make_jsonrpc_request('/web/dataset/call_kw/res.config.settings/get_views', {
                'model': 'res.config.settings', 'method': 'get_views', 'args': [],
                'kwargs': {'views': [[False, 'form']], 'options': {}},
            })
        with self.assertRaisesRegex(JsonRpcException, 'RedirectWarning'):
            self.make_jsonrpc_request('/web/dataset/call_kw/hr.employee/get_views', {
                'model': 'hr.employee', 'method': 'get_views', 'args': [],
                'kwargs': {'views': [[False, 'list']], 'options': {}},
            })

    def test_settings_view_loads(self):
        self.env.user.group_ids += self.env.ref('base.group_system')
        self._login(self.http_admin)
        result = self.make_jsonrpc_request('/web/dataset/call_kw/res.config.settings/get_views', {
            'model': 'res.config.settings', 'method': 'get_views', 'args': [],
            'kwargs': {'views': [[False, 'form']], 'options': {}},
        })
        self.assertIn('transport_product_id', result['views']['form']['arch'])
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.transport_product_id, self.transport_product)
        other = self.env['product.product'].create({'name': 'Other Transport', 'type': 'service'})
        settings.transport_product_id = other
        settings.execute()
        self.assertEqual(self.env.company.transport_product_id, other)
        params = self.env['ir.config_parameter'].sudo()
        self.assertEqual(params.get_param('mgs_transportation_trojan.transport_product_id'), str(other.id))
        self.assertEqual(params.get_param('mgs_transportation_trojan.transport_analytic_plan_id'), str(self.plan.id))

    def test_report_routes(self):
        self._login(self.http_manager)
        response = self.url_open('/report/html/mgs_transportation_trojan.quoation_template_mgs/%s' % self.batch.id)
        self.assertEqual(response.status_code, 200)
        self.assertIn('Confirmation of LTA Rates', response.text)

        wizard = self.env['mgs_transportation_trojan.truck_statement.wizard'].create({
            'batch_id': self.batch.id, 'truck_id': self.truck.id,
        })
        action = wizard.confirm()
        response = self.url_open('/report/html/mgs_transportation_trojan.truck_statement/%s' % wizard.id, params={
            'options': json.dumps(action['data']),
            'context': json.dumps({'active_model': wizard._name, 'active_id': wizard.id, 'active_ids': wizard.ids}),
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('Truck Statement', response.text)
        self.assertIn(self.trip.name, response.text)

        response = self.url_open('/report/pdf/mgs_transportation_trojan.quoation_template_mgs/%s' % self.batch.id)
        self.assertEqual(response.status_code, 200)

    def test_web_client_action_url(self):
        self._login(self.http_manager)
        response = self.url_open('/odoo/action-mgs_transportation_trojan.load_list_action')
        self.assertEqual(response.status_code, 200)
