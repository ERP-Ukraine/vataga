# Read-only server-action preflight for the v14 work. Paste into a dedicated
# TEST Python server action in staging. No imports, SQL, sudo or record writes.
# UserError deliberately returns metadata through the normal Odoo dialog.
# No employee, contact, payment or document contents are included.
report = {'database': env.cr.dbname, 'companies': env.companies.ids, 'models': {}}
specs = {
    'approval.request': ['active', 'name', 'reference', 'request_status', 'category_id',
                         'automated_sequence', 'request_owner_id', 'product_line_ids',
                         'date_start', 'date_end', 'partner_id', 'reason',
                         'x_studio_iniciation', 'x_studio_who_recived'],
    'approval.product.line': ['product_id', 'product_uom_id', 'quantity', 'description',
                              'purchase_order_line_id', 'company_id', 'warehouse_id'],
    'purchase.order': ['receipt_status', 'date_planned', 'invoice_status', 'invoice_ids',
                       'picking_type_id', 'project_account_id', 'advance_move_line_ids',
                       'advance_total_amount', 'advance_total_converted_amount', 'purchase_advances'],
    'purchase.order.line': ['qty_received', 'qty_invoiced', 'product_qty', 'date_planned',
                            'invoice_lines', 'invoice_line_ids', 'move_ids', 'state'],
    'account.move': ['state', 'payment_state', 'amount_total', 'amount_residual',
                     'line_ids', 'invoice_line_ids', 'payment_id', 'statement_line_id'],
    'account.move.line': ['payment_id', 'statement_line_id', 'move_id',
                          'matched_debit_ids', 'matched_credit_ids', 'purchase_line_id'],
    'account.partial.reconcile': ['debit_move_id', 'credit_move_id', 'max_date'],
    'account.payment': ['state', 'date', 'move_id', 'bank_payment_date',
                        'reconciled_statement_line_ids'],
    'account.bank.statement.line': ['date', 'move_id'],
    'stock.move': ['state', 'purchase_line_id', 'origin_returned_move_id', 'quantity', 'date'],
}
for model_name in specs:
    if model_name not in env:
        report['models'][model_name] = 'MISSING MODEL'
        continue
    model = env[model_name]
    entry = {'read_acl': model.check_access_rights('read', raise_exception=False)}
    if entry['read_acl']:
        try:
            metadata = model.fields_get(attributes=[
                'type', 'relation', 'readonly', 'store', 'required', 'selection',
                'string', 'domain', 'context', 'groups', 'searchable', 'sortable'])
            names = specs[model_name]
            if model_name in ['purchase.order', 'purchase.order.line']:
                names = names + [name for name in metadata if
                                'payment' in name or 'receipt' in name or 'paid' in name or 'advance' in name]
            entry['fields'] = {name: metadata.get(name, 'MISSING') for name in names}
        except Exception as error:
            entry['metadata_error'] = str(error)
    report['models'][model_name] = entry
report['mail_post_access'] = env['approval.request']._mail_post_access if 'approval.request' in env else 'MISSING MODEL'
modules = env['ir.module.module'].search([
    ('name', 'in', ['approvals_purchase_vataga', 'approvals', 'approvals_purchase', 'purchase_stock',
                    'purchase', 'hr', 'analytic', 'account', 'account_vataga', 'purchase_vataga', 'product_vataga'])])
# Odoo17 latest_version is the stored INSTALLED version; installed_version
# is computed from the current manifest. Report both, especially after restore.
report['modules'] = modules.read(['name', 'state', 'latest_version', 'installed_version'])
report['module_version_labels'] = env['ir.module.module'].fields_get(
    ['latest_version', 'installed_version'], attributes=['string', 'store'])
report['request_form'] = env['ir.ui.view'].search([
    ('model', '=', 'approval.request'), ('type', '=', 'form'), ('active', '=', True)
]).read(['name', 'inherit_id', 'priority', 'arch_db'])
report['purchase_status_views'] = env['ir.ui.view'].search([
    ('model', '=', 'purchase.order'), ('active', '=', True), '|', '|',
    ('arch_db', 'ilike', 'payment_status'), ('arch_db', 'ilike', 'receipt_status'),
    ('arch_db', 'ilike', 'paid_status')
]).read(['name', 'inherit_id', 'priority', 'arch_db'])
raise UserError(str(report))
