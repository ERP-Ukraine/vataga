from odoo.addons.sale_demand_vataga.migration_utils import prepare_relation


def migrate(cr, version):
    prepare_relation(cr, 'purchase')
