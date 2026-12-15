from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from .common import TrojanCommon


@tagged('post_install', '-at_install')
class TestMasterData(TrojanCommon):

    def test_truck_create_creates_analytic_account(self):
        self.assertTrue(self.truck.analytic_acc_id)
        self.assertEqual(self.truck.analytic_acc_id.name, 'KCA-001')
        self.assertEqual(self.truck.analytic_acc_id.plan_id, self.plan)
        self.assertEqual(self.truck.company_id, self.env.company)
        self.assertTrue(self.truck.active)
        self.assertTrue(self.truck.is_working)

    def test_truck_batch_create_gives_each_truck_its_own_account(self):
        trucks = self.env['truck.dispatch'].create([{'name': 'BATCH-T1'}, {'name': 'BATCH-T2'}])
        self.assertEqual(trucks.mapped('analytic_acc_id.name'), ['BATCH-T1', 'BATCH-T2'])
        self.assertEqual(len(trucks.analytic_acc_id), 2)

    def test_trailer_create_creates_analytic_account(self):
        trailers = self.env['trailer.dispatch'].create([{'name': 'TRL-A'}, {'name': 'TRL-B'}])
        self.assertEqual(trailers.mapped('analytic_acc_id.name'), ['TRL-A', 'TRL-B'])
        self.assertEqual(trailers.analytic_acc_id.plan_id, self.plan)

    def test_truck_and_trailer_require_analytic_plan(self):
        self.company.transport_analytic_plan_id = False
        with self.assertRaisesRegex(ValidationError, 'Analytic Plan'):
            self.env['truck.dispatch'].create({'name': 'NO-PLAN'})
        with self.assertRaisesRegex(ValidationError, 'Analytic Plan'):
            self.env['trailer.dispatch'].create({'name': 'NO-PLAN'})

    def test_truck_ref_field_and_related_master_data(self):
        make = self.env['make.dispatch'].create({'name': 'Actros', 'code': 'MB'})
        ttype = self.env['truck_type.dispatch'].create({'name': 'Prime Mover', 'code': 'PM'})
        trtype = self.env['trailer_type.dispatch'].create({'name': 'Flatbed', 'code': 'FB'})
        ifta = self.env['ifta.dispatch'].create({'name': 'Corridor', 'code': 'EA'})
        for rec in (make, ttype, trtype, ifta, self.city_origin):
            self.assertEqual(rec.company_id, self.env.company)
        self.truck.write({'make_id': make.id, 'type_id': ttype.id, 'ifta_id': ifta.id})
        self.trailer.type_id = trtype
        self.assertEqual(self.truck.make_id, make)
        self.assertEqual(self.trailer.type_id, trtype)

    def test_truck_owner_onchange_sets_commission(self):
        with Form(self.env['truck.dispatch']) as form:
            form.name = 'ONCHANGE-T'
            self.assertEqual(form.commission, 0)
            form.truck_owner = 'type2'
            self.assertEqual(form.commission, 0.1)
            form.vendor_pays_for_expenses = True
            self.assertEqual(form.commission, 0.05)
            form.vendor_pays_for_expenses = False
            self.assertEqual(form.commission, 0.1)
            form.truck_owner = 'type1'
            self.assertEqual(form.commission, 0)
        self.assertTrue(form.record.analytic_acc_id)

    def test_driver_and_consignee_flags(self):
        self.assertTrue(self.consignee.is_consignee)
        self.assertEqual(self.driver.employee_ids, self.driver_employee)
        self.assertEqual(self.driver_employee.driver_role, 'driver')
        drivers = self.env['res.partner'].search([
            ('employee_ids.is_driver', '=', True), ('employee_ids.driver_role', '=', 'driver'),
        ])
        self.assertIn(self.driver, drivers)

    def test_driver_role_on_employee_form(self):
        officer = self._create_user('dr_officer', self.group_own + self.env.ref('hr.group_hr_user'))
        plain = self._create_user('dr_plain', self.env.ref('hr.group_hr_user'))
        arch = self.env['hr.employee'].with_user(officer).get_views([(False, 'form')])['views']['form']['arch']
        node = etree.fromstring(arch).xpath("//field[@name='driver_role']")
        self.assertEqual(len(node), 1)
        self.assertEqual(node[0].getparent().tag, 'group')
        self.assertEqual(node[0].getprevious().get('name'), 'parent_id')
        arch = self.env['hr.employee'].with_user(plain).get_views([(False, 'form')])['views']['form']['arch']
        self.assertNotIn('driver_role', arch)
        with Form(self.driver_employee.with_user(officer)) as form:
            form.driver_role = 'assistant'
        self.assertEqual(self.driver_employee.driver_role, 'assistant')

    def test_section_quotation_type_records(self):
        self.assertEqual(self.sub_section.section_id, self.section)
        sections = self.env['mgs.transportation.trojan.sections'].search([('id', 'in', (self.section | self.section.copy()).ids)])
        self.assertEqual(sections[0].id, max(sections.ids))
        self.assertTrue(self.quotation_type.name)

    def test_unlink_requires_manager(self):
        officer = self._create_user('md_officer', self.group_all)
        finance = self._create_user('md_finance', self.group_finance)
        records = [
            self.env['truck.dispatch'].create({'name': 'DEL-T'}),
            self.env['trailer.dispatch'].create({'name': 'DEL-TR'}),
            self.env['make.dispatch'].create({'name': 'DEL-MK'}),
            self.env['truck_type.dispatch'].create({'name': 'DEL-TT'}),
            self.env['trailer_type.dispatch'].create({'name': 'DEL-TRT'}),
            self.env['ifta.dispatch'].create({'name': 'DEL-IF'}),
            self.env['mgs.transportation.trojan.sections'].create({'name': 'DEL-S'}),
            self.env['mgs.quoation.types'].create({'name': 'DEL-Q'}),
        ]
        records.append(self.env['mgs.transportation.trojan.sub.sections'].create({
            'name': 'DEL-SS', 'section_id': records[6].id,
        }))
        for record in records:
            for user in (officer, finance):
                with self.subTest(model=record._name, user=user.login), self.assertRaisesRegex(UserError, 'not allowed'):
                    record.with_user(user).unlink()
        manager = self._create_user('md_manager', self.group_manager)
        for record in reversed(records):
            record.with_user(manager).unlink()
            self.assertFalse(record.exists())

    def test_city_has_no_manager_restriction_on_unlink(self):
        officer = self._create_user('md_city_officer', self.group_all)
        city = self.env['city.dispatch'].create({'name': 'Temp City'})
        city.with_user(officer).unlink()
        self.assertFalse(city.exists())

    def test_truck_archive(self):
        self.truck.action_archive()
        self.assertFalse(self.env['truck.dispatch'].search([('id', '=', self.truck.id)]))
        self.assertTrue(self.env['truck.dispatch'].with_context(active_test=False).search([('id', '=', self.truck.id)]))
