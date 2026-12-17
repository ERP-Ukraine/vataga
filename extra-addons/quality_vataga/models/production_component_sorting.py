"""Sort recovered stock with native transfers/scraps; uncertain stock stays held."""
from math import isclose, isfinite

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_disassembly_stock import disassembly_context, disassembly_internal, _stock_quantity
from .production_release_plan import plan_production_release


class RecoveredComponentLine(models.Model):
    _inherit = 'stock.move.line'

    quality_sort_good_qty = fields.Float(string='Придатні', digits='Product Unit of Measure', copy=False)
    quality_sort_bad_qty = fields.Float(string='Непридатні', digits='Product Unit of Measure', copy=False)
    quality_sorted_good_qty = fields.Float(string='Повернуто на склад', compute='_compute_simple_sort')
    quality_sorted_bad_qty = fields.Float(string='Списано', compute='_compute_simple_sort')
    quality_sort_remaining_qty = fields.Float(string='У карантині', compute='_compute_simple_sort')
    quality_sort_requires_check = fields.Boolean(string='Обов’язковий контроль', compute='_compute_simple_sort')

    def _quality_sort_order(self):
        return self.move_id.unbuild_id.filtered('quality_actual_return')

    def _quality_sorted_quantity(self):
        self.ensure_one()
        return sum(self.env['stock.move'].sudo().search([
            ('quality_actual_sort_source_id', '=', self.id), ('state', '=', 'done')]).move_line_ids.mapped('quantity_product_uom'))

    def _compute_simple_sort(self):
        for line in self:
            order = line._quality_sort_order()
            line.quality_sort_remaining_qty = (max(0, line.quantity - line.product_id.uom_id._compute_quantity(
                line._quality_sorted_quantity(), line.product_uom_id, round=False)) if order else 0)
            posted = self.env['stock.move'].sudo().search([
                ('quality_actual_sort_source_id', '=', line.id), ('state', '=', 'done')]) if order else self.env['stock.move']
            warehouse = order.mo_id.picking_type_id.warehouse_id
            for field, destination in [('quality_sorted_good_qty', warehouse.lot_stock_id),
                                       ('quality_sorted_bad_qty', warehouse.quality_disassembly_defect_location_id)]:
                amount = sum(posted.filtered(lambda move: move.location_dest_id == destination).move_line_ids.mapped('quantity_product_uom'))
                line[field] = line.product_id.uom_id._compute_quantity(amount, line.product_uom_id, round=False)
            line.quality_sort_requires_check = bool(order and order.quality_alert_id._component_points(
                line.product_id, order.mo_id.picking_type_id.warehouse_id, required=False))

    def write(self, vals):
        if {'quality_sort_good_qty', 'quality_sort_bad_qty'} & vals.keys() and not disassembly_internal(self.env):
            if vals.keys() - {'quality_sort_good_qty', 'quality_sort_bad_qty'}:
                raise AccessError(_('Результати сортування зберігаються окремо від складських реквізитів.'))
            for line in self:
                order = line._quality_sort_order()
                if not order or order.state != 'done':
                    raise AccessError(_('Сортування доступне лише для фактично відновленого компонента.'))
                order.quality_alert_id._quality_disassembly_authority()
                if line.quality_sort_requires_check:
                    raise UserError(_('Для цього компонента потрібен налаштований контроль якості.'))
                good, bad = vals.get('quality_sort_good_qty', line.quality_sort_good_qty), vals.get('quality_sort_bad_qty', line.quality_sort_bad_qty)
                if (any(not isfinite(qty) or qty < 0 for qty in (good, bad))
                        or good + bad > line.quality_sort_remaining_qty + 1e-9
                        or line.quality_unit_ids and any(qty not in (0, line.quantity) for qty in (good, bad))):
                    raise UserError(_('Розподіл не може перевищувати залишок; індивідуальний компонент не ділиться.'))
            # The quarantine guard also protects writes of non-stock metadata.
            # Grant its private capability only after checking the actor and
            # restricting this write to the two sorting quantities above.
            return super(RecoveredComponentLine, self.with_context(disassembly_context(self.env))).write(vals)
        return super().write(vals)


