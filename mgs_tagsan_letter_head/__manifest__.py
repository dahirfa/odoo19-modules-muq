{
    'name': 'TAGSAN Letterhead Layout',
    'version': '19.0.1.0.0',
    'author': 'Meisour Solutions',
    'depends': ['web'],
    'data': [
        'data/report_paperformat.xml',
        'views/report_layout.xml',
    ],
    'assets': {
        'web.report_assets_common': [
            'mgs_tagsan_letter_head/static/src/css/report.css',
        ],
    },
    'license': 'LGPL-3',
}
