# Manual staging TEST experiment, NOT read-only. Final UserError rolls back
# all accounting changes. Do not bind to a working model/menu. No bank export.
# Fixture IDs belong to this run only and are guarded by owner/name/state.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only, normal current user.')
po = env['purchase.order'].browse(17062).exists()
if (not po or po.create_uid.id != env.uid or po.origin != 'TESTV1400003'
        or po.state != 'draft' or len(po.order_line) != 1
        or not po.partner_id.name.startswith('TEST V14 20261218 fixture ')):
    raise UserError('Own TEST fixture guard failed.')
report = {'database': env.cr.dbname, 'uid': env.uid, 'steps': []}
try:
    pol = po.order_line
    bill = env['account.move'].create({
        'move_type': 'in_invoice', 'partner_id': po.partner_id.id,
        'company_id': po.company_id.id, 'currency_id': po.currency_id.id,
        'invoice_date': '2026-12-18', 'ref': 'TEST V14 rollback advance experiment',
        'invoice_line_ids': [(0, 0, {
            'product_id': pol.product_id.id, 'name': 'TEST V14 rollback invoice line',
            'quantity': 3, 'price_unit': 12, 'purchase_line_id': pol.id,
            'tax_ids': [(6, 0, pol.taxes_id.ids)],
        })],
    })
    for phase in ['draft', 'posted', 'partial', 'full']:
        if phase == 'posted':
            bill.action_post()
        if phase in ['partial', 'full']:
            amount = 10 if phase == 'partial' else bill.amount_residual
            wizard = env['account.payment.register'].with_context(
                active_model='account.move', active_ids=bill.ids).create({
                    'amount': amount, 'payment_date': '2026-12-18',
                })
            manual = wizard.available_payment_method_line_ids.filtered(
                lambda line: line.code == 'manual')[:1]
            if not manual:
                raise UserError('No native manual payment method; no payment/export allowed.')
            wizard.write({'payment_method_line_id': manual.id})
            payments = wizard._create_payments()
            report[phase + '_payments'] = payments.read([
                'state', 'amount', 'date', 'bank_payment_date'])
        report['steps'].append((phase, {
            'bill': bill.read(['state', 'amount_total', 'amount_residual', 'payment_state']),
            'po': po.read(['advance_total_amount', 'advance_total_converted_amount', 'advance_move_line_ids']),
            'links': bill.line_ids.read(['display_type', 'balance', 'linked_purchase_order_id',
                                        'purchase_line_id', 'payment_id', 'parent_state']),
            'registry': env['approval.product.line'].browse(151).read([
                'vataga_payment_status', 'vataga_payment_date']),
        }))
except Exception as error:
    report['blocked_error'] = str(error)
raise UserError('TEST changes rolled back: ' + str(report))
