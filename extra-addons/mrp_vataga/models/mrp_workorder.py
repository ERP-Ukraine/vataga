from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .employee_output import replace_employee_output
from .component_availability_guard import _STAGE_TOKEN


_OUTPUT_TOKEN = object()


class MrpWorkorder(models.Model):
    _inherit = 'mrp.workorder'

    vataga_employee_quantities = fields.Json(
        string='Особиста виробітка за операцією', default=dict, copy=False, readonly=True)
    vataga_employee_progress = fields.Json(
        string='Лічильники працівників', compute='_compute_vataga_employee_progress')

    vataga_employee_summary = fields.Html(
        string='Виробітка та час працівників', compute='_compute_vataga_employee_summary')

    @api.depends('vataga_employee_progress')
    def _compute_vataga_employee_summary(self):
        for workorder in self:
            rows = []
            for row in (workorder.vataga_employee_progress or {}).get('rows', []):
                seconds = max(0, round(row['minutes'] * 60))
                duration = '%02d:%02d' % divmod(seconds, 60)
                quantity = ('%.4f' % row['quantity']).rstrip('0').rstrip('.').replace('.', ',')
                rows.append(Markup('<tr><td>%s</td><td>%s</td><td>%s</td></tr>') % (
                    row['name'], quantity, duration))
            workorder.vataga_employee_summary = (
                Markup('<table class="table table-sm"><thead><tr><th>Працівник</th>'
                       '<th>Виготовлена кількість</th><th>Робочий час (хв:с)</th></tr></thead><tbody>')
                + Markup('').join(rows) + Markup('</tbody></table>')) if rows else False

    @api.model_create_multi
    def create(self, vals_list):
        if any('vataga_employee_quantities' in vals for vals in vals_list):
            if self.env.context.get('_vataga_output_token') is not _OUTPUT_TOKEN:
                raise AccessError(_('Виробітку змінюйте через реєстрацію виробництва вибраного працівника у виробничому цеху.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'vataga_employee_quantities' in vals:
            if self.env.context.get('_vataga_output_token') is not _OUTPUT_TOKEN:
                raise AccessError(_('Виробітку змінюйте через реєстрацію виробництва вибраного працівника у виробничому цеху.'))
        return super().write(vals)

    @api.depends('vataga_employee_quantities', 'time_ids.employee_id', 'time_ids.date_start',
                 'time_ids.date_end', 'time_ids.duration', 'time_ids.loss_type')
    def _compute_vataga_employee_progress(self):
        now = fields.Datetime.now()
        for workorder in self:
            quantities = workorder.vataga_employee_quantities or {}
            rows = {}
            # Native employee time logs remain the only source of working time.
            for timeline in workorder.time_ids:
                employee = timeline.employee_id
                if not employee or timeline.loss_type not in ('productive', 'performance'):
                    continue
                row = rows.setdefault(employee.id, {
                    'id': employee.id, 'name': employee.name, 'minutes': 0.0, 'running': False,
                })
                row['running'] |= not bool(timeline.date_end)
            for employee_id, row in rows.items():
                logs = workorder.time_ids.filtered(lambda line:
                    line.employee_id.id == employee_id and line.loss_type in ('productive', 'performance'))
                # Apply the native interval union separately to each employee.
                # Concurrent workers must not share a clock; overlapping entries
                # for the same worker must not count the same interval twice.
                for lines in logs.grouped(lambda line: line.loss_type).values():
                    row['minutes'] += workorder._intervals_duration([
                        (line.date_start or now, line.date_end or now, line) for line in lines])
            for employee in self.env['hr.employee'].browse([int(key) for key in quantities]).exists():
                rows.setdefault(employee.id, {
                    'id': employee.id, 'name': employee.name, 'minutes': 0.0, 'running': False,
                })
            for row in rows.values():
                row['quantity'] = quantities.get(str(row['id']), 0.0)
            workorder.vataga_employee_progress = {
                'rows': sorted(rows.values(), key=lambda row: row['id']),
                'total': sum(quantities.values()),
                'sampled_at': now.isoformat(),
            }

    def register_employee_production(self, employee_id, quantity, previous_quantity, lot_id=False):
        """Attribute the native registered quantity, without finishing the WO/MO."""
        self.ensure_one()
        if self.production_id.product_id.tracking == 'serial':
            raise UserError(_('Для серійних виробів використовуйте штатну поштучну реєстрацію Odoo.'))
        self.check_access_rights('write')
        self.check_access_rule('write')
        owner_ids = self.env['hr.employee'].get_session_owner()
        if hasattr(owner_ids, 'ids'):
            owner_ids = owner_ids.ids
        if isinstance(owner_ids, int):
            owner_ids = [owner_ids]
        if not owner_ids or employee_id != owner_ids[0]:
            raise AccessError(_('Спочатку виберіть свого працівника у виробничому цеху.'))
        employee = self.env['hr.employee'].browse(employee_id).exists()
        if not employee or employee.company_id != self.company_id:
            raise AccessError(_('Працівник має належати компанії виробничого замовлення.'))
        if not self.all_employees_allowed and employee not in self.allowed_employees:
            raise AccessError(_('Цьому працівнику не дозволено працювати у вибраному робочому центрі.'))
        production = self.production_id
        production.check_access_rights('write')
        production.check_access_rule('write')
        # All employees and operations serialize on the shared native MO quantity.
        production.flush_recordset()
        self.env.cr.execute('SELECT id FROM mrp_production WHERE id = %s FOR UPDATE', [production.id])
        production.invalidate_recordset()
        self.flush_recordset(['vataga_employee_quantities', 'state'])
        self.env.cr.execute('SELECT id FROM mrp_workorder WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset(['vataga_employee_quantities', 'state'])
        if self.state not in ('waiting', 'ready', 'progress') or any(wo.state not in ('done', 'cancel') for wo in self.blocked_by_workorder_ids) or self.production_id.state not in ('confirmed', 'progress', 'to_close'):
            raise UserError(_('Виробітку можна змінювати лише для доступної незавершеної операції.'))
        try:
            values = replace_employee_output(
                self.vataga_employee_quantities, employee_id, quantity, previous_quantity,
                self.env['decimal.precision'].precision_get('Product Unit of Measure'))
        except ValueError as error:
            messages = {
                'quantity': _('Вкажіть невід’ємну скінченну кількість виготовлених одиниць.'),
                'previous': _('Оновіть картку та повторіть введення виробітки.'),
                'stale': _('Вашу виробітку вже змінено в іншому вікні. Оновіть картку перед виправленням.'),
            }
            raise UserError(messages[str(error)]) from error
        total = sum(values.values())
        if total and self._vataga_requires_finished_lot() and production.product_id.tracking != 'none' and not (lot_id or production.lot_producing_id):
            raise UserError(_('Вкажіть партію або серійний номер готового виробу.'))
        if lot_id:
            lot = self.env['stock.lot'].browse(lot_id).exists()
            lot.check_access_rights('read')
            lot.check_access_rule('read')
            if not lot or lot.product_id != production.product_id or lot.company_id not in (self.env['res.company'], production.company_id):
                raise UserError(_('Партія має належати товару та компанії виробничого замовлення.'))
        # Use the native manufacturing registration for consumption/reservation
        # and all installed quality hooks. No stock move is posted here.
        production._vataga_check_component_availability(total, workorder=self)
        production = production.with_context(_vataga_stage_token=_STAGE_TOKEN, _vataga_stage_wo=self.id)
        vals = {'qty_producing': total}
        if lot_id:
            vals['lot_producing_id'] = lot_id
        production.write(vals)
        if self._vataga_requires_finished_lot():
            production.set_qty_producing()
        else:
            production._set_qty_producing()
        production._vataga_check_component_availability(total, workorder=self, prepared=True)
        self.with_context(_vataga_output_token=_OUTPUT_TOKEN).write({'vataga_employee_quantities': values})
        return True

    def set_employee_output(self, employee_id, quantity, previous_quantity):
        # Existing open 1.4.4 tabs delegate to the same native registration;
        # there is no second output ledger or independent quantity update.
        self.ensure_one()
        return self.register_employee_production(
            employee_id, quantity, previous_quantity, self.production_id.lot_producing_id.id)
