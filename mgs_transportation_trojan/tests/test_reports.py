from odoo import Command
from odoo.tests import tagged

from .common import TrojanCommon


@tagged('post_install', '-at_install')
class TestReports(TrojanCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.batch = cls._create_batch(quotation_line_ids=[
            Command.create({'quotation_type': cls.quotation_type.id, 'release_order': 'RO-1001', 'batch_type': 'long distance',
                            'pricing_type': 'weight', 'rate': 45.0, 'distance': 30.0, 'no_of_trucks': 2, 'truck_capacity': 28.0,
                            'origin_id': cls.city_origin.id, 'dest_id': cls.city_dest.id}),
        ])
        cls.batch.start_load()
        cls.trip = cls._create_trip(cls.batch, cls.truck, tons=28.0, waybill='WB-7781', service_order='SVC-55', lti_no='LTI-900')
        cls.trip_3p = cls._create_trip(cls.batch, cls.truck_3p, tons=24.0, waybill='WB-7782', is_subcontractor=True,
                                       subcontractor_rate_type='fixed', subcontractor_fixed_amount=500.0)
        cls._complete(cls.trip | cls.trip_3p)
        cls.batch.create_invoice()
        cls.invoice = cls.batch.invoice_id

    def _html(self, report_ref, docids, data=None, **ctx):
        html, report_type = self.env['ir.actions.report'].with_context(**ctx)._render_qweb_html(report_ref, docids, data=data)
        self.assertEqual(report_type, 'html')
        return html.decode()

    def _pdf(self, report_ref, docids):
        pdf, report_type = self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(report_ref, docids)
        self.assertEqual(report_type, 'pdf')
        self.assertTrue(pdf.startswith(b'%PDF'))
        return pdf

    def test_truck_statement_wizard_and_report(self):
        wizard = self.env['mgs_transportation_trojan.truck_statement.wizard'].create({
            'batch_id': self.batch.id, 'truck_id': self.truck_3p.id,
        })
        action = wizard.confirm()
        self.assertEqual(action['type'], 'ir.actions.report')
        self.assertEqual(action['report_name'], 'mgs_transportation_trojan.truck_statement')
        self.assertEqual(action['report_type'], 'qweb-html')
        data = action['data']
        self.assertEqual(data['form']['batch_id'], [self.batch.id, self.batch.name, 45.0])
        self.assertEqual(data['form']['truck_id'], [self.truck_3p.id, 'KBZ-3P1', 'Haulage Partners'])

        html = self._html('mgs_transportation_trojan.action_report_truck_statement', wizard.ids, data=data,
                          active_model=wizard._name, active_id=wizard.id)
        self.assertIn('Truck Statement', html)
        self.assertIn('Haulage Partners', html)
        self.assertIn(self.trip_3p.name, html)
        self.assertNotIn(self.trip.name, html)
        self.assertIn('{0:,.2f}'.format(self.trip_3p.amount_total), html)
        self.assertIn('TOTAL', html)

    def test_quotation_report(self):
        report = self.env.ref('mgs_transportation_trojan.action_print_report_quotation_mgs')
        self.assertEqual(report.binding_model_id.model, 'load.dispatch')
        html = self._html(report.report_name, self.batch.ids)
        self.assertIn('Confirmation of LTA Rates', html)
        self.assertIn(self.batch.quotation_num, html)
        self.assertIn('UNICEF Kenya', html)
        self.assertIn('Nutrition', html)
        self.assertIn('CPN-77', html)
        self.assertIn('RO-1001', html)
        self.assertIn('2*28.00MT', html)
        self.assertIn('Nairobi', html)
        self.assertIn('Garissa', html)
        self.assertIn('2,700.00', html)
        self._pdf(report.report_name, self.batch.ids)

    def test_invoice_report_override_for_batch_invoice(self):
        html = self._html('account.report_invoice', self.invoice.ids)
        for text in ('KCA-001', 'TRL-001', 'SVC-55', 'WB-7781', 'Nairobi', 'Garissa', 'Dist/Day/Weight',
                     'Contract Payment No', 'CPN-77', 'Nutrition'):
            self.assertIn(text, html)
        self.assertNotIn('th_description', html.split('invoice_line_table')[1][:400])
        self._pdf('account.report_invoice', self.invoice.ids)

    def test_invoice_report_for_regular_invoice(self):
        invoice = self.init_invoice('out_invoice', partner=self.customer, products=self.product_a, post=True)
        html = self._html('account.report_invoice', invoice.ids)
        self.assertIn('Description', html)
        self.assertIn('Unit Price', html)
        self.assertNotIn('Dist/Day/Weight', html)
        self.assertIn('product_a', html)
        self._pdf('account.account_invoices', invoice.ids)

    def test_unicef_invoice_report(self):
        report = self.env.ref('mgs_transportation_trojan.action_report_invoice_unicef')
        self.assertEqual(report.binding_model_id.model, 'account.move')
        html = self._html(report.report_name, self.invoice.ids)
        for text in ('INVOICE', self.invoice.name, 'UNICEF Kenya', '+254 20 762 2222', 'unicef@example.com',
                     'WB-7781, WB-7782,', 'Section:', 'Nutrition', 'Contract Payment No:', 'CPN-77',
                     'Service Order #', 'SVC-55', 'KCA-001 / TRL-001', 'Nairobi', 'Garissa', ' only'):
            self.assertIn(text, html)
        self.assertNotIn('TPO No', html)
        self.assertIn('{:,.2f}'.format(self.invoice.amount_total), html)
        self._pdf(report.report_name, self.invoice.ids)

    def test_wfp_invoice_report(self):
        report = self.env.ref('mgs_transportation_trojan.action_report_invoice_wfp')
        html = self._html(report.report_name, self.invoice.ids)
        for text in ('TPO No:', 'CPN-77', 'LTI No', 'LTI-900', 'KBZ-3P1 / TRL-3P'):
            self.assertIn(text, html)
        self.assertNotIn('Service Order #', html)
        self._pdf(report.report_name, self.invoice.ids)

    def test_report_print_names(self):
        unicef = self.env.ref('mgs_transportation_trojan.action_report_invoice_unicef')
        wfp = self.env.ref('mgs_transportation_trojan.action_report_invoice_wfp')
        self.assertEqual(eval(unicef.print_report_name, {'object': self.invoice}), 'UNICEF Invoice - %s' % self.invoice.name)
        self.assertEqual(eval(wfp.print_report_name, {'object': self.invoice}), 'WFP Invoice - %s' % self.invoice.name)
