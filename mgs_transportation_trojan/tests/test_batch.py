from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import TrojanCommon


@tagged('post_install', '-at_install')
class TestBatch(TrojanCommon):

    def test_create_assigns_sequences_and_analytic_account(self):
        batch = self._create_batch()
        today = fields.Date.today()
        self.assertTrue(batch.name.startswith('BATCH/%s/%02d/' % (today.year, today.month)), batch.name)
        self.assertTrue(batch.quotation_num.startswith('QT'), batch.quotation_num)
        self.assertEqual(len(batch.quotation_num), 8)
        self.assertEqual(batch.analytic_acc_id.name, batch.name)
        self.assertEqual(batch.analytic_acc_id.plan_id, self.plan)
        self.assertEqual(batch.state, 'new')
        self.assertEqual(batch.company_id, self.company)
        self.assertEqual(batch.currency_id, self.company.currency_id)
        self.assertEqual(batch.display_name, batch.name)

    def test_create_multi_gives_each_batch_its_own_sequence_and_account(self):
        batches = self.env['load.dispatch'].create([
            {'customer_id': self.customer.id},
            {'customer_id': self.customer.id},
        ])
        self.assertEqual(len(set(batches.mapped('name'))), 2)
        self.assertEqual(len(set(batches.mapped('quotation_num'))), 2)
        for batch in batches:
            self.assertEqual(batch.analytic_acc_id.name, batch.name)
        self.assertEqual(len(batches.analytic_acc_id), 2)

    def test_create_requires_configuration(self):
        for field in ('transport_product_id', 'commision_product_id', 'transport_analytic_plan_id'):
            with self.subTest(field=field):
                original = self.company[field]
                self.company[field] = False
                with self.assertRaisesRegex(ValidationError, 'Configuration'):
                    self._create_batch()
                self.company[field] = original

    def test_copy_does_not_keep_unique_values(self):
        batch = self._create_batch()
        copy = batch.copy()
        self.assertNotEqual(copy.name, batch.name)
        self.assertNotEqual(copy.analytic_acc_id, batch.analytic_acc_id)
        self.assertFalse(copy.reference)

    def test_start_load_validations(self):
        batch = self._create_batch(pricing_type=False)
        with self.assertRaisesRegex(ValidationError, 'Pricing Type'):
            batch.start_load()
        batch.write({'pricing_type': 'weight', 'rate_by_weight': 0.0})
        with self.assertRaisesRegex(ValidationError, 'Rate'):
            batch.start_load()
        batch.write({'pricing_type': 'distance', 'rate_by_distance': 0.0, 'rate_by_weight': 10.0})
        with self.assertRaisesRegex(ValidationError, 'Rate'):
            batch.start_load()
        local = self._create_batch(batch_type='local', pricing_type=False, rate_by_day=0.0)
        with self.assertRaisesRegex(ValidationError, 'Rate'):
            local.start_load()
        local.rate_by_day = 150.0
        local.start_load()
        self.assertEqual(local.state, 'running')
        no_type = self._create_batch(batch_type=False, pricing_type=False)
        no_type.start_load()
        self.assertEqual(no_type.state, 'running')

    def test_state_buttons(self):
        batch = self._create_batch()
        batch.start_load()
        self.assertEqual(batch.state, 'running')
        batch.close_load()
        self.assertEqual(batch.state, 'closed')
        batch.reset_to_new()
        self.assertEqual(batch.state, 'new')
        batch.cancel_load()
        self.assertEqual(batch.state, 'canceled')

    def test_trip_count_and_view_trips(self):
        batch = self._create_batch()
        self._create_trip(batch, self.truck)
        self._create_trip(batch, self.truck_3p)
        self.assertEqual(batch.trip_count, 2)
        action = batch.view_trips()
        self.assertEqual(action['res_model'], 'load.line.dispatch')
        self.assertEqual(self.env['load.line.dispatch'].search(eval(action['domain'])), batch.load_line_ids)
        self.assertEqual(action['context']['default_load_id'], batch.id)
        self.assertTrue(action['context']['create'])
        batch.close_load()
        self.assertFalse(batch.view_trips()['context']['create'])

    def test_quotation_line_subtotal(self):
        batch = self._create_batch(quotation_line_ids=[
            Command.create({'quotation_type': self.quotation_type.id, 'batch_type': 'local', 'rate': 100.0,
                            'distance': 5.0, 'no_of_trucks': 2, 'origin_id': self.city_origin.id, 'dest_id': self.city_dest.id}),
            Command.create({'batch_type': 'long distance', 'pricing_type': 'weight', 'rate': 45.0,
                            'distance': 30.0, 'no_of_trucks': 2, 'truck_capacity': 28.0}),
            Command.create({'batch_type': 'long distance', 'pricing_type': 'distance', 'rate': 2.0,
                            'distance': 300.0, 'no_of_trucks': 2, 'truck_capacity': 28.0}),
            Command.create({'rate': 75.0, 'distance': 9.0, 'no_of_trucks': 3}),
        ])
        lines = batch.quotation_line_ids.sorted('id')
        self.assertEqual(lines.mapped('subtotal'), [1000.0, 2700.0, 33600.0, 75.0])
        self.assertEqual(lines.currency_id, self.company.currency_id)

    def test_view_actions(self):
        batch = self._create_batch()
        bill = batch.view_bill()
        self.assertEqual(bill['context']['default_move_type'], 'in_invoice')
        self.assertEqual(bill['context']['default_load_id'], batch.id)
        self.assertEqual(bill['context']['default_invoice_origin'], batch.name)
        self.assertEqual(bill['context']['default_journal_id'], self.company_data['default_journal_purchase'].id)
        self.assertIn(str(batch.analytic_acc_id.id), bill['domain'])

        invoice = batch.view_invoice()
        self.assertEqual(invoice['context']['default_move_type'], 'out_invoice')
        self.assertEqual(invoice['context']['default_partner_id'], self.customer.id)
        self.assertEqual(invoice['context']['default_journal_id'], self.company_data['default_journal_sale'].id)

        refunds = batch.view_debit_notes()
        self.assertEqual(refunds['context']['default_move_type'], 'in_refund')
        self.assertEqual(refunds['domain'], [('load_id', '=', batch.id), ('move_type', '=', 'in_refund')])

        expense = batch.view_expense()
        self.assertEqual(expense['res_model'], 'hr.expense')
        self.assertEqual(expense['context']['default_load_id'], batch.id)
        self.assertEqual(expense['context']['default_analytic_distribution'], {str(batch.analytic_acc_id.id): 100})
        self.assertEqual(expense['context']['default_payment_mode'], 'company_account')

        analytic = batch.view_cost_and_revenue_analytic()
        self.assertEqual(analytic['res_model'], 'account.analytic.line')
        self.assertEqual(analytic['domain'], [('auto_account_id', '=', batch.analytic_acc_id.id)])
        self.assertEqual(analytic['context']['default_auto_account_id'], batch.analytic_acc_id.id)
        self.assertEqual(self.env['account.analytic.line'].search(analytic['domain']).ids, [])

        for action in (bill, invoice, refunds, expense, analytic):
            model = self.env[action['res_model']]
            domain = action['domain'] if isinstance(action['domain'], list) else eval(action['domain'])
            model.search(domain)

    def test_counts_without_documents(self):
        batch = self._create_batch()
        self.assertEqual((batch.bill_count, batch.invoice_count, batch.refund_count, batch.expense_count), (0, 0, 0, 0))
