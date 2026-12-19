# Manual TEST regression, NOT read-only. Final UserError rolls back all
# accounting changes. No bank export/send or PO confirmation. No sudo/SQL.
# Set TEST_CURRENCY_XMLID to 'base.USD' for a separate rollback run, only if
# that currency is already active. Never change currency/company settings.
TEST_CURRENCY_XMLID = False
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only, normal current user.')
po = env['purchase.order'].browse(17062).exists()
registry = env['approval.product.line'].browse(151).exists()
if (not po or po.create_uid.id != env.uid or po.origin != 'TESTV1400003'
        or po.state != 'draft' or not po.partner_id.name.startswith('TEST V14 20261218 fixture ')
        or registry.approval_request_id.name != 'TESTV1400003'
        or registry.purchase_order_line_id.order_id != po):
    raise UserError('Own TEST fixture guard failed.')
report = {'database': env.cr.dbname, 'steps': []}
try:
    if TEST_CURRENCY_XMLID:
        currency = env.ref(TEST_CURRENCY_XMLID)
        if not currency.active:
            raise UserError('Currency inactive; do not alter settings for tests.')
        po.write({'currency_id': currency.id})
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
    report['currency_ids'] = [po.company_id.currency_id.id, po.currency_id.id]
    report['native_total_currency_fields'] = [
        po._fields['advance_total_amount'].currency_field,
        po._fields['advance_total_converted_amount'].currency_field,
    ]
    payments = env['account.payment']
    for amount, payment_date in [(20, '2026-12-17'), (23.2, '2026-12-18')]:
        payment = env['account.payment'].create({
            'payment_type': 'outbound', 'partner_type': 'supplier',
            'partner_id': po.partner_id.id, 'amount': amount, 'date': payment_date,
            'currency_id': po.currency_id.id, 'journal_id': journal.id,
            'payment_method_line_id': manual.id, 'ref': 'TEST V14 rollback prebill advance',
        })
        counterpart = payment.move_id.line_ids.filtered(lambda item: item.account_id == payment.destination_account_id)
        counterpart.write({'linked_purchase_order_id': po.id})
        payment.action_post()
        payments |= payment
        env.flush_all()
        po.invalidate_recordset(['advance_move_line_ids'])
        registry.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
        projected = registry.read(['vataga_payment_status', 'vataga_payment_date'])
        expected = 'partial' if amount == 20 else ('paid' if payment.is_matched else 'in_payment')
        report['steps'].append({
            'po': po.read(['amount_total', 'advance_total_amount', 'advance_total_converted_amount', 'advance_move_line_ids']),
            'native_advances': po.advance_move_line_ids.read([
                'balance', 'amount_currency', 'currency_id', 'company_currency_id',
                'linked_purchase_order_id', 'payment_id', 'parent_state', 'date']),
            'registry': projected,
            'expected_status': expected,
            'status_pass': projected[0]['vataga_payment_status'] == expected,
            'date_pass': str(projected[0]['vataga_payment_date']) == payment_date,
        })
    if not TEST_CURRENCY_XMLID:
        liquidity = env['account.move.line']
        for payment in payments:
            liquidity |= payment._seek_for_lines()[0]
        if len(liquidity.account_id) != 1:
            raise UserError('Ambiguous native outstanding account; do not alter settings.')
        statement = env['account.bank.statement.line'].create({
            'journal_id': journal.id, 'partner_id': po.partner_id.id,
            'payment_ref': 'TEST V14 rollback bank settlement',
            'date': '2026-12-19', 'amount': -43.2,
            'counterpart_account_id': liquidity.account_id.id,
        })
        counterpart = statement.move_id.line_ids.filtered(lambda item: item.account_id == liquidity.account_id)
        (liquidity | counterpart).reconcile()
        env.flush_all()
        po.invalidate_recordset(['advance_move_line_ids'])
        registry.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
        report['bank_matched'] = {
            'payments': payments.read(['state', 'date', 'bank_payment_date', 'is_matched']),
            'registry': registry.read(['vataga_payment_status', 'vataga_payment_date']),
            'native_totals': po.read(['advance_total_amount', 'advance_total_converted_amount']),
        }
        po.button_cancel()
        report['cancelled_po'] = registry.read([
            'vataga_payment_status', 'vataga_payment_date', 'vataga_receipt_status'])
except Exception as error:
    report['blocked_error'] = str(error)
raise UserError('TEST changes rolled back: ' + str(report))
