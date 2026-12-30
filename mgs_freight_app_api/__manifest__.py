{
    'name': 'MGS Freight Customer App API',
    'version': '19.0.1.6.1',
    'category': 'Industries',
    'summary': 'REST API for the Maanshiil customer mobile app (read-only freight, statement and notifications)',
    'description': """
Backend for the customer mobile app.

* Sign-in with the customer's Odoo portal account (Odoo's own password check,
  login cooldown and email code / two-factor authentication).
* Read-only endpoints for balance, statement, receipts and deliveries,
  always limited to the signed-in customer's own records.
* Profile update (phone and address only).
* In-app notifications, push notifications through Firebase Cloud Messaging,
  and announcements composed in Odoo.
* Minimum app version and branch contacts for the app.
""",
    'author': 'Meisour Global Solutions',
    'website': 'https://www.meisour.com',
    'depends': [
        'base',
        'mail',
        'portal',
        'auth_signup',
        'auth_totp_mail',
        'account',
        'mgs_freight',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ir_config_parameter.xml',
        'data/ir_cron.xml',
        'data/mail_template_app_invitation.xml',
        'views/app_announcement_views.xml',
        'views/app_branch_views.xml',
        'views/app_notification_views.xml',
        'views/app_device_views.xml',
        'views/app_access_views.xml',
        'views/menus.xml',
        'views/res_config_settings_views.xml',
    ],
    'license': 'OPL-1',
    'installable': True,
    'application': False,
}
