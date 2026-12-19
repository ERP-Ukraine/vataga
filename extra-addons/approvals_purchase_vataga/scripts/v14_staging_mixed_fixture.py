# Manual TEST fixture, NOT read-only. Creates only own TEST records on staging.
# No settings/permissions changes. Existing source/product/project are read only.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only, normal current user.')
source = env['approval.request'].browse(2258).exists()
product = env['product.product'].browse(13226).exists()
if (not source or source.create_uid.id != env.uid or source.name != 'TESTV1400002'
        or source.request_status != 'new' or not product
        or product.create_uid.id != env.uid or product.name != 'TEST V14 20261218 fixture product A'):
    raise UserError('Own TEST fixture guard failed.')
employees = []
for suffix in ['initiator', 'recipient']:
    name = 'TEST V14 20261218 fixture employee ' + suffix
    employee = env['hr.employee'].with_context(active_test=False).search([
        ('name', '=', name), ('company_id', '=', env.company.id)])
    if len(employee) > 1 or (employee and employee.create_uid.id != env.uid):
        raise UserError('TEST employee name collision.')
    if not employee:
        employee = env['hr.employee'].create({'name': name, 'company_id': env.company.id})
    if not employee.active:
        raise UserError('TEST employee already archived; do not change existing fixture.')
    employees.append(employee)
project = env['account.analytic.account'].search([
    ('is_plan_project', '=', True), ('company_id', 'in', [False, env.company.id])], limit=1)
request = source.copy()
request.write({
    'vataga_purchase_subject': 'TEST V14 mixed vendors and employees',
    'x_studio_iniciation': employees[0].id, 'x_studio_who_recived': employees[1].id,
    'vataga_project_account_id': project.id,
    'product_line_ids': [(0, 0, {
        'product_id': product.id, 'product_uom_id': product.uom_po_id.id,
        'description': 'TEST V14 existing second line', 'quantity': 2,
        'vataga_product_url': 'https://example.com/test-v14-existing',
        'vataga_comment': 'TEST second-line comment',
    })],
})
action = {'type': 'ir.actions.act_window', 'res_model': 'approval.request',
          'res_id': request.id, 'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current'}
