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

    def _vataga_check_operator_identity(self, workcenter_id, barcode):
        self.ensure_one()
        if (not isinstance(workcenter_id, int) or isinstance(workcenter_id, bool)
                or workcenter_id <= 0):
            raise UserError(_('Спочатку виберіть конкретний робочий центр.'))
        center = self.env['mrp.workcenter'].browse(workcenter_id).exists()
        if not center or self.id not in center._vataga_operator_candidates().ids:
            raise AccessError(_('Цей працівник не допущений до вибраного робочого центру.'))
        # Reuse native badge lookup. Never return/read a colleague's badge or PIN
        # to the browser. A caller cannot replace the selected employee with
        # whichever employee happened to be found by the scanned badge.
        if (not isinstance(barcode, str) or not barcode or len(barcode) > 128
                or self.env['mrp.workcenter'].get_employee_barcode(workcenter_id, barcode) != self.id):
            raise AccessError(_('Штрих-код не підтверджує обраного працівника. Спробуйте ще раз.'))

    def login(self, *args, vataga_workcenter_id=False, vataga_barcode=False, **kwargs):
        # This is the existing manufacturing login, not Attendance check-in.
        # Enforce proof at the public native entry point as well as in the UI.
        # No RPC context flag can skip this check; native PIN/rights remain next.
        self._vataga_check_operator_identity(vataga_workcenter_id, vataga_barcode)
        return bool(super().login(*args, **kwargs))

    def get_all_employees(self, *args, **kwargs):
        # Native first-load login=True can select a user-linked employee.
        # Read the session without that implicit identity change. Existing
        # connected employees, owner and time logs are left intact.
        if args:
            args = (False, *args[1:])
        elif 'login' not in kwargs:
            args = (False,)
        if 'login' in kwargs:
            kwargs['login'] = False
        result = super().get_all_employees(*args, **kwargs)
        # Native initial login used to return the entire personnel directory.
        # Keep connected workers (including timers in other centers), and fetch
        # new choices only through the scoped workcenter endpoint above.
        if isinstance(result, dict) and 'all' in result:
            known = {row['id'] for row in result.get('connected', []) or []}
            if result.get('admin'):
                known.add(result['admin'])
            result['all'] = [{'id': row['id'], 'name': row['name']}
                for row in result['all'] or [] if row['id'] in known]
            for row in result.get('connected', []) or []:
                row.pop('pin', None)
                row.pop('barcode', None)
        return result
