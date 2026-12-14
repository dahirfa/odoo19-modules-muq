from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from .common import TrojanCommon


@tagged('post_install', '-at_install')
class TestWaybill(TrojanCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.batch = cls._create_batch()

    def test_create_assigns_sequence(self):
        trips = self.env['load.line.dispatch'].create([
            self._trip_vals(self.batch, self.truck),
            self._trip_vals(self.batch, self.truck_3p),
        ])
        for trip in trips:
            self.assertTrue(trip.name.startswith('TR/'), trip.name)
            self.assertEqual(len(trip.name), 8)
        self.assertEqual(len(set(trips.mapped('name'))), 2)
        self.assertEqual(trips.mapped('state'), ['new', 'new'])
        self.assertEqual(trips[0].company_id, self.company)
        self.assertEqual(trips[0].display_name, trips[0].name)

    def test_related_fields(self):
        trip = self._create_trip(self.batch, self.truck_3p)
        self.assertEqual(trip.vendor_id, self.vendor)
        self.assertEqual(trip.partner_id, self.customer)
        self.assertEqual(trip.pickup_state, self.state_b)
        self.assertEqual(trip.consignee_phone, '+254700111222')
        self.assertEqual(trip.currency_id, self.batch.currency_id)

    def test_rate_compute(self):
        trip = self._create_trip(self.batch, self.truck, rate_by_weight=45.0, rate_by_distance=2.5, rate_by_day=150.0)
        self.assertEqual(trip.rate, 45.0)
        trip.write({'pricing_type': 'distance', 'rate_by_distance': 3.5})
        self.assertEqual(trip.rate, 3.5)
        local = self._create_trip(self.batch, self.truck, batch_type='local', pricing_type=False, rate_by_day=150.0)
        self.assertEqual(local.rate, 150.0)

    def test_amount_total_compute(self):
        weight = self._create_trip(self.batch, self.truck, tons=28.0, rate_by_weight=45.0)
        self.assertAlmostEqual(weight.amount_total, 28.0 * 45.0)
        local = self._create_trip(self.batch, self.truck, batch_type='local', pricing_type=False, rate_by_day=150.0, tons=5.0)
        self.assertAlmostEqual(local.amount_total, 750.0)
        distance = self._create_trip(self.batch, self.truck, pricing_type='distance', rate_by_distance=2.0, tons=300.0,
                                     truck_capacity=10.0, trailer_capacity=20.0)
        self.assertAlmostEqual(distance.amount_total, 2.0 * 300.0 * 30.0)
        distance.bill_trailer = True
        self.assertAlmostEqual(distance.amount_total, 2.0 * 300.0 * 20.0)
        distance.trailer_capacity = 25.0
        self.assertAlmostEqual(distance.amount_total, 2.0 * 300.0 * 25.0)

    def test_state_transitions(self):
        trip = self._create_trip(self.batch, self.truck)
        steps = [
            ('dispatch_trip', 'dispatched'), ('mark_as_loaded', 'loaded'), ('start_trip', 'on_road'),
            ('mark_as_arrived', 'arrived'), ('mark_as_finished', 'finished'), ('complete_load', 'completed'),
        ]
        for method, state in steps:
            getattr(trip, method)()
            self.assertEqual(trip.state, state)
        trip.reset_to_new()
        self.assertEqual(trip.state, 'new')
        trip.cancel_load()
        self.assertEqual(trip.state, 'cancel')

    def test_truck_onchanges(self):
        form = Form(self.env['load.line.dispatch'].with_context(default_load_id=self.batch.id))
        form.batch_type = 'long distance'
        form.pricing_type = 'weight'
        form.truck_id = self.truck
        self.assertEqual(form.driver_id, self.driver)
        self.assertEqual(form.trailer_id, self.trailer)
        self.assertEqual(form.truck_capacity, 10.0)
        self.assertEqual(form.trailer_capacity, 20.0)
        self.assertFalse(form.is_subcontractor)
        form.truck_id = self.truck_3p
        self.assertTrue(form.is_subcontractor)
        self.assertEqual(form.trailer_id, self.trailer_3p)
        self.assertEqual(form.trailer_capacity, 18.0)
        self.assertEqual(form.truck_capacity, 12.0)
        form.subcontractor_rate_type = 'rate'
        form.subcontractor_rate = 35.0
        form.tons = 20.0
        form.rate_by_weight = 45.0
        form.pickup_city = self.city_origin
        form.pickup_address = 'Port'
        form.delivery_state = self.state_b
        form.delivery_city = self.city_dest
        form.delivery_address = 'Depot'
        trip = form.save()
        self.assertEqual(trip.load_id, self.batch)
        self.assertAlmostEqual(trip.amount_total, 900.0)
        self.assertTrue(trip.name.startswith('TR/'))

    def test_is_transportation_manager(self):
        trip = self._create_trip(self.batch, self.truck)
        self.assertTrue(trip.is_transportation_manager)
        officer = self._create_user('wb_officer', self.group_all)
        self.assertFalse(trip.with_user(officer).is_transportation_manager)

    def test_switch_wizard(self):
        trip = self._create_trip(self.batch, self.truck, tons=100.0)
        action = trip.action_open_switch_wizard()
        self.assertEqual(action['res_model'], 'trips.switch.wizard')
        self.assertEqual(action['target'], 'new')

        Wizard = self.env['trips.switch.wizard'].with_context(active_id=trip.id)
        result = Wizard.create({'truck_id': self.truck_switch.id, 'distance': 40.0}).create_switch()
        self.assertEqual(result, {'type': 'ir.actions.act_window_close'})
        self.assertEqual(trip.switch_ids.truck_id, self.truck_switch)
        self.assertEqual(trip.switch_ids.distance, 40.0)

        with self.assertRaisesRegex(ValidationError, 'greater than zero'):
            Wizard.create({'truck_id': self.truck_3p.id, 'distance': 0.0}).create_switch()
        with self.assertRaisesRegex(ValidationError, 'cannot be the same'):
            Wizard.create({'truck_id': self.truck.id, 'distance': 5.0}).create_switch()
        with self.assertRaisesRegex(ValidationError, 'already exists'):
            Wizard.create({'truck_id': self.truck_switch.id, 'distance': 5.0}).create_switch()
        with self.assertRaisesRegex(ValidationError, 'cannot be greater'):
            Wizard.create({'truck_id': self.truck_3p.id, 'distance': 61.0}).create_switch()
        Wizard.create({'truck_id': self.truck_3p.id, 'distance': 60.0}).create_switch()
        self.assertEqual(sum(trip.switch_ids.mapped('distance')), 100.0)

        self.assertIsNone(self.env['trips.switch.wizard'].create({'truck_id': self.truck_3p.id, 'distance': 1.0}).create_switch())

        switch_ids = trip.switch_ids.ids
        trip.unlink()
        self.assertFalse(self.env['load.line.dispatch.switch'].browse(switch_ids).exists())

    def test_analytic_line_ids_compute(self):
        trip = self._create_trip(self.batch, self.truck)
        self.assertFalse(trip.analytic_line_ids)
        line = self.env['account.analytic.line'].create({
            'name': 'Fuel', 'amount': -50.0, 'account_id': self.batch.analytic_acc_id.id, 'date': '2026-01-01',
        })
        trip.invalidate_recordset(['analytic_line_ids'])
        self.assertFalse(trip.analytic_line_ids)
        self.assertEqual(line.truck_id, self.env['truck.dispatch'])
