from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import new_test_user


class TrojanCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data['company']
        cls.company_data_2 = cls.setup_other_company(name='Trojan Company 2')
        cls.company_2 = cls.company_data_2['company']

        cls.group_own = cls.env.ref('mgs_transportation_trojan.group_dispatching_user_own_document')
        cls.group_all = cls.env.ref('mgs_transportation_trojan.group_dispatching_user_all_document')
        cls.group_finance = cls.env.ref('mgs_transportation_trojan.group_dispatching_finance_user')
        cls.group_manager = cls.env.ref('mgs_transportation_trojan.group_dispatching_manager')
        cls.env.user.group_ids += cls.group_manager + cls.env.ref('hr.group_hr_user') + cls.env.ref('analytic.group_analytic_accounting')

        cls.plan = cls.env['account.analytic.plan'].create({'name': 'Transportation Test Plan'})
        cls.transport_product = cls.env['product.product'].create({
            'name': 'Transportation Service',
            'type': 'service',
            'property_account_income_id': cls.company_data['default_account_revenue'].id,
            'property_account_expense_id': cls.company_data['default_account_expense'].id,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })
        cls.commission_product = cls.env['product.product'].create({
            'name': 'Transport Commission',
            'type': 'service',
            'property_account_income_id': cls.company_data['default_account_revenue'].id,
        })
        cls.fuel_product = cls.env['product.product'].create({
            'name': 'Fuel',
            'type': 'service',
            'can_be_expensed': True,
            'standard_price': 0.0,
            'property_account_expense_id': cls.company_data['default_account_expense'].id,
            'supplier_taxes_id': [Command.clear()],
        })
        for company in cls.company + cls.company_2:
            company.write({
                'external_report_layout_id': cls.env.ref('web.external_layout_standard').id,
                'transport_product_id': cls.transport_product.id,
                'commision_product_id': cls.commission_product.id,
                'transport_analytic_plan_id': cls.plan.id,
            })

        cls.country_ke = cls.env.ref('base.ke')
        cls.state_a, cls.state_b = cls.env['res.country.state'].create([
            {'name': 'Trojan State A', 'code': 'TSA', 'country_id': cls.country_ke.id},
            {'name': 'Trojan State B', 'code': 'TSB', 'country_id': cls.country_ke.id},
        ])
        cls.city_origin, cls.city_dest = cls.env['city.dispatch'].create([
            {'name': 'Nairobi', 'code': 'NBO', 'state_id': cls.state_a.id},
            {'name': 'Garissa', 'code': 'GRS', 'state_id': cls.state_b.id},
        ])
        cls.customer = cls.env['res.partner'].create({
            'name': 'UNICEF Kenya', 'is_company': True, 'phone': '+254 20 762 2222',
            'email': 'unicef@example.com', 'street': 'UN Avenue', 'city': 'Nairobi', 'country_id': cls.country_ke.id,
        })
        cls.vendor = cls.env['res.partner'].create({'name': 'Haulage Partners', 'is_company': True})
        cls.consignee = cls.env['res.partner'].create({
            'name': 'District Warehouse', 'is_consignee': True, 'state_id': cls.state_b.id, 'phone': '+254700111222',
        })
        cls.section = cls.env['mgs.transportation.trojan.sections'].create({'name': 'Nutrition'})
        cls.sub_section = cls.env['mgs.transportation.trojan.sub.sections'].create({
            'name': 'RUTF', 'section_id': cls.section.id,
        })
        cls.quotation_type = cls.env['mgs.quoation.types'].create({'name': 'LTA'})

        cls.driver_employee = cls.env['hr.employee'].create({
            'name': 'John Driver', 'is_driver': True, 'driver_role': 'driver', 'company_id': cls.company.id,
        })
        cls.driver = cls.driver_employee.work_contact_id

        cls.trailer = cls.env['trailer.dispatch'].create({'name': 'TRL-001', 'capacity': 20.0})
        cls.trailer_3p = cls.env['trailer.dispatch'].create({
            'name': 'TRL-3P', 'capacity': 18.0, 'is_third_party_trailer': True,
        })
        cls.truck = cls.env['truck.dispatch'].create({
            'name': 'KCA-001', 'capacity': 10.0, 'trailer_id': cls.trailer.id,
            'driver_id': cls.driver.id, 'truck_owner': 'type1',
        })
        cls.truck_3p = cls.env['truck.dispatch'].create({
            'name': 'KBZ-3P1', 'capacity': 12.0, 'trailer_id': cls.trailer_3p.id,
            'truck_owner': 'type2', 'partner_id': cls.vendor.id,
        })
        cls.truck_switch = cls.env['truck.dispatch'].create({'name': 'KCB-SW1', 'capacity': 10.0})

    @classmethod
    def _create_user(cls, login, groups, company=None, companies=None):
        company = company or cls.company
        companies = companies or company
        return new_test_user(
            cls.env, login=login,
            group_ids=groups.ids,
            company_id=company.id,
            company_ids=[Command.set(companies.ids)],
        )

    @classmethod
    def _create_batch(cls, env=None, **vals):
        env = env or cls.env
        values = {
            'customer_id': cls.customer.id,
            'reference': 'SO-2026-001',
            'section_id': cls.section.id,
            'sub_section_id': cls.sub_section.id,
            'contract_num': 'CPN-77',
            'batch_type': 'long distance',
            'pricing_type': 'weight',
            'rate_by_weight': 45.0,
        }
        values.update(vals)
        return env['load.dispatch'].create(values)

    @classmethod
    def _trip_vals(cls, batch, truck, **vals):
        values = {
            'load_id': batch.id,
            'truck_id': truck.id,
            'trailer_id': truck.trailer_id.id,
            'driver_id': truck.driver_id.id,
            'pickup_city': cls.city_origin.id,
            'pickup_address': 'Port Warehouse 4',
            'delivery_state': cls.state_b.id,
            'delivery_city': cls.city_dest.id,
            'delivery_address': 'Main Depot',
            'consignee_id': cls.consignee.id,
            'batch_type': 'long distance',
            'pricing_type': 'weight',
            'rate_by_weight': 45.0,
            'tons': 28.0,
            'truck_capacity': truck.capacity,
            'trailer_capacity': truck.trailer_id.capacity,
            'trip_to_batch_rate': 30.0,
            'waybill': 'WB-0001',
            'service_order': 'SVC-11',
            'lti_no': 'LTI-501',
        }
        values.update(vals)
        return values

    @classmethod
    def _create_trip(cls, batch, truck, env=None, **vals):
        env = env or cls.env
        return env['load.line.dispatch'].create(cls._trip_vals(batch, truck, **vals))

    @staticmethod
    def _complete(trips):
        for trip in trips:
            trip.dispatch_trip()
            trip.mark_as_loaded()
            trip.start_trip()
            trip.mark_as_arrived()
            trip.mark_as_finished()
            trip.complete_load()
        return trips
