# Read-only Odoo17 safe_eval server action. No import/sudo/SQL/mutations/PII.
# UserError intentionally rolls the action back; do not add log()/writes.
report = ['Database: ' + env.cr.dbname, '17.0.1.0.10 project/lineage preflight']
try:
    modules = env['ir.module.module'].search([
        ('name', 'in', ['approvals_purchase_vataga', 'approvals', 'approvals_purchase',
                        'purchase', 'analytic', 'purchase_vataga', 'analytic_vataga'])])
    report.append('Modules: ' + str(modules.read(['name', 'state', 'installed_version'])))
except Exception:
    report.append('Modules: BLOCKED by current access')
try:
    model = env['purchase.order']
    if 'project_account_id' not in model._fields:
        report.append('BINDING BLOCKED: purchase.order.project_account_id is absent; no Studio alias is guessed')
    else:
        field = model._fields['project_account_id']
        report.append('Confirmed target metadata: ' + str({
            'type': field.type, 'comodel': field.comodel_name if field.type in ['many2one', 'many2many', 'one2many'] else False,
            'domain': str(field.domain), 'context': str(field.context),
            'store': field.store, 'compute': str(field.compute),
            'readonly': field.readonly, 'required': field.required,
            'copy': field.copy, 'check_company': field.check_company if field.type == 'many2one' else False, 'groups': field.groups}))
        compatible = (field.type == 'many2one' and field.comodel_name == 'account.analytic.account'
                      and field.store and not field.compute and not field.readonly)
        report.append('Basic target contract: ' + ('MATCH' if compatible else 'BLOCKED - incompatible source'))
    metadata = env['ir.model.fields'].search([
        ('model', '=', 'purchase.order'), '|', ('name', 'ilike', 'project'), ('field_description', 'ilike', 'Проект')])
    report.append('Project candidates (metadata only, NOT automatic aliases): ' + str(
        metadata.read(['name', 'field_description', 'ttype', 'relation', 'state', 'modules', 'domain', 'groups'])))
except Exception:
    report.append('Project target metadata: BLOCKED by current access')
try:
    accounts = env['account.analytic.account']
    report.append('Analytic fields: ' + str(accounts.fields_get(['company_id', 'plan_id', 'is_plan_project'])))
    report.append('Current analytic ACL (no grants): ' + str([
        (mode, accounts.check_access_rights(mode, raise_exception=False)) for mode in ['read', 'create', 'write']]))
    report.append('Current analytic group: ' + str(env.user.has_group('analytic.group_analytic_accounting')))
    if 'is_plan_project' not in accounts._fields:
        report.append('BINDING BLOCKED: required ERP-UA is_plan_project field absent')
    rules = env['ir.rule'].search([('model_id.model', '=', 'account.analytic.account')])
    report.append('Analytic rules metadata: ' + str(rules.read(['name', 'domain_force', 'groups', 'perm_read'])))
except Exception:
    report.append('Analytic metadata/ACL/rules: BLOCKED by current access')
try:
    views = env['ir.ui.view'].search([('model', '=', 'purchase.order'), ('arch_db', 'ilike', 'project_account_id')], limit=20)
    report.append('Project view metadata: ' + str(views.read(['name', 'key', 'inherit_id', 'priority', 'arch_db'])))
except Exception:
    report.append('Project views: BLOCKED by current access')
try:
    fields = env['ir.model.fields'].search([
        ('model', 'in', ['approval.request', 'approval.product.line', 'purchase.order', 'purchase.order.line']),
        ('name', 'in', ['vataga_project_account_id', 'vataga_project_supported', 'vataga_lineage_tracked',
                        'vataga_origin_approval_line_ids', 'vataga_purchase_documents', 'vataga_purchase_order_numbers'])])
    report.append('New namespace collisions/already-installed fields: ' + str(
        fields.read(['model', 'name', 'ttype', 'relation', 'state', 'modules', 'store', 'groups'])))
    relations = env['ir.model.relation'].search([('name', '=', 'vataga_pol_approval_line_rel')])
    report.append('Lineage relation metadata: ' + str(relations.read(['name', 'module', 'model'])))
except Exception:
    report.append('Namespace/relation metadata: BLOCKED by current access')
try:
    filters = env['ir.filters']
    report.append('Readable legacy registry favorites requiring review (no automatic rewrite): ' + str(
        filters.search_count([('model_id', '=', 'approval.product.line'), '|',
                              ('domain', 'ilike', 'vataga_purchase_order_id'),
                              ('context', 'ilike', 'vataga_purchase_order_id')])))
except Exception:
    report.append('Legacy favorites metadata: BLOCKED by current access')
report.append('SHELL STILL REQUIRED: native preparation MRO/signatures/source hashes; physical schema/foreign keys/indexes/collisions; full view inheritance application; first Install/rollback; real ACL users/companies; complete Enterprise ORM tests. Metadata MATCH is not production runtime acceptance.')
raise UserError('\n\n'.join(report))
