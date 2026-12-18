"""Purchase-only archive, fresh-copy and narrowly scoped line metadata writes."""
from lxml import etree

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

from ..studio_fields import EMPLOYEE_FIELDS


class ApprovalRequest(models.Model):
    _inherit = 'approval.request'

    active = fields.Boolean(default=True)
    vataga_can_archive = fields.Boolean(compute='_compute_vataga_request_operations', compute_sudo=False)
    vataga_can_duplicate = fields.Boolean(compute='_compute_vataga_request_operations', compute_sudo=False)

    @api.depends('approval_type', 'company_id')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_vataga_request_operations(self):
        admin = self.env.user.has_group('approvals.group_approval_manager')
        create_acl = self.check_access_rights('create', raise_exception=False)
        for request in self:
            purchase = request.approval_type == 'purchase'
            allowed_company = not request.company_id or request.company_id in self.env.companies
            request.vataga_can_archive = purchase and admin and allowed_company
            request.vataga_can_duplicate = purchase and create_acl and allowed_company

    def write(self, vals):
        purchases = self.filtered(lambda r: r._vataga_is_purchase())
        if 'active' in vals and purchases != self:
            raise AccessError(_('Архівування доступне лише для закупочних заявок.'))
        if purchases and 'active' in vals and set(vals) != {'active'}:
            if not self.env.user.has_group('approvals.group_approval_manager'):
                raise AccessError(_('Архівувати закупочні заявки може лише адміністратор затверджень.'))
            # Import/RPC may combine archive with legitimate draft edits. Both
            # operations stay atomic; the original terms guard is still used.
            with self.env.cr.savepoint():
                self.write({name: value for name, value in vals.items() if name != 'active'})
                return self.write({'active': vals['active']})
        if purchases and set(vals) == {'active'}:
            purchases._vataga_check_access('write')
            if not self.env.user.has_group('approvals.group_approval_manager'):
                raise AccessError(_('Архівувати закупочні заявки може лише адміністратор затверджень.'))
            purchases._vataga_lock()
            # Skip our terms guard, retain all native write overrides/rules.
            return purchases._vataga_native_archive(vals)
        if purchases == self and vals and set(vals) == {'product_line_ids'}:
            commands = vals['product_line_ids']
            if commands and all(isinstance(c, (tuple, list)) and len(c) == 3
                                and c[0] == 1 and isinstance(c[2], dict) and c[2]
                                and set(c[2]) <= {'vataga_comment', 'vataga_supplier_id'} for c in commands):
                self._vataga_check_access()
                self._vataga_lock()
                for _op, line_id, changes in commands:
                    line = self.env['approval.product.line'].browse(line_id)
                    line.check_access_rights('read')
                    line.check_access_rule('read')
                    if line.approval_request_id not in self:
                        raise AccessError(_('Позиція не належить цій заявці.'))
                    line.write(changes)
                return True
        return super().write(vals)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        result = super().fields_get(allfields, attributes)
        if ('active' in result and (not attributes or 'readonly' in attributes)
                and not self.env.user.has_group('approvals.group_approval_manager')):
            result['active']['readonly'] = True
        return result

    def copy(self, default=None):
        self.ensure_one()
        if self.approval_type != 'purchase':
            return super().copy(default)
        self._vataga_check_access()
        self.check_access_rights('create')
        self.category_id.check_access_rule('read')
        # Explicit allowlist: no source approval actors, chatter, workflow
        # state, technical flags, procurement links or supplier choice.
        header_names = ['category_id', 'reference', 'partner_id', 'date_start', 'date_end',
                        'date', 'location', 'amount', 'quantity', 'reason',
                        'vataga_purchase_subject', 'vataga_project_account_id', *EMPLOYEE_FIELDS]
        values = {}
        for name in header_names:
            if name not in self._fields:
                continue
            if self._fields[name].readonly and (self._fields[name].compute or self._fields[name].related):
                continue
            if name == 'vataga_project_account_id':
                project_id = self._vataga_project_for_purchase()
                try:
                    self.check_field_access_rights('read', [name])
                except AccessError:
                    # A normal employee can copy a request without a project;
                    # do not submit even False for a group-restricted field.
                    if project_id:
                        raise
                    continue
                values[name] = project_id
                continue
            self.check_field_access_rights('read', [name])
            field = self._fields[name]
            values[name] = self[name].id if field.type == 'many2one' else self[name]
        if not self.automated_sequence:
            values['name'] = self.name
        values['product_line_ids'] = [fields.Command.create({
            'product_id': line.product_id.id, 'description': line.description,
            'vataga_product_url': line.vataga_product_url, 'quantity': line.quantity,
            'product_uom_id': line.product_uom_id.id, 'vataga_comment': line.vataga_comment,
            **({'warehouse_id': line.warehouse_id.id} if 'warehouse_id' in line._fields else {}),
        }) for line in self.product_line_ids]
        defaults = dict(default or {})
        if set(defaults) - set(header_names + ['name']):
            raise UserError(_('Копія закупочної заявки створюється з новим погодженням і без закупочних зв’язків.'))
        values.update(defaults)
        category = self.env['approval.category'].browse(values['category_id'])
        values.update(self._vataga_copy_compatible_employees(values, category.company_id))
        context = {name: self.env.context[name] for name in ('lang', 'tz', 'allowed_company_ids')
                   if name in self.env.context}
        return self.with_context(context).create(values)

    @api.model
    def _vataga_copy_compatible_employees(self, values, company):
        employee_values = {name: values[name] for name in EMPLOYEE_FIELDS if name in values}
        ids = [pk for pk in employee_values.values() if pk]
        allowed = set()
        if ids:
            # hr.employee.public is a SQL view over hr.employee. Searching
            # the view does not flush pending writes on its source model.
            # A server action may archive an employee and copy immediately.
            # Flush only these compatibility columns; keep the actual
            # visibility check on the public model under the current user.
            self.env['hr.employee'].browse(ids).flush_recordset(['active', 'company_id'])
            domain = [('id', 'in', ids), ('active', '=', True)]
            if company:
                domain.append(('company_id', 'in', [False, company.id]))
            try:
                allowed = set(self.env['hr.employee.public'].with_context(active_test=False).search(domain).ids)
            except AccessError:
                pass
        # User decision: only incompatible employee values are cleared in
        # the fresh copy. Never reactivate, reassign or edit source employees.
        return {name: pk if pk in allowed else False for name, pk in employee_values.items()}

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == 'form':
            for name in ('active', 'vataga_can_archive', 'vataga_can_duplicate'):
                if not arch.xpath(".//field[@name='%s'][not(ancestor::field)]" % name):
                    arch.append(etree.Element('field', name=name, invisible='1'))
        elif view_type == 'tree':
            for name in ('active', 'approval_type', 'vataga_can_archive'):
                if not arch.xpath(".//field[@name='%s']" % name):
                    arch.append(etree.Element('field', name=name, column_invisible='True'))
            if not arch.get('js_class'):
                arch.set('js_class', 'vataga_purchase_request_list_access')
        elif view_type == 'search' and not arch.xpath(".//filter[@name='vataga_archived']"):
            arch.append(etree.Element('separator'))
            arch.append(etree.Element('filter', name='vataga_archived', string='Архівні',
                                      domain="[('active', '=', False)]", context="{'active_test': False}"))
        return arch, view
