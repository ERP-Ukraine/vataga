# Own TEST records only. Final UserError rolls back every attempted change.
# Not TransactionCase/HttpCase. No elevated environments or user changes.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only, normal current user.')
request = env['approval.request'].browse(2259).exists()
line = env['approval.product.line'].browse(151).exists()
if (not request or request.create_uid.id != env.uid
        or request.name != 'TESTV1400003' or request.product_line_ids != line
        or request.request_status != 'approved'):
    raise UserError('Own TEST fixture guard failed.')
report = {'database': env.cr.dbname, 'uid': env.uid, 'guards': {}}
for label, operation in [
    ('quantity', lambda: line.write({'quantity': 99})),
    ('description', lambda: line.write({'description': 'TEST forbidden edit'})),
    ('url', lambda: line.write({'vataga_product_url': 'https://example.com/forbidden'})),
    ('o2m_quantity', lambda: request.write({'product_line_ids': [(1, line.id, {'quantity': 99})]})),
    ('supplier_after_rfq', lambda: line.write({'vataga_supplier_id': False})),
    ('delete_line_with_history', lambda: line.unlink()),
    ('delete_approved_request', lambda: request.unlink()),
    ('repeat_rfq', lambda: request.action_create_purchase_orders()),
]:
    try:
        operation()
        report['guards'][label] = 'UNEXPECTED ALLOW'
    except Exception as error:
        if not isinstance(error, UserError):
            raise UserError('Unexpected TEST error; all changes rolled back: ' + str(error))
        report['guards'][label] = str(error)
before = line.read(['quantity', 'description', 'vataga_product_url', 'purchase_order_line_id'])
line.write({'vataga_comment': 'TEST post-RFQ comment rollback'})
report['post_rfq_comment'] = line.vataga_comment
request.action_archive()
report['archive'] = {
    'active': request.active, 'status': request.request_status,
    'lines': request.product_line_ids.ids,
    'po_ids': request._vataga_related_purchase_orders().ids,
}
request.action_unarchive()
copy = request.copy()
report['copy'] = {
    'new_number': copy.name, 'new_status': copy.request_status,
    'owner_is_current': copy.request_owner_id.id == env.uid,
    'rfq_marker': copy.vataga_rfq_created,
    'links': copy.product_line_ids.purchase_order_line_id.ids,
    'selected_vendor': copy.product_line_ids.vataga_selected_supplier_id.ids,
    'comments': copy.product_line_ids.mapped('vataga_comment'),
}
report['original_terms_preserved'] = before == line.read([
    'quantity', 'description', 'vataga_product_url', 'purchase_order_line_id'])
raise UserError('TEST changes rolled back: ' + str(report))
