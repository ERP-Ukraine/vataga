{
    'name': 'Manufacturing for Vataga',
    'summary': 'Manufacturing Customization',
    'author': 'ERP Ukraine LLC',
    'website': 'https://erp.co.ua',
    'support': 'support@erp.co.ua',
    'summary': 'Manufacturing Orders & BOMs',
    'depends': [
        'mrp',
        'mrp_workorder',
        'barcodes',
    ],
    'version': '1.4.16',
    'license': 'LGPL-3',
    'auto_install': True,
    'demo': [],
    'data': [
        'views/mrp_workorder_views.xml',
        'views/shop_floor_components_views.xml',
        'security/ir.model.access.csv',
        'data/mail_message_subtype.xml',
        'wizard/component_availability_views.xml',
    ],
    'installable': True,
    'application': False,
    'assets': {
        'web.qunit_suite_tests': [
            'mrp_vataga/static/tests/employee_progress_tests.js',
            'mrp_vataga/static/tests/operator_identity_tests.js',
        ],
        'web.assets_backend': [
            'mrp_vataga/static/src/shop_floor/employee_progress.js',
            'mrp_vataga/static/src/shop_floor/employee_progress.xml',
            'mrp_vataga/static/src/shop_floor/operator_identity.js',
            'mrp_vataga/static/src/shop_floor/dispatch.js',
            'mrp_vataga/static/src/shop_floor/dispatch.xml',
            'mrp_vataga/static/src/chatter/bom_chatter.xml',
            'mrp_vataga/static/src/chatter/bom_chatter.js',
            'mrp_vataga/static/src/chatter/bom_chatter.scss',
            'mrp_vataga/static/src/bom_overview/bom_overview_filter.xml',
            'mrp_vataga/static/src/bom_overview/bom_overview_filter.js',
        ]
    },
}
