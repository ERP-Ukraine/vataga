from odoo.addons.sale_demand_vataga.migration_utils import prepare_relation


def migrate(cr, version):
    # Prepare before either side of the computed/inverse M2M can create a table.
    prepare_relation(cr, 'invoice')
    cr.execute("""SELECT 1 FROM ir_module_module WHERE name = 'purchase_demand_vataga'
        AND state IN ('installed', 'to upgrade')""")
    if cr.fetchone():
        prepare_relation(cr, 'purchase')
