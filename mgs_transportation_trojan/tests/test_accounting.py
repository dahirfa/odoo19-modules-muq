from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from .common import TrojanCommon


@tagged('post_install', '-at_install')
class TestAccounting(TrojanCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref('hr_expense.group_hr_expense_manager')
        cls.batch = cls._create_batch()
        cls.batch.start_load()

    def _dist(self, line):
        return {int(k): v for k, v in line.analytic_distribution.items()}

    def _post_expense(self, truck, amount, bill_trailer=False, batch=None, from_batch_button=False):
        batch = batch or self.batch
        form = Form(self.env['hr.expense'].with_context(**batch.view_expense()['context']))
        form.name = 'Fuel Garissa'
        form.product_id = self.fuel_product
        form.total_amount_currency = amount
        form.truck_id = truck
        form.bill_trailer = bill_trailer
        form.employee_id = self.driver_employee
        expense = form.save()
        if not from_batch_button:
            expense = self.env['hr.expense'].browse(expense.id)
        expense.action_submit()
        if expense.approval_state != 'approved':
            expense.action_approve()
        expense.action_post()
        return expense

    def test_create_invoice_weight_with_switch(self):
        trip = self._create_trip(self.batch, self.truck, tons=100.0, trip_to_batch_rate=30.0)
        self.env['trips.switch.wizard'].with_context(active_id=trip.id).create({
            'truck_id': self.truck_switch.id, 'distance': 40.0,
        }).create_switch()
        not_completed = self._create_trip(self.batch, self.truck, tons=10.0)
        self._complete(trip)

        self.batch.create_invoice()
        invoice = self.batch.invoice_id
        self.assertTrue(invoice)
        self.assertEqual(invoice.state, 'posted')
        self.assertEqual(invoice.move_type, 'out_invoice')
        self.assertEqual(invoice.partner_id, self.customer)
        self.assertEqual(invoice.load_id, self.batch)
        self.assertEqual(invoice.invoice_origin, self.batch.name)
        self.assertEqual(invoice.journal_id, self.company_data['default_journal_sale'])
        self.assertEqual(invoice.analytic_account_id, self.batch.analytic_acc_id)

        line = invoice.invoice_line_ids
        self.assertEqual(len(line), 1)
        self.assertEqual(line.product_id, self.transport_product)
        self.assertEqual(line.quantity, 100.0)
        self.assertEqual(line.price_unit, 45.0)
        self.assertAlmostEqual(invoice.amount_untaxed, 4500.0)
        self.assertEqual(line.trip_id, trip)
        self.assertEqual(line.truck_id, self.truck)
        self.assertEqual(line.trailer_id, self.trailer)
        self.assertEqual(line.load_id, self.batch)
        self.assertIn('KCA-001', line.name)

        dist = self._dist(line)
        self.assertAlmostEqual(dist[self.batch.analytic_acc_id.id], 100 - 3000 / 4500 * 100, places=2)
        self.assertAlmostEqual(dist[self.truck.analytic_acc_id.id], 60 / 100 * 3000 / 4500 * 100, places=2)
        self.assertAlmostEqual(dist[self.truck_switch.analytic_acc_id.id], 40 / 100 * 3000 / 4500 * 100, places=2)

        self.assertEqual(trip.state, 'invoiced')
        self.assertEqual(trip.invoice_line_id, line)
        self.assertEqual(not_completed.state, 'new')
        self.assertEqual(self.batch.invoice_count, 1)

        analytic_lines = self.env['account.analytic.line'].search([('move_line_id', '=', line.id)])
        self.assertTrue(analytic_lines)
        self.assertEqual(set(analytic_lines.mapped('load_id').ids), {self.batch.id})

        self.batch.create_invoice()
        self.assertEqual(self.batch.invoice_count, 1)

    def test_create_invoice_distance_and_bill_trailer(self):
        batch = self._create_batch(pricing_type='distance', rate_by_distance=2.0)
        batch.start_load()
        truck_trip = self._create_trip(batch, self.truck, pricing_type='distance', rate_by_distance=2.0, tons=300.0)
        trailer_trip = self._create_trip(batch, self.truck, pricing_type='distance', rate_by_distance=2.0, tons=300.0,
                                         bill_trailer=True)
        self._complete(truck_trip | trailer_trip)
        batch.create_invoice()
        lines = batch.invoice_id.invoice_line_ids
        by_trip = {line.trip_id: line for line in lines}
        self.assertEqual(by_trip[truck_trip].price_unit, 2.0 * 30.0)
        self.assertEqual(by_trip[trailer_trip].price_unit, 2.0 * 20.0)
        self.assertIn('TRL-001', by_trip[trailer_trip].name)
        self.assertIn(self.trailer.analytic_acc_id.id, self._dist(by_trip[trailer_trip]))

    def test_create_invoice_local(self):
        batch = self._create_batch(batch_type='local', pricing_type=False, rate_by_day=150.0)
        batch.start_load()
        trip = self._create_trip(batch, self.truck, batch_type='local', pricing_type=False, rate_by_day=150.0, tons=5.0)
        self._complete(trip)
        batch.create_invoice()
        self.assertEqual(batch.invoice_id.invoice_line_ids.price_unit, 150.0)
        self.assertAlmostEqual(batch.invoice_id.amount_untaxed, 750.0)

    def test_create_invoice_requires_analytic_accounts(self):
        trip = self._create_trip(self.batch, self.truck, bill_trailer=True)
        self._complete(trip)
        self.trailer.analytic_acc_id = False
        with self.assertRaisesRegex(ValidationError, 'Analytic Account'):
            self.batch.create_invoice()

    def test_create_invoice_requires_product(self):
        self.company.transport_product_id = False
        with self.assertRaisesRegex(ValidationError, 'Configure Products'):
            self.batch.create_invoice()

    def test_create_vendor_bills_subcontractor_rate(self):
        own_trip = self._create_trip(self.batch, self.truck)
        trip = self._create_trip(self.batch, self.truck_3p, tons=24.0, is_subcontractor=True,
                                 subcontractor_rate_type='rate', subcontractor_rate=35.0)
        self._complete(own_trip | trip)
        self.batch.create_vendor_bills()
        bill = trip.bill_id
        self.assertTrue(bill)
        self.assertFalse(own_trip.bill_id)
        self.assertEqual(bill.move_type, 'in_invoice')
        self.assertEqual(bill.state, 'draft')
        self.assertEqual(bill.partner_id, self.vendor)
        self.assertEqual(bill.load_id, self.batch)
        self.assertEqual(bill.invoice_origin, self.batch.name)
        line = bill.invoice_line_ids
        self.assertEqual(line.price_unit, 35.0 * 24.0)
        self.assertEqual(line.quantity, 1)
        self.assertTrue(line.trip_bill_line)
        self.assertEqual(line.truck_id, self.truck_3p)
        self.assertEqual(line.trailer_id, self.trailer_3p)
        self.assertEqual(line.trip_id, trip)
        self.assertEqual(self._dist(line), {self.batch.analytic_acc_id.id: 100, self.truck_3p.analytic_acc_id.id: 100})
        self.assertEqual(self.batch.bill_count, 1)
        self.assertEqual(self.batch.refund_count, 0)

        self.batch.create_vendor_bills()
        self.assertEqual(self.batch.bill_count, 1)

    def test_vendor_bill_fixed_amount_and_invoiced_trips(self):
        trip = self._create_trip(self.batch, self.truck_3p, is_subcontractor=True,
                                 subcontractor_rate_type='fixed', subcontractor_fixed_amount=999.0)
        self._complete(trip)
        self.batch.create_invoice()
        self.assertEqual(trip.state, 'invoiced')
        self.batch.create_vendor_bills()
        self.assertEqual(trip.bill_id.invoice_line_ids.price_unit, 999.0)

    def test_vendor_bill_distance_rate(self):
        batch = self._create_batch(pricing_type='distance', rate_by_distance=2.0)
        trip = self._create_trip(batch, self.truck_3p, pricing_type='distance', rate_by_distance=2.0, tons=300.0,
                                 is_subcontractor=True, subcontractor_rate_type='rate', subcontractor_rate=1.5)
        self._complete(trip)
        batch.create_vendor_bills()
        self.assertEqual(trip.bill_id.invoice_line_ids.price_unit, (12.0 + 18.0) * 300.0 * 1.5)

    def test_vendor_bill_validations(self):
        cases = [
            ({'subcontractor_rate_type': False}, 'Subcontractor Rate Type'),
            ({'subcontractor_rate_type': 'rate', 'subcontractor_rate': 0.0}, "'Rate' cannot be 0.00"),
            ({'subcontractor_rate_type': 'fixed', 'subcontractor_fixed_amount': 0.0}, "'Fixed Amount' cannot be 0.00"),
        ]
        for vals, message in cases:
            with self.subTest(vals=vals):
                batch = self._create_batch()
                trip = self._create_trip(batch, self.truck_3p, is_subcontractor=True, **vals)
                self._complete(trip)
                with self.assertRaisesRegex(ValidationError, message):
                    batch.create_vendor_bills()

    def test_vendor_bill_bill_trailer_requires_third_party_trailer(self):
        trip = self._create_trip(self.batch, self.truck_3p, bill_trailer=True, is_subcontractor=True,
                                 subcontractor_rate_type='fixed', subcontractor_fixed_amount=500.0)
        self._complete(trip)
        self.trailer_3p.is_third_party_trailer = False
        self.batch.create_vendor_bills()
        self.assertFalse(trip.bill_id)
        self.trailer_3p.is_third_party_trailer = True
        self.batch.create_vendor_bills()
        line = trip.bill_id.invoice_line_ids
        self.assertIn('TRL-3P', line.name)
        self.assertIn(self.trailer_3p.analytic_acc_id.id, self._dist(line))

    def test_expense_onchange_sets_analytic_and_driver(self):
        form = Form(self.env['hr.expense'].with_context(**self.batch.view_expense()['context']))
        form.name = 'Tyres'
        form.product_id = self.fuel_product
        form.total_amount_currency = 10.0
        form.truck_id = self.truck
        self.assertEqual(
            {int(k): v for k, v in form.analytic_distribution.items()},
            {self.batch.analytic_acc_id.id: 100, self.truck.analytic_acc_id.id: 100},
        )
        self.assertEqual(form.employee_id, self.driver_employee)
        form.bill_trailer = True
        self.assertEqual(
            {int(k): v for k, v in form.analytic_distribution.items()},
            {self.batch.analytic_acc_id.id: 100, self.trailer.analytic_acc_id.id: 100},
        )
        expense = form.save()
        self.assertEqual(expense.load_id, self.batch)
        self.assertEqual(expense.payment_mode, 'company_account')
        self.assertEqual(self.batch.expense_count, 1)
        self.assertEqual(self.env['hr.expense'].search(self.batch.view_expense()['domain']), expense)

    def test_expense_deduction_debit_note(self):
        trip = self._create_trip(self.batch, self.truck_3p, is_subcontractor=True,
                                 subcontractor_rate_type='fixed', subcontractor_fixed_amount=1000.0)
        self._complete(trip)
        expense = self._post_expense(self.truck_3p, 200.0)
        move_lines = expense.account_move_id.line_ids.filtered(lambda l: l.expense_id)
        self.assertTrue(move_lines)
        self.assertEqual(move_lines.exp_truck_id, self.truck_3p)
        self.assertEqual(move_lines.truck_id, self.truck_3p)
        cost_lines = self.env['account.analytic.line'].search([
            ('move_line_id', 'in', move_lines.ids), ('amount', '<', 0),
        ])
        self.assertEqual(sorted(cost_lines.mapped(self.plan._column_name()).ids),
                         sorted([self.batch.analytic_acc_id.id, self.truck_3p.analytic_acc_id.id]))
        self.assertEqual(cost_lines.mapped('amount'), [-200.0, -200.0])
        self.assertEqual(cost_lines.truck_id, self.truck_3p)
        self.assertEqual(cost_lines.load_id, self.env['load.dispatch'])
        self.assertFalse(any(cost_lines.mapped('billed')))
        self.assertFalse(trip.analytic_line_ids)

        self.batch.create_vendor_bills()
        self.assertTrue(trip.bill_id)
        refund = self.env['account.move'].search([('load_id', '=', self.batch.id), ('move_type', '=', 'in_refund')])
        self.assertEqual(len(refund), 1)
        self.assertEqual(refund.partner_id, self.vendor)
        self.assertEqual(refund.state, 'draft')
        refund_lines = refund.invoice_line_ids
        self.assertEqual(len(refund_lines), 2)
        self.assertEqual(refund_lines.mapped('price_unit'), [200.0, 200.0])
        self.assertAlmostEqual(refund.amount_untaxed, 400.0)
        for refund_line in refund_lines:
            self.assertTrue(refund_line.trip_bill_line)
            self.assertEqual(refund_line.truck_id, self.truck_3p)
            self.assertEqual(refund_line.trailer_id, self.trailer_3p)
            self.assertEqual(refund_line.account_id, move_lines.filtered(lambda l: l.debit).account_id)
            self.assertEqual(self._dist(refund_line), {self.batch.analytic_acc_id.id: 100, self.truck_3p.analytic_acc_id.id: 100})
        self.assertTrue(all(cost_lines.mapped('billed')))
        self.assertEqual(self.batch.refund_count, 1)

        self.batch.create_vendor_bills()
        self.assertEqual(self.env['account.move'].search_count([('load_id', '=', self.batch.id), ('move_type', '=', 'in_refund')]), 1)

    def test_known_issue_expense_posted_from_batch_button_context(self):
        expense = self._post_expense(self.truck_3p, 120.0, from_batch_button=True)
        self.assertEqual(
            {int(k): v for k, v in expense.analytic_distribution.items()},
            {self.batch.analytic_acc_id.id: 100, self.truck_3p.analytic_acc_id.id: 100},
        )
        lines = self.env['account.analytic.line'].search([('move_line_id', 'in', expense.account_move_id.line_ids.ids)])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines.mapped(self.plan._column_name()), self.batch.analytic_acc_id)

    def test_aml_truck_compute_and_search(self):
        trip = self._create_trip(self.batch, self.truck)
        self._complete(trip)
        self.batch.create_invoice()
        line = self.batch.invoice_id.invoice_line_ids
        AML = self.env['account.move.line']
        self.assertIn(line, AML.search([('truck_id', 'ilike', 'KCA-001')]))
        self.assertNotIn(line, AML.search([('load_id', 'ilike', self.batch.reference)]))
        self.assertIn(line, AML.search([('load_id', 'ilike', self.batch.name)]))
        self.assertNotIn(line, AML.search([('truck_id', 'ilike', 'NOPE-404')]))
        self.assertIn(line, AML.search([('truck_id', '=', self.truck.id)]))
        self.assertIn(line, AML.search([('load_id', '=', self.batch.id)]))
        self.assertNotIn(line, AML.search([('truck_id', '=', False)]))
        self.assertIn(line, AML.search([('truck_id.name', '=', 'KCA-001')]))

    def test_trip_analytic_lines_with_projects_plan(self):
        project_plan = self.env['account.analytic.plan'].browse(
            int(self.env['ir.config_parameter'].sudo().get_param('analytic.project_plan')))
        self.company.transport_analytic_plan_id = project_plan
        batch = self._create_batch()
        truck = self.env['truck.dispatch'].create({'name': 'PRJ-TRUCK', 'truck_owner': 'type2', 'partner_id': self.vendor.id})
        trip = self._create_trip(batch, truck)
        expense = self._post_expense(truck, 80.0, batch=batch)
        lines = self.env['account.analytic.line'].search([
            ('move_line_id', 'in', expense.account_move_id.line_ids.ids), ('account_id', '=', batch.analytic_acc_id.id),
        ])
        self.assertEqual(len(lines), 1)
        trip.invalidate_recordset(['analytic_line_ids'])
        self.assertEqual(trip.analytic_line_ids, lines)

    def test_amount_total_words(self):
        trip = self._create_trip(self.batch, self.truck, tons=27.37)
        self._complete(trip)
        self.batch.create_invoice()
        words = self.batch.invoice_id._mgs_amount_total_words()
        self.assertTrue(words.endswith(' only'), words)
        self.assertIn('thousand', words)
