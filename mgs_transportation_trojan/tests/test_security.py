from lxml import etree

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import TrojanCommon

MODULE_MODELS = [
    'truck.dispatch', 'truck_type.dispatch', 'make.dispatch', 'ifta.dispatch', 'city.dispatch', 'load.dispatch',
    'trailer.dispatch', 'trailer_type.dispatch', 'load.line.dispatch', 'mgs_transportation_trojan.truck_statement.wizard',
    'mgs.transportation.trojan.sections', 'mgs.transportation.trojan.sub.sections', 'mgs.quoation.types',
    'mgs.batch.quotation.line',
]


@tagged('post_install', '-at_install')
class TestSecurity(TrojanCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        analytic = cls.env.ref('analytic.group_analytic_accounting')
        cls.officer_own = cls._create_user('sec_own', cls.group_own + analytic)
        cls.officer_own_2 = cls._create_user('sec_own2', cls.group_own + analytic)
        cls.officer_all = cls._create_user('sec_all', cls.group_all + analytic)
        cls.finance = cls._create_user('sec_finance', cls.group_finance + analytic)
        cls.manager = cls._create_user('sec_manager', cls.group_manager + analytic)
        cls.manager_multi = cls._create_user('sec_manager_multi', cls.group_manager + analytic,
                                             companies=cls.company + cls.company_2)
        cls.plain_user = cls._create_user('sec_plain', cls.env.ref('base.group_user'))

        cls.truck_c2 = cls.env['truck.dispatch'].with_company(cls.company_2).create({'name': 'SO-TRUCK', 'company_id': cls.company_2.id})
        cls.batch_c2 = cls._create_batch(env=cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company_2.id])))
        cls.trip_c2 = cls._create_trip(cls.batch_c2, cls.truck_c2, env=cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company_2.id])))

    def test_group_hierarchy(self):
        privilege = self.env.ref('mgs_transportation_trojan.res_groups_privilege_transportation')
        self.assertEqual((self.group_own | self.group_all | self.group_finance | self.group_manager).privilege_id, privilege)
        self.assertEqual(privilege.category_id, self.env.ref('mgs_transportation_trojan.module_category_transportation'))
        self.assertIn(self.group_own, self.group_manager.all_implied_ids)
        self.assertIn(self.group_all, self.group_finance.all_implied_ids)
        self.assertIn(self.env.ref('base.group_user'), self.group_own.all_implied_ids)
        self.assertTrue(self.manager.has_group('mgs_transportation_trojan.group_dispatching_finance_user'))
        self.assertFalse(self.officer_all.has_group('mgs_transportation_trojan.group_dispatching_finance_user'))

    def test_model_access_per_group(self):
        for user in (self.officer_own, self.officer_all, self.finance, self.manager):
            for model in MODULE_MODELS:
                for operation in ('read', 'write', 'create', 'unlink'):
                    with self.subTest(user=user.login, model=model, op=operation):
                        self.assertTrue(self.env[model].with_user(user).has_access(operation))
        for model in MODULE_MODELS:
            with self.subTest(model=model):
                self.assertFalse(self.env[model].with_user(self.plain_user).has_access('read'))
        for model in ('trips.switch.wizard', 'load.line.dispatch.switch'):
            self.assertTrue(self.env[model].with_user(self.plain_user).has_access('create'))

    def test_own_document_officer_only_sees_own_batches_and_trips(self):
        own_batch = self._create_batch(env=self.env(user=self.officer_own))
        own_trip = self._create_trip(own_batch, self.truck, env=self.env(user=self.officer_own))
        other_batch = self._create_batch()
        other_trip = self._create_trip(other_batch, self.truck)

        Batch = self.env['load.dispatch'].with_user(self.officer_own)
        Trip = self.env['load.line.dispatch'].with_user(self.officer_own)
        self.assertEqual(Batch.search([]), own_batch)
        self.assertEqual(Trip.search([]), own_trip)
        with self.assertRaises(AccessError):
            other_batch.with_user(self.officer_own).read(['name'])
        with self.assertRaises(AccessError):
            other_trip.with_user(self.officer_own).write({'tons': 1.0})
        self.assertFalse(self.env['load.dispatch'].with_user(self.officer_own_2).search([('id', '=', own_batch.id)]))
        own_batch.with_user(self.officer_own).write({'reference': 'EDITED'})
        self.assertEqual(own_batch.reference, 'EDITED')
        self.assertIn(self.truck, self.env['truck.dispatch'].with_user(self.officer_own).search([]))

    def test_all_document_roles_see_all_company_batches(self):
        own_batch = self._create_batch(env=self.env(user=self.officer_own))
        other_batch = self._create_batch()
        for user in (self.officer_all, self.finance, self.manager):
            with self.subTest(user=user.login):
                batches = self.env['load.dispatch'].with_user(user).search([])
                self.assertIn(own_batch, batches)
                self.assertIn(other_batch, batches)
                self.assertNotIn(self.batch_c2, batches)

    def test_multi_company_isolation(self):
        for user in (self.officer_own, self.officer_all, self.finance, self.manager):
            for record in (self.truck_c2, self.batch_c2, self.trip_c2):
                with self.subTest(user=user.login, model=record._name), self.assertRaises(AccessError):
                    record.with_user(user).read(['name'])
        multi_env = self.env(user=self.manager_multi, context=dict(self.env.context, allowed_company_ids=[self.company.id]))
        self.assertNotIn(self.batch_c2, multi_env['load.dispatch'].search([]))
        multi_env = self.env(user=self.manager_multi, context=dict(self.env.context, allowed_company_ids=[self.company.id, self.company_2.id]))
        self.assertIn(self.batch_c2, multi_env['load.dispatch'].search([]))
        self.assertIn(self.truck_c2, multi_env['truck.dispatch'].search([]))
        self.assertEqual(self.batch_c2.analytic_acc_id.name, self.batch_c2.name)

    def test_unlink_restricted_to_manager(self):
        batch = self._create_batch()
        trip = self._create_trip(batch, self.truck)
        for user in (self.officer_own, self.officer_all, self.finance):
            for record in (trip, batch):
                with self.subTest(user=user.login, model=record._name), self.assertRaisesRegex(UserError, 'not allowed'):
                    record.with_user(user).unlink()
        own_batch = self._create_batch(env=self.env(user=self.officer_own))
        with self.assertRaisesRegex(UserError, 'not allowed'):
            own_batch.with_user(self.officer_own).unlink()
        trip.with_user(self.manager).unlink()
        batch.with_user(self.manager).unlink()
        self.assertFalse(trip.exists())
        self.assertFalse(batch.exists())

    def test_officer_without_analytic_rights_cannot_create_batch(self):
        officer = self._create_user('sec_no_analytic', self.group_all)
        with self.assertRaises(AccessError):
            self._create_batch(env=self.env(user=officer))
        with self.assertRaises(AccessError):
            self.env['truck.dispatch'].with_user(officer).create({'name': 'NA-TRUCK'})

    def _form_arch(self, user, model, view_xmlid):
        view = self.env.ref(view_xmlid)
        arch = self.env[model].with_user(user).get_views([(view.id, 'form')])['views']['form']['arch']
        return etree.fromstring(arch)

    def test_finance_only_ui_elements(self):
        finance_buttons = ['create_invoice', 'create_vendor_bills', 'view_expense', 'view_bill', 'view_debit_notes',
                           'view_invoice', 'view_cost_and_revenue_analytic']
        for user, visible in ((self.officer_own, False), (self.officer_all, False), (self.finance, True), (self.manager, True)):
            arch = self._form_arch(user, 'load.dispatch', 'mgs_transportation_trojan.load_form_view')
            for name in finance_buttons:
                with self.subTest(user=user.login, button=name):
                    self.assertEqual(bool(arch.xpath("//button[@name='%s']" % name)), visible)
            trip_arch = self._form_arch(user, 'load.line.dispatch', 'mgs_transportation_trojan.load_line_dispatch_form')
            for name in ('trip_to_batch_rate', 'subcontractor_rate_type', 'subcontractor_rate', 'subcontractor_fixed_amount'):
                with self.subTest(user=user.login, field=name):
                    self.assertEqual(bool(trip_arch.xpath("//field[@name='%s']" % name)), visible)

    def test_officer_full_trip_workflow(self):
        env = self.env(user=self.officer_own)
        batch = self._create_batch(env=env)
        batch.start_load()
        trip = self._create_trip(batch, self.truck, env=env)
        self._complete(trip)
        self.assertEqual(trip.state, 'completed')
        wizard = env['trips.switch.wizard'].with_context(active_id=trip.id).create({'truck_id': self.truck_switch.id, 'distance': 5.0})
        wizard.create_switch()
        self.assertEqual(len(trip.switch_ids), 1)
        batch.close_load()
        self.assertEqual(batch.state, 'closed')
