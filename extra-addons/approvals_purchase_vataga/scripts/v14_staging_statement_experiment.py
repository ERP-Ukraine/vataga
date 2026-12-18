# Own TEST accounting only. Every business change rolls back via UserError.
# No PO confirmation, bank export, supplier send, settings, sudo or SQL.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only normal user')
po = env['purchase.order'].browse(17063).exists()
line = env['approval.product.line'].browse(153).exists()
if (not po or po.create_uid.id != env.uid or po.name != 'P16814'
        or po.origin != 'TESTV1400005' or po.state != 'draft' or po.invoice_ids
        or po.advance_move_line_ids or po.purchase_advances
        or line.purchase_order_line_id.order_id != po):
    raise UserError('Own clean TEST fixture only')
report = {}
try:
    manual = env['purchase.advance'].create({'purchase_id': po.id, 'amount': 20, 'date': '2026-12-16'})
    env.flush_all()
    line.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
    report['manual_without_confirmation'] = line.read(['vataga_payment_status', 'vataga_payment_date'])
    manual.unlink()
    journal = env['account.journal'].search([
        ('type', '=', 'bank'), ('company_id', '=', po.company_id.id),
        ('currency_id', 'in', [False, po.currency_id.id])], limit=1)
    payable = po.partner_id.with_company(po.company_id).property_account_payable_id
    if not journal or not payable:
        raise UserError('No compatible bank journal/payable; do not change settings')
    statement = env['account.bank.statement.line'].create({
        'journal_id': journal.id, 'partner_id': po.partner_id.id,
        'payment_ref': 'TEST V14 rollback direct bank statement',
        'date': '2026-12-16', 'amount': -20, 'counterpart_account_id': payable.id})
    counterpart = statement.move_id.line_ids.filtered(lambda item: item.account_id == payable)
    counterpart.write({'linked_purchase_order_id': po.id})
    env.flush_all()
    po.invalidate_recordset(['advance_move_line_ids'])
    line.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
    report['direct_statement'] = {
        'posted': statement.move_id.state,
        'native_totals': po.read(['advance_total_amount', 'advance_total_converted_amount']),
        'native_ledger': po.advance_move_line_ids.read(['payment_id', 'statement_line_id', 'parent_state', 'balance']),
        'registry': line.read(['vataga_payment_status', 'vataga_payment_date']),
        'status_pass': line.vataga_payment_status == 'partial',
        'date_pass': str(line.vataga_payment_date) == '2026-12-16'}
except Exception as error:
    report['blocked_error'] = str(error)
raise UserError('All TEST changes rolled back: ' + str(report))
