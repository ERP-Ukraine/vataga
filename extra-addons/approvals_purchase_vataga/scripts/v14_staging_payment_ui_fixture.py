# Persistent own TEST payment for browser filter/date/export acceptance.
# STAGING ONLY. No real bank export, supplier send or PO confirmation.
# Native manual payment and the native editable purchase link are used.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only, normal current user.')
po = env['purchase.order'].browse(17062).exists()
line = env['approval.product.line'].browse(151).exists()
if (not po or po.create_uid.id != env.uid or po.origin != 'TESTV1400003'
        or po.state != 'draft' or po.partner_id.id != 6170
        or line.approval_request_id.name != 'TESTV1400003'
        or line.purchase_order_line_id.order_id != po or po.invoice_ids or po.purchase_advances):
    raise UserError('Own TEST fixture guard failed.')
reference = 'TEST V14 UI partial prebill P16813'
payments = env['account.payment'].search([('ref', '=', reference)])
if payments:
    if (len(payments) != 1 or payments.create_uid.id != env.uid or payments.state != 'posted'
            or payments.partner_id != po.partner_id or payments.amount != 20
            or payments.company_id != po.company_id
            or payments.currency_id != po.currency_id):
        raise UserError('TEST payment identity collision; do not create another payment.')
else:
    if po.advance_move_line_ids:
        raise UserError('Unexpected TEST advance; do not add payment.')
    journal = env['account.journal']
    manual = env['account.payment.method.line']
    for candidate in env['account.journal'].search([
            ('type', '=', 'bank'), ('company_id', '=', po.company_id.id)]):
        methods = candidate.outbound_payment_method_line_ids.filtered(lambda method: method.code == 'manual')
        if methods and (not candidate.currency_id or candidate.currency_id == po.currency_id):
            journal, manual = candidate, methods[:1]
            break
    if not manual:
        raise UserError('No compatible native manual method; do not change settings.')
    payment = env['account.payment'].create({
        'payment_type': 'outbound', 'partner_type': 'supplier', 'partner_id': po.partner_id.id,
        'amount': 20, 'date': '2026-12-17', 'currency_id': po.currency_id.id,
        'journal_id': journal.id, 'payment_method_line_id': manual.id, 'ref': reference})
    counterpart = payment.move_id.line_ids.filtered(lambda item: item.account_id == payment.destination_account_id)
    counterpart.write({'linked_purchase_order_id': po.id})
    payment.action_post()
    payments = payment
env.flush_all()
po.invalidate_recordset(['advance_move_line_ids'])
line.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
if (line.vataga_payment_status != 'partial' or str(line.vataga_payment_date) != '2026-12-17'
        or not payments.move_id.line_ids.filtered(lambda item: item.linked_purchase_order_id == po)):
    raise UserError('TEST payment projection failed; entire creation rolled back.')
action = env.ref('approvals_purchase_vataga.action_purchase_registry').read()[0]
action.update({'domain': [('id', '=', line.id)],
               'context': {'vataga_purchase_registry': True, 'allowed_company_ids': env.companies.ids}})
