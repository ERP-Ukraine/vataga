# READ ONLY. Paste into an Odoo 17 server action, model: stock.warehouse,
# action type: Execute Python Code. Run as a technical warehouse administrator.
# No imports, writes, creates, SQL, or external requests. UserError displays the
# report and rolls back the action. Copy its text and return it to the developer.

field_records = env['ir.model.fields'].sudo().search(
    [('model', '=', 'stock.warehouse')], order='name')
lines = ['STOCK.WAREHOUSE: technical field | type | related model | label | origin']
candidates = []
for item in field_records:
    lines.append('%s | %s | %s | %s | %s' % (
        item.name, item.ttype, item.relation or '-', item.field_description, item.state))
    descriptor = (item.name + ' ' + (item.field_description or '')).lower()
    is_relation = item.ttype in ('many2one', 'one2many', 'many2many')
    if is_relation and (item.relation in ('res.users', 'hr.employee', 'hr.employee.public', 'res.partner')
                        or any(word in descriptor for word in (
                            'manager', 'responsib', 'відповід', 'ответствен', 'керівник', 'менеджер'))):
        candidates.append(item.name)

access_field = env['ir.model.fields'].sudo().search([
    ('model', '=', 'res.users'), ('name', '=', 'x_allowed_warehouse_ids')], limit=1)
lines.append('\nUSER WAREHOUSE ACCESS FIELD (separate from warehouse managers):')
if access_field:
    lines.append('%s | %s | %s | %s' % (
        access_field.name, access_field.ttype, access_field.relation, access_field.field_description))
else:
    lines.append('res.users.x_allowed_warehouse_ids: NOT FOUND')

lines.append('\nCURRENT ASSIGNMENTS (includes archived warehouses; respects record rules):')
for warehouse in env['stock.warehouse'].with_context(active_test=False).search([], order='company_id, name'):
    lines.append('\nWarehouse #%s: %s | company: %s | active: %s' % (
        warehouse.id, warehouse.display_name, warehouse.company_id.display_name, warehouse.active))
    if not candidates:
        lines.append('No candidate relation fields found.')
    for field_name in candidates:
        # A restricted field is reported without escalating warehouse data access.
        try:
            related = warehouse[field_name].with_context(active_test=False)
            descriptions = []
            for entry in related:
                description = '#%s %s' % (entry.id, entry.display_name)
                if entry._name == 'res.users':
                    description += ' (login=%s; active=%s)' % (entry.login, entry.active)
                if entry._name in ('hr.employee', 'hr.employee.public') and entry.user_id:
                    description += ' (user=#%s %s)' % (entry.user_id.id, entry.user_id.display_name)
                descriptions.append(description)
            lines.append('%s: %s' % (field_name, '; '.join(descriptions) or '(empty)'))
        except Exception as error:
            lines.append('%s: READ BLOCKED: %s' % (field_name, str(error)))

lines.append('\nWAREHOUSE ADMINISTRATOR GROUP:')
group = env.ref('stock.group_stock_manager', raise_if_not_found=False)
lines.append('%s | %s' % ('stock.group_stock_manager', group.display_name if group else 'NOT FOUND'))
raise UserError('\n'.join(lines))
