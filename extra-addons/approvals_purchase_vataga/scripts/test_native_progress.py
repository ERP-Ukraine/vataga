"""Isolated Community17 adapter test, NOT an Enterprise workflow test.

Run in Odoo shell on a disposable TEST database only. Native purchase and
account records/reconciliations are real; the approval evidence row is an
explicit adapter fixture. The entire transaction is rolled back. Never run
on shared staging/production. No real bank transaction or dispatch occurs.
"""
from datetime import date
from types import SimpleNamespace, MethodType
from time import perf_counter

from odoo.tools import SQL
from odoo.tools.query import Query
from odoo.addons.approvals_purchase_vataga.models.registry_progress import ApprovalProductLine

assert env.cr.dbname.startswith(('vataga_test_', 'vataga_copy_diag_')), 'Disposable native TEST database required'
assert 'approval.request' not in env, 'This adapter test does not replace Enterprise acceptance'
checks = []


def check(label, condition):
    assert condition, label
    checks.append(label)


company = env.company
Account = env['account.account']
expense = Account.create({'name': 'TEST V14 Expense', 'code': 'VT1401', 'account_type': 'expense', 'company_id': company.id})
payable = Account.create({'name': 'TEST V14 Payable', 'code': 'VT1402', 'account_type': 'liability_payable', 'reconcile': True, 'company_id': company.id})
cash = Account.create({'name': 'TEST V14 Bank', 'code': 'VT1403', 'account_type': 'asset_cash', 'company_id': company.id})
outstanding = Account.create({'name': 'TEST V14 Outstanding', 'code': 'VT1404', 'account_type': 'asset_current', 'reconcile': True, 'company_id': company.id})
journal = env['account.journal'].create({'name': 'TEST V14 Bills', 'code': 'TV14', 'type': 'purchase', 'company_id': company.id, 'default_account_id': expense.id})
bank = env['account.journal'].create({'name': 'TEST V14 Bank', 'code': 'BV14', 'type': 'bank', 'company_id': company.id, 'default_account_id': cash.id})
bank.outbound_payment_method_line_ids.payment_account_id = outstanding
vendor = env['res.partner'].create({'name': 'TEST V14 Supplier', 'supplier_rank': 1, 'property_account_payable_id': payable.id})
product = env['product.product'].create({'name': 'TEST V14 Service', 'type': 'service', 'purchase_ok': True,
                                       'supplier_taxes_id': [(5, 0, 0)], 'property_account_expense_id': expense.id})
order = env['purchase.order'].create({'partner_id': vendor.id, 'order_line': [(0, 0, {
    'product_id': product.id, 'name': 'TEST V14 Service', 'product_qty': 10,
    'product_uom': product.uom_po_id.id, 'price_unit': 10, 'taxes_id': [(5, 0, 0)],
    'date_planned': '2026-12-25 12:00:00'})]})
order.button_confirm()
line = order.order_line
assert line.qty_received_method == 'manual'
fixture_id = 900001
adapter = SimpleNamespace(env=env)
adapter._vataga_purchase_matches_sql = lambda ids=None: SQL(
    'SELECT %s AS id, %s AS purchase_line_id, %s AS order_id, %s::varchar AS order_name',
    fixture_id, line.id, line.order_id.id, line.order_id.name)
adapter._vataga_visible_financials = MethodType(ApprovalProductLine._vataga_visible_financials, adapter)
adapter._vataga_visible_payment_dates = MethodType(ApprovalProductLine._vataga_visible_payment_dates, adapter)
adapter._vataga_visible_prebill_advances = MethodType(ApprovalProductLine._vataga_visible_prebill_advances, adapter)
adapter._vataga_progress_rows = MethodType(ApprovalProductLine._vataga_progress_rows, adapter)

initial = adapter._vataga_progress_rows()[fixture_id]
check('native RFQ/PO without posted bill', initial[0] == 'not_invoiced' and initial[1] == 'pending' and not initial[3])
check('native planned receipt timestamp', str(initial[2]) == '2026-12-25 12:00:00')
line.qty_received = 4
check('native partial net receipt', adapter._vataga_progress_rows()[fixture_id][1] == 'partial')
line.qty_received = 10
check('native full net receipt', adapter._vataga_progress_rows()[fixture_id][1] == 'full')
line.qty_received = 0
check('native receipt reduced after full return', adapter._vataga_progress_rows()[fixture_id][1] == 'pending')

bill = env['account.move'].with_context(default_move_type='in_invoice').create({
    'move_type': 'in_invoice', 'partner_id': vendor.id, 'journal_id': journal.id,
    'invoice_date': '2026-12-01', 'invoice_line_ids': [(0, 0, {
        'product_id': product.id, 'name': 'TEST V14 Vendor bill', 'quantity': 10,
        'price_unit': 10, 'account_id': expense.id, 'purchase_line_id': line.id,
        'tax_ids': [(5, 0, 0)]})]})
