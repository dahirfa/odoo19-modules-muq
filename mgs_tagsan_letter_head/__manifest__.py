{
    'name': 'TAGSAN Letterhead Layout',
    'version': '18.0.1.1.0',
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
