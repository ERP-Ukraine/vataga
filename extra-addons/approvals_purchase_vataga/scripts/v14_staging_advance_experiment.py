# Manual staging TEST experiment, NOT read-only. All business changes are
# rolled back by the final UserError. Never bind to a working model/menu.
# IDs below identify fixtures created for this acceptance run, not business logic.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Only staging and normal current-user permissions are allowed.')
po = env['purchase.order'].browse(17062).exists()
if (not po or po.create_uid.id != env.uid or po.origin != 'TESTV1400003'
        or po.state != 'draft' or len(po.order_line) != 1
        or not po.partner_id.name.startswith('TEST V14 20261218 fixture ')):
    raise UserError('Own TEST fixture guard failed; no changes allowed.')
report = {'database': env.cr.dbname, 'uid': env.uid, 'steps': []}
report['steps'].append(('baseline', po.read([
    'advance_total_amount', 'advance_total_converted_amount',
    'advance_move_line_ids', 'purchase_advances'])))
advance = env['purchase.advance'].create({
    'purchase_id': po.id, 'company_id': po.company_id.id,
    'date': '2026-12-17', 'amount': 20,
})
report['steps'].append(('manual_20', po.read([
    'advance_total_amount', 'advance_total_converted_amount',
    'advance_move_line_ids', 'purchase_advances'])))
advance.write({'amount': po.amount_total})
report['steps'].append(('manual_full', po.read([
    'advance_total_amount', 'advance_total_converted_amount'])))
report['manual_advance'] = advance.read(['amount', 'converted_amount', 'date'])
report['manual_registry'] = env['approval.product.line'].browse(151).read([
    'vataga_payment_status', 'vataga_payment_date'])
# No commit, SQL, elevated environment, account/bank export or document send.
raise UserError('TEST changes rolled back: ' + str(report))
