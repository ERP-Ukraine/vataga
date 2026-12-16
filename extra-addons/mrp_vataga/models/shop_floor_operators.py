from odoo import _, api, models
from odoo.exceptions import AccessError, UserError


class MrpWorkcenter(models.Model):
    _inherit = 'mrp.workcenter'

    def _vataga_operator_candidates(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if self.company_id and self.company_id not in self.env.companies:
            raise AccessError(_('Робочий центр недоступний у вибраній компанії.'))
        # employee_ids is the native workcenter configuration underlying
        # WO.allowed_employees and WO.all_employees_allowed. Empty means
        # unrestricted in native Odoo, not an explicit enterprise-wide roster.
        return self.employee_ids.sudo().filtered(lambda employee:
            employee.active and employee.company_id in self.env.companies
            and (not self.company_id or employee.company_id == self.company_id))

    @api.model
    def get_shop_floor_operators(self, workcenter_id, query='', employee_id=False):
        center = self.browse(workcenter_id).exists()
        if not center:
            return {'employees': [], 'message': _('Спочатку виберіть конкретний робочий центр.')}
        candidates = center._vataga_operator_candidates()
        if not candidates:
            return {'employees': [], 'message': _(
                'Для цього центру не налаштовано доступних операторів. '
                'Майстер має заповнити «Дозволені співробітники» у робочому центрі.')}
        # Return only names and identifiers, never HR forms, PINs or contacts.
        terms = (query or '').casefold().split()
        candidates = candidates.filtered(lambda employee: all(term in employee.name.casefold() for term in terms))
        if employee_id:
            candidates = candidates.filtered(lambda employee: employee.id == employee_id)
        rows = candidates.sorted(lambda employee: employee.name.casefold())[:80]
        return {'employees': rows.read(['id', 'name']),
                'message': _('Операторів не знайдено.') if not rows else ''}


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def get_all_employees(self, *args, **kwargs):
        result = super().get_all_employees(*args, **kwargs)
        # Native initial login used to return the entire personnel directory.
        # Keep connected workers (including timers in other centers), and fetch
        # new choices only through the scoped workcenter endpoint above.
        if isinstance(result, dict) and 'all' in result:
            known = {row['id'] for row in result.get('connected', []) or []}
            if result.get('admin'):
                known.add(result['admin'])
            result['all'] = [row for row in result['all'] or [] if row['id'] in known]
        return result