bill.action_post()
check('native unpaid posted bill', adapter._vataga_progress_rows()[fixture_id][0] == 'not_paid')
payments = env['account.payment']
for amount, day in [(40, date(2026, 12, 16)), (60, date(2026, 12, 18))]:
    wizard = env['account.payment.register'].with_context(active_model='account.move', active_ids=bill.ids).create({
        'journal_id': bank.id, 'amount': amount, 'payment_date': day,
        'payment_method_line_id': bank.outbound_payment_method_line_ids[:1].id})
    payments |= wizard._create_payments()
    values = adapter._vataga_progress_rows()[fixture_id]
    check('actual payment date ' + str(day), values[3] == day and values[3] != bill.invoice_date)
    check('native payment_state reused ' + str(amount), values[0] == bill.payment_state)

check('latest payment date', adapter._vataga_progress_rows()[fixture_id][3] == date(2026, 12, 18))

# Native stock returns, not a fabricated receipt flag or an override of qty.
stock_product = env['product.product'].create({'name': 'TEST V14 Stock product', 'type': 'product', 'purchase_ok': True})
stock_order = env['purchase.order'].create({'partner_id': vendor.id, 'order_line': [(0, 0, {
    'product_id': stock_product.id, 'name': 'TEST V14 Stock line', 'product_qty': 10,
    'product_uom': stock_product.uom_po_id.id, 'price_unit': 10, 'date_planned': '2026-12-26 12:00:00'})]})
stock_order.button_confirm()
invoice_line = line
line = stock_order.order_line
picking = stock_order.picking_ids
picking.move_ids.quantity = 10
picking.move_ids.picked = True
picking.button_validate()
check('actual native stock receipt', stock_order.order_line.qty_received == 10)
check('projection of actual native stock receipt', adapter._vataga_progress_rows()[fixture_id][1] == 'full')
return_wizard = env['stock.return.picking'].with_context(active_model='stock.picking', active_id=picking.id, active_ids=picking.ids).create({})
return_wizard.product_return_moves.quantity = 10
return_wizard.product_return_moves.to_refund = True
return_id, _return_type = return_wizard._create_returns()
return_picking = env['stock.picking'].browse(return_id)
return_picking.move_ids.quantity = 10
return_picking.move_ids.picked = True
return_picking.button_validate()
check('actual native full supplier return', stock_order.order_line.qty_received == 0)
check('projection of actual native supplier return', adapter._vataga_progress_rows()[fixture_id][1] == 'pending')
line = invoice_line

reader = env['res.users'].with_context(no_reset_password=True).create({
    'name': 'TEST V14 accounting reader', 'login': 'test_v14_readonly',
    'groups_id': [(6, 0, [env.ref(xmlid).id for xmlid in [
        'base.group_user', 'purchase.group_purchase_user', 'account.group_account_invoice']])],
    'company_id': company.id, 'company_ids': [(6, 0, company.ids)]})
reader_adapter = SimpleNamespace(env=env(user=reader.id))
reader_adapter._vataga_visible_payment_dates = MethodType(ApprovalProductLine._vataga_visible_payment_dates, reader_adapter)
normal, _dates = ApprovalProductLine._vataga_visible_financials(reader_adapter, line.with_user(reader))
check('actual accounting reader before denial rule', normal is not None)
env['ir.rule'].create({'name': 'TEST V14 hidden invoice', 'model_id': env['ir.model']._get_id('account.move'),
                       'domain_force': "[('id', '!=', %s)]" % bill.id})
hidden, dates = ApprovalProductLine._vataga_visible_financials(reader_adapter, line.with_user(reader))
check('hidden bill blanks financial projection without sudo', hidden is None and not dates)

query = Query(env.cr, 'approval_product_line', SQL('(SELECT %s::integer AS id)', fixture_id))
column = ApprovalProductLine._field_to_sql(adapter, 'approval_product_line', 'vataga_payment_date', query)
env.cr.execute(query.select(column))
check('typed SQL projection executes on real PostgreSQL', env.cr.fetchall() == [(date(2026, 12, 18),)])

# Projection-only throughput, explicitly NOT real staging data/performance.
# Generate evidence IDs, not business records: one real TEST POL is shared.
adapter._vataga_purchase_matches_sql = lambda ids=None: SQL(
    'SELECT g.id, %s AS purchase_line_id, %s AS order_id, %s::varchar AS order_name '
    'FROM generate_series(1,10000) AS g(id)', line.id, line.order_id.id, line.order_id.name)
started = perf_counter()
query = Query(env.cr, 'approval_product_line', SQL('(SELECT generate_series(1,10000) AS id)'))
columns = [ApprovalProductLine._field_to_sql(adapter, 'approval_product_line', name, query) for name in (
    'vataga_payment_status', 'vataga_receipt_status', 'vataga_planned_receipt_date', 'vataga_payment_date')]
query.add_where(SQL('%s >= %s::date', columns[3], date(2026, 12, 18)))
query.order = SQL('%s DESC', columns[3])
env.cr.execute(query.select(*columns))
rows = env.cr.fetchall()
elapsed = perf_counter() - started
check('10000 projection rows filtered and sorted on PostgreSQL',
      len(rows) == 10000 and all(row[3] == date(2026, 12, 18) for row in rows))
print('PROJECTION-ONLY BENCH:', round(elapsed, 3), 'seconds; 10000 evidence rows / one native TEST PO')

env.cr.rollback()
print('NATIVE ADAPTER PASS:', len(checks), checks)
