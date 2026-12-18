# Manual TEST fixture setup, NOT read-only. Run only via an unbound TEST
# server action on the named neutralized staging database, as current user.
# Creates own TEST catalog records only; never changes existing records,
# company settings, groups, prices of working products or documents.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Only the staging database and normal current-user permissions are allowed.')

prefix = 'TEST V14 20261218 fixture '
partners = []
for suffix in ['vendor A', 'vendor B']:
    name = prefix + suffix
    partner = env['res.partner'].with_context(active_test=False).search([
        ('name', '=', name), ('company_id', '=', env.company.id)])
    if len(partner) > 1 or (partner and partner.create_uid.id != env.uid):
        raise UserError('Fixture name collision: do not change existing records.')
    if not partner:
        partner = env['res.partner'].create({
            'name': name, 'supplier_rank': 1, 'company_id': env.company.id,
        })
    partners.append(partner)

product = env['product.product'].with_context(active_test=False).search([
    ('name', '=', prefix + 'product A'), ('company_id', '=', env.company.id)])
if len(product) > 1 or (product and product.create_uid.id != env.uid):
    raise UserError('Fixture name collision: do not change existing records.')
if not product:
    product = env['product.product'].create({
        'name': prefix + 'product A', 'detailed_type': 'product',
        'purchase_ok': True, 'sale_ok': False, 'company_id': env.company.id,
        'uom_id': env.ref('uom.product_uom_unit').id,
        'uom_po_id': env.ref('uom.product_uom_unit').id,
    })
for partner, price in [(partners[0], 10), (partners[1], 12)]:
    info = env['product.supplierinfo'].search([
        ('product_tmpl_id', '=', product.product_tmpl_id.id),
        ('partner_id', '=', partner.id), ('company_id', '=', env.company.id)])
    if not info:
        env['product.supplierinfo'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'partner_id': partner.id, 'company_id': env.company.id,
            'currency_id': env.company.currency_id.id, 'min_qty': 0, 'price': price,
        })

# A normal returned action commits fixture creation; UserError would roll it
# back. Opening the resulting TEST product also allows UI verification.
action = {
    'type': 'ir.actions.act_window', 'name': 'TEST V14 catalog fixture',
    'res_model': 'product.product', 'res_id': product.id,
    'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current',
}