class ActualComponentSortMove(models.Model):
    _inherit = 'stock.move'

    quality_actual_sort_source_id = fields.Many2one('stock.move.line', readonly=True, copy=False,
                                                   ondelete='restrict', index=True)

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['quality_actual_sort_source_id']).get('quality_actual_sort_source_id')
        if not disassembly_internal(self.env) and any(vals.get('quality_actual_sort_source_id', default) for vals in vals_list):
            raise AccessError(_('Джерело сортування визначається сервером.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_actual_sort_source_id' in vals and not disassembly_internal(self.env):
            raise AccessError(_('Джерело сортування незмінне.'))
        return super().write(vals)


class SimpleComponentSorting(models.Model):
    _inherit = 'mrp.unbuild'

    quality_actual_sort_line_ids = fields.Many2many('stock.move.line', compute='_compute_actual_sort_lines',
                                                    string='Сортування відновлених компонентів')
    quality_actual_sort_picking_ids = fields.Many2many('stock.picking', compute='_compute_actual_sort_lines',
                                                       string='Переміщення компонентів')
    quality_actual_sort_requires_check = fields.Boolean(compute='_compute_actual_sort_lines')
    quality_actual_sort_has_ids = fields.Boolean(compute='_compute_actual_sort_lines')
    quality_actual_sort_has_lots = fields.Boolean(compute='_compute_actual_sort_lines')
    quality_actual_sort_pending = fields.Boolean(compute='_compute_actual_sort_lines')

    def write(self, vals):
        if 'quality_actual_sort_line_ids' in vals:
            for order in self:
                order.check_access_rights('write')
                order.check_access_rule('write')
                order.quality_alert_id._quality_disassembly_authority()
                allowed = order.quality_actual_sort_line_ids
                for command in vals['quality_actual_sort_line_ids']:
                    if (command[0] != Command.UPDATE or command[1] not in allowed.ids
                            or command[2].keys() - {'quality_sort_good_qty', 'quality_sort_bad_qty'}):
                        raise AccessError(_('Сортування змінює лише кількість придатних і непридатних наявного компонента.'))
                    allowed.browse(command[1]).write(command[2])
            vals = {key: value for key, value in vals.items() if key != 'quality_actual_sort_line_ids'}
            return super().write(vals) if vals else True
        return super().write(vals)

    @api.depends('state', 'produce_line_ids.move_line_ids', 'quality_sort_picking_id')
    def _compute_actual_sort_lines(self):
        for order in self:
            order.quality_actual_sort_line_ids = (order.produce_line_ids.move_line_ids.filtered(
                lambda line: line.quantity > 0 and line.product_id != order.product_id)
                if order.quality_actual_return and order.state == 'done' else False)
            order.quality_actual_sort_picking_ids = self.env['stock.move'].search([
                ('quality_disassembly_sort_id', '=', order.id)]).picking_id if order.id else False
            order.quality_actual_sort_requires_check = any(line.quality_sort_requires_check for line in order.quality_actual_sort_line_ids)
            order.quality_actual_sort_has_ids = bool(order.quality_actual_sort_line_ids.quality_unit_ids)
            order.quality_actual_sort_has_lots = bool(order.quality_actual_sort_line_ids.lot_id)
            order.quality_actual_sort_pending = any(line.quality_sort_remaining_qty > 1e-9 for line in order.quality_actual_sort_line_ids)

    def _compute_quality_d_actions(self):
        super()._compute_quality_d_actions()
        for order in self.filtered('quality_actual_return'):
            lines = order.quality_actual_sort_line_ids
            order.quality_sort_can_execute = bool(order.state == 'done'
                and order.quality_alert_id._quality_disassembly_actor_available()
                and any(line.quality_sort_remaining_qty > 0 for line in lines))
            order.quality_sort_can_prepare = bool(order.state == 'done' and not order.quality_sort_scope
                and any(line.quality_sort_requires_check for line in lines)
                and self.env.user.has_group('quality.group_quality_manager'))
            order.quality_component_can_scrap = False  # bad portions are scrapped by the same explicit sort action

    def _quality_actual_qc_portions(self, line, points):
        """Reuse the existing QC evidence and release planner, never infer failed IDs."""
        scope = self.quality_sort_scope or {}
        group = next((group for group in scope.get('groups', [])
            if line.id in group.get('source_line_ids', [])
            or line.quality_unit_ids and line.quality_unit_ids.id in group['unit_ids']), None)
        checks = self.quality_sort_check_ids.filtered(lambda check: group and check.id in group['check_ids'])
        if (not group or set(checks.point_id.ids) != set(points.ids) or len(checks) != len(points)
                or any(check.quality_state not in ('pass', 'fail') or check.user_id.id != scope.get('inspector_id')
                    or not check.measurement_matrix_complete or not check.equipment_selection_complete
                    for check in checks)):
            raise UserError(_('Завершіть усі налаштовані обов’язкові перевірки компонента.'))
        checks._validate_measurement_sample_structure()
        checks.filtered(lambda check: check.quality_state == 'pass')._validate_measurement_can_pass()
        if line.quality_unit_ids:
            samples = [check.sample_ids.filtered(lambda sample: sample.unit_id == line.quality_unit_ids) for check in checks]
            if any(len(rows) != 1 or not rows.is_complete or rows.sample_result not in ('pass', 'fail') for rows in samples):
                raise UserError(_('Контроль має однозначно визначати результат цього фізичного компонента.'))
            return {('fail' if any(rows.sample_result == 'fail' for rows in samples) else 'pass'): line.quantity}
        count = checks[0].automatic_sample_count
        facts = [dict(id=check.id, point_id=check.point_id.id, lot_id=check.lot_id.id,
            state=check.quality_state, automatic_count=check.automatic_sample_count,
            structure_valid=True, equipment_complete=check.equipment_selection_complete,
            samples=[dict(id=row.id, result=row.sample_result, complete=row.is_complete) for row in check.sample_ids])
            for check in checks]
        plan = plan_production_release([dict(id=line.id, lot_id=line.lot_id.id, quantity=count,
            exclusive=True, partial_representable=True)], facts, points.ids, line.product_id.tracking)
        if not count or not plan['ready'] or plan['unidentified'] or plan['reasons']:
            raise UserError(_('QC не доводить однозначний розподіл. Сумнівні компоненти залишаються у карантині.'))
        return {result: line.quantity * plan[key] / count for result, key in [('pass', 'good'), ('fail', 'bad')] if plan[key]}

    def action_sort_disassembly_components(self):
        if not self.quality_actual_return:
            return super().action_sort_disassembly_components()
        with self.env.cr.savepoint():
            self.ensure_one()
            self.check_access_rights('write')
            self.check_access_rule('write')
            self.quality_alert_id._quality_disassembly_authority()  # shared case/production lock, including retries
            if self.state != 'done':
                raise UserError(_('Спочатку проведіть розбирання.'))
            self.invalidate_recordset()
            lines = self._quality_sort_sources(held=False)
            warehouse = self.mo_id.picking_type_id.warehouse_id
            context = disassembly_context(self.with_company(self.company_id).env)
            target = self.with_context(context)
            picking = self.env['stock.picking']
            for line in lines.sorted('id'):
                remaining = line.quantity - line.product_id.uom_id._compute_quantity(
                    line._quality_sorted_quantity(), line.product_uom_id, round=False)
                if remaining <= 1e-9:
                    continue
                points = self.quality_alert_id._component_points(line.product_id, warehouse, required=False)
                if points:
                    if not isclose(remaining, line.quantity, abs_tol=1e-9):
                        raise UserError(_('Контрольований компонент уже частково оброблено; перевірте складські документи.'))
                    portions = target._quality_actual_qc_portions(line, points)
                else:
                    portions = {'pass': line.quality_sort_good_qty, 'fail': line.quality_sort_bad_qty}
                if (sum(portions.values()) > remaining + 1e-9
                        or any(not isfinite(qty) or qty < 0 or not isclose(qty / line.product_uom_id.rounding,
                            round(qty / line.product_uom_id.rounding), abs_tol=1e-9) for qty in portions.values())):
                    raise UserError(_('Кількість сортування не відповідає залишку та одиниці вимірювання.'))
                if line.quality_unit_ids and (line.quality_unit_ids.state != 'active'
                        or line.quality_unit_ids._current_stock_line() != line
                        or any(qty not in (0, line.quantity) for qty in portions.values())):
                    raise UserError(_('Фізичний компонент уже переміщено або його намагаються поділити.'))
                requested = sum(portions.values())
                available = _stock_quantity(target.env, line.product_id, line.lot_id, self.location_dest_id)
                if available + 1e-9 < line.product_uom_id._compute_quantity(requested, line.product_id.uom_id, round=False):
                    raise UserError(_('Недостатньо фактичного залишку для сортування.'))
                for result, amount in portions.items():
                    if not amount:
                        continue
                    if not picking:
                        picking = target.env['stock.picking'].create({'picking_type_id': warehouse.int_type_id.id,
                            'company_id': self.company_id.id, 'location_id': self.location_dest_id.id,
                            'location_dest_id': warehouse.lot_stock_id.id, 'origin': self.name})
                    destination = warehouse.lot_stock_id if result == 'pass' else warehouse.quality_disassembly_defect_location_id
                    move = target.env['stock.move'].create({'name': self.name, 'company_id': self.company_id.id,
                        'product_id': line.product_id.id, 'product_uom': line.product_uom_id.id, 'product_uom_qty': amount,
                        'location_id': self.location_dest_id.id, 'location_dest_id': destination.id,
                        'picking_id': picking.id, 'move_orig_ids': [Command.set(line.move_id.ids)],
                        'quality_disassembly_sort_id': self.id, 'quality_actual_sort_source_id': line.id})
                    move._action_confirm(merge=False)
                    move.move_line_ids.unlink()
                    move.write({'move_line_ids': [Command.create({'product_id': line.product_id.id,
                        'picking_id': picking.id,
                        'product_uom_id': line.product_uom_id.id, 'quantity': amount, 'lot_id': line.lot_id.id,
                        'location_id': self.location_dest_id.id, 'location_dest_id': destination.id,
                        'quality_unit_ids': [Command.set(line.quality_unit_ids.ids)], 'picked': True})], 'picked': True})
                line.with_context(context).write({'quality_sort_good_qty': 0, 'quality_sort_bad_qty': 0})
            if not picking:
                return True  # all uncertain / nothing new: no empty stock document
            picking.with_context(context, cancel_backorder=True)._action_done()
            for line in picking.move_ids.move_line_ids.filtered(lambda row: row.location_dest_id == warehouse.quality_disassembly_defect_location_id):
                scrap = target.env['stock.scrap'].create({'quality_d_unbuild_id': self.id,
                    'quality_d_unit_id': line.quality_unit_ids.id, 'quality_d_source_line_id': line.id,
                    'company_id': self.company_id.id, 'product_id': line.product_id.id,
                    'product_uom_id': line.product_uom_id.id, 'scrap_qty': line.quantity,
                    'location_id': line.location_dest_id.id, 'lot_id': line.lot_id.id,
                    'origin': self.name, 'should_replenish': False})
                scrap.action_validate()
                if scrap.state != 'done':
                    raise UserError(_('Не проведено стандартне списання непридатного компонента.'))
            target.write({'quality_sort_picking_id': picking.id})
            lines.invalidate_recordset(['quality_sort_remaining_qty', 'quality_sorted_good_qty', 'quality_sorted_bad_qty'])
            self.invalidate_recordset(['quality_sort_can_execute', 'quality_actual_sort_picking_ids', 'quality_actual_sort_pending'])
            target.message_post(body=_('Компоненти відсортовано стандартним переміщенням %s. Непридатні списано, невизначені залишено в карантині.', picking.name))
            return self._quality_sort_picking_action()

    def _quality_failed_component_lines(self):
        if not self.quality_actual_return:
            return super()._quality_failed_component_lines()
        warehouse = self.mo_id.picking_type_id.warehouse_id
        return self.env['stock.move'].sudo().search([('quality_disassembly_sort_id', '=', self.id),
            ('state', '=', 'done'), ('location_dest_id', '=', warehouse.quality_disassembly_defect_location_id.id)]).move_line_ids.filtered('quantity')


class ActualSortingStatus(models.Model):
    _inherit = 'quality.alert'

    def _compute_case_status(self):
        super()._compute_case_status()
        for case in self:
            actual = case.sudo().quality_unbuild_ids.filtered(lambda order: order.quality_actual_return and order.state == 'done')
            if any(line.quality_sort_remaining_qty > 1e-9 for order in actual for line in order.quality_actual_sort_line_ids):
                case.production_case_status = 'waiting_d'
                case.production_case_reason = _('Невизначені або неперевірені компоненти залишаються в карантині.')
