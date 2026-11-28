# -*- coding: utf-8 -*-
# Part of Softhealer Technologies

{
    "name": "All In One Backdate - Advance | Change Effective Date | Sale Backdate | Purchase Backdate | Accounting Backdate | Invoice Backdate | Inventory Backdate | MRP Backdate | Manufacturing Backdate",
    "author" : "Softhealer Technologies",
    "website": "https://www.softhealer.com",
    "support": "support@softhealer.com",
    "category": "Extra Tools",
    "summary": "Backdate Remarks Confirmation Backdate Mass Backdate Sale Order Backdate Purchase Order Backdate Custom Backdate Bill Backdate Payment Backdate Picking Backdate Scrap Backdate All Inventory Backdate All Stock Transfer Backdate all backdate Change effective date change effective dates effective date changes in effective date effective date change stock effective date change inventory effective date change in stock effective date change in inventory effective date change stock move effective date change product move effective date change incoming order effective date change delivery order effective date change internal transfer Change effective date change effective dates effective date changes in effective date effective date change sale effective dates change in sale effective date change sale order effective dates change in sale order effective dates change sales effective dates change sales orders effective dates change sale orders effective dates change quotation effective date change in SO effective date change SO Change effective date change effective dates effective date changes in effective date effective date change purchase effective date change in purchase effective date change in purchase order effective date change in PO effective date change PO Change effective date change effective dates effective date changes in effective date effective date change in account Change effective date invoice Change effective date bill Change effective date invoices Change effective date bills Change effective date debit note Change effective date credit note Change effective date in debit note Change effective date in payment Change effective date Change effective date change effective dates effective date changes in effective date effective date change mrp effective date change mrp effective date change Manufacturing effective date change stock move effective date change product move effective date change in mrp effective date change in manufacturing Odoo",
    "description": """Our module is useful for confirm sales, purchase, accounting, MRP & inventory orders with selected confirmation backdate. You can put a custom backdate and remarks. You can mass assign backdate in one click. This selected date and remarks are also reflects in the stock moves, product moves & journal entries.""",
    "version": "19.0.1.0.0",
    "depends": ["stock_account", "mrp", "purchase", "sale_management",
                # 19.0: declared explicitly, the code overrides/uses them
                # (picking.sale_id / purchase_id, _prepare_procurement_values,
                # _prepare_stock_move_vals, production fields in valuation)
                "sale_stock", "purchase_stock", "mrp_account"],
    "data": [

        # 'sh_mrp_backdate/security/ir.model.access.csv',
        # 'sh_mrp_backdate/security/sh_mrp_backdate_groups.xml',
        # 'sh_mrp_backdate/wizard/mrp_backdate_wizard_views.xml',
        # 'sh_mrp_backdate/views/mrp_config_settings_views.xml',
        # 'sh_mrp_backdate/views/mrp_production_views.xml',
        # 'sh_mrp_backdate/views/stock_move_views.xml',
        # 'sh_mrp_backdate/views/stock_move_line_views.xml',
        # 'sh_mrp_backdate/data/mrp_production_data.xml',

        'sh_purchase_backdate/security/ir.model.access.csv',
        'sh_purchase_backdate/security/sh_purchase_backdate_groups.xml',
        'sh_purchase_backdate/data/purchase_order_data.xml',
        'sh_purchase_backdate/wizard/sh_mass_assign_backdate_wizard_views.xml',
        'sh_purchase_backdate/views/res_config_settings_views.xml',
        'sh_purchase_backdate/views/purchase_order_views.xml',
        'sh_purchase_backdate/views/account_move_views.xml',
        'sh_purchase_backdate/views/stock_picking_views.xml',
        'sh_purchase_backdate/views/stock_move_views.xml',
        'sh_purchase_backdate/views/stock_move_line_views.xml',

        'sh_sale_backdate/security/ir.model.access.csv',
        'sh_sale_backdate/security/sh_sale_backdate_groups.xml',
        'sh_sale_backdate/data/sale_order_data.xml',
        'sh_sale_backdate/wizard/sh_mass_assign_backdate_wizard_views.xml',
        'sh_sale_backdate/views/res_config_settings_views.xml',
        'sh_sale_backdate/views/sale_order_views.xml',
        'sh_sale_backdate/views/account_move_views.xml',
        'sh_sale_backdate/views/stock_picking_views.xml',
        'sh_sale_backdate/views/stock_move_views.xml',
        'sh_sale_backdate/views/stock_move_line_views.xml',  


        # 'sh_stock_backdate/security/ir.model.access.csv',
        # 'sh_stock_backdate/security/sh_stock_backdate_groups.xml',
        # 'sh_stock_backdate/data/stock_picking_data.xml',
        # 'sh_stock_backdate/data/stock_scrap_data.xml',
        # 'sh_stock_backdate/wizard/sh_picking_backdate_wizard_views.xml',
        # 'sh_stock_backdate/wizard/sh_scrap_backdate_wizard_views.xml',
        # 'sh_stock_backdate/views/res_config_settings_views.xml',
        # 'sh_stock_backdate/views/stock_picking_views.xml',
        # 'sh_stock_backdate/views/stock_move_views.xml',
        # 'sh_stock_backdate/views/stock_scrap_views.xml',
        # 'sh_stock_backdate/views/stock_move_line_views.xml',

        # 'sh_account_backdate/security/ir.model.access.csv',
        # 'sh_account_backdate/security/sh_account_backdate_groups.xml',
        # 'sh_account_backdate/data/account_move_data.xml',
        # 'sh_account_backdate/data/account_payment_data.xml',
        # 'sh_account_backdate/wizard/sh_invoice_backdate_wizard_views.xml',
        # 'sh_account_backdate/wizard/sh_payment_backdate_wizard_views.xml',
        # 'sh_account_backdate/views/res_config_settings_views.xml',
        # 'sh_account_backdate/views/account_move_views.xml',
        # 'sh_account_backdate/views/account_payment_views.xml',
    ],

    "auto_install": False,
    "installable": True,
    "application": True,
    "images": ["static/description/background.gif",],     
    "license": "OPL-1",
    "price": 85.66,
    "currency": "EUR" 
}
