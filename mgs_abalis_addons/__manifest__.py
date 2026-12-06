{
    'name': 'MGS Abalis Addons',
    'version': '19.0.1.6.1',
    'summary': 'Abalis customizations: link inventory transfers to properties',
    'description': """
MGS Abalis Addons
=================

* Adds a Property Details field on inventory transfers (stock.picking)
* Shows the field on the transfer form and list views
* Prints the rent contract with the Abalis design, agreement date and tenant ID number
    """,
    'author': 'Meisour Global Solutions',
    'website': 'https://meisour.com',
    'license': 'LGPL-3',
    'depends': ['stock', 'rental_management'],
    'data': [
        'security/ir.model.access.csv',
        'views/stock_picking_views.xml',
        'views/property_details.xml',
        'views/property_project_views.xml',
        'views/account_move_views.xml',
        'views/account_payment_views.xml',
        'views/res_partner_views.xml',
        'views/tenancy_details_views.xml',
        'views/report_templates.xml',
        'report/rent_contract_report.xml',
    ],
    'assets': {
        'web.report_assets_common': [
            'mgs_abalis_addons/static/src/scss/rent_contract_report.scss',
        ],
    },
    'installable': True,
    'application': False,
}
