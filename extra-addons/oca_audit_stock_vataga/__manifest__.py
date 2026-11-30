{
    'name': 'Vataga OCA Audit and Stock Integration',
    'version': '17.0.1.0.1',
    'license': 'AGPL-3',
    'author': 'ERP Ukraine',
    'depends': ['auditlog', 'stock_no_negative', 'base_automation', 'mrp'],
    'post_init_hook': 'post_init_hook',
    'data': ['views/auditlog_search.xml'],
    'installable': True,
}
