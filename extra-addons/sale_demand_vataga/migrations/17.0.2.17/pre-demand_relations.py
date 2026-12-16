from odoo.addons.sale_demand_vataga.migration_utils import prepare_relation


def migrate(cr, version):
    # Must precede _auto_init of both sides of the invoice M2M.
    prepare_relation(cr, 'invoice')
    # During an in-process registry reload, the inverse on analytic accounts
    # may already include the installed purchase extension too. Prepare both
    # tables before any analytic-account _auto_init can create them itself.
    cr.execute("""SELECT 1 FROM ir_module_module WHERE name = 'purchase_demand_vataga'
        AND state IN ('installed', 'to upgrade')""")
    if cr.fetchone():
        prepare_relation(cr, 'purchase')
