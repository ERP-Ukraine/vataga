# Read-only checks of own TEST fixtures and aggregate timing, normal user.
# No document contents from working records are returned.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging normal user only')
report = {'database': env.cr.dbname, 'uid': env.uid,
          'default_supplier_id': env.company.vataga_default_supplier_id.id}
request = env['approval.request'].browse(2261)
wizard_request = env['approval.request'].browse(2262)
if (request.name != 'TESTV1400005' or wizard_request.name != 'TESTV1400006'
        or request.create_uid.id != env.uid or wizard_request.create_uid.id != env.uid):
    raise UserError('Own TEST fixtures only')
report['mixed_request'] = {
    'project': request.vataga_project_account_id.id,
    'employees': [request.x_studio_iniciation.id, request.x_studio_who_recived.id],
    'count': request.purchase_order_count, 'orders': []}
for po in request._vataga_related_purchase_orders():
    lines = []
    for line in po.order_line:
        if not line.display_type:
            lines.append({'quantity': line.product_qty, 'price': line.price_unit,
                          'uom': line.product_uom.id})
    report['mixed_request']['orders'].append({
        'id': po.id, 'number': po.name, 'state': po.state, 'vendor': po.partner_id.id,
        'project': po.project_account_id.id, 'lines': lines})
report['wizard_lines'] = []
for line in wizard_request.product_line_ids:
    sellers = []
    for seller in line.product_id.seller_ids:
        sellers.append({'id': seller.id, 'vendor': seller.partner_id.id, 'price': seller.price})
    report['wizard_lines'].append({
        'line': line.id, 'product': line.product_id.id, 'quantity': line.quantity,
        'line_uom': line.product_uom_id.id, 'product_uom': line.product_id.uom_id.id,
        'purchase_uom': line.product_id.uom_po_id.id, 'url': line.vataga_product_url,
        'sellers': sellers})
for model_name in ['product.product', 'product.template']:
    report[model_name + '_modal_count'] = env[model_name].search_count([
        ('name', '=', 'TEST V14 wizard modal product'), ('create_uid', '=', env.uid)])
model = env['approval.product.line'].with_context(vataga_purchase_registry=True)
domain = [('approval_request_id.approval_type', '=', 'purchase')]
columns = ['vataga_payment_status', 'vataga_receipt_status',
           'vataga_planned_receipt_date', 'vataga_payment_date']
report['performance'] = {'visible_rows': model.search_count(domain), 'measurements': []}
for order in ['id'] + columns:
    start = datetime.datetime.now()
    rows = model.search_read(domain, ['id'] + columns, limit=80, order=order + ' desc')
    elapsed = (datetime.datetime.now() - start).total_seconds()
    report['performance']['measurements'].append({'order': order, 'rows': len(rows), 'seconds': elapsed})
report['mixed_registry'] = model.search_read([('approval_request_id', '=', request.id)], [
    'vataga_employee_initiator_id', 'vataga_employee_recipient_id', 'quantity',
    'vataga_purchase_order_id'] + columns)
report['rollback_payment_count'] = env['account.payment'].search_count([('ref', 'ilike', 'TEST V14 rollback')])
report['rollback_statement_count'] = env['account.bank.statement.line'].search_count([
    ('payment_ref', 'ilike', 'TEST V14 rollback')])
raise UserError(str(report))
