"""Native Repair parts for new cases; frozen historical replacement plans remain valid."""
from collections import defaultdict
from math import isclose, isfinite

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_case_repair import repair_context, repair_internal
from .production_disassembly_composition import composition_sources
from .production_component_replacement import check_return_budget, current_component_ids
from .production_unit_stock import unit_allocation_internal, unit_allocation_context


PART_FIELDS = {'name', 'repair_line_type', 'product_id', 'product_uom', 'product_uom_qty', 'quantity',
               'picked', 'move_line_ids', 'quality_native_source_line_id', 'sequence', 'additional',
               'company_id', 'repair_id', 'state', 'date', 'date_deadline', 'description_picking'}
PART_FIELDS |= {'picking_type_id', 'location_id', 'location_dest_id', 'partner_id', 'product_packaging_id', 'lot_ids'}
DETAIL_FIELDS = {'product_id', 'product_uom_id', 'quantity', 'lot_id', 'lot_name', 'location_id',
                 'location_dest_id', 'company_id', 'move_id', 'picked', 'quality_unit_ids',
                 'owner_id', 'package_id', 'result_package_id'}


def validate_part_values(repair, values, move=None, *, creating=False):
    """Validate public nested commands BEFORE entering the private Repair context."""
    if (values.keys() - PART_FIELDS or values.get('repair_id', repair.id) != repair.id
            or values.get('company_id', repair.company_id.id) != repair.company_id.id
            or 'state' in values and (not creating or values['state'] != 'draft')):
        raise AccessError(_('Дозволено змінювати тільки штатні поля деталей цього ремонту.'))
    if 'repair_line_type' in values and values['repair_line_type'] not in ('add', 'remove', 'recycle'):
        raise AccessError(_('Не можна створювати або змінювати рух готового виробу через таблицю деталей.'))
    kind = values.get('repair_line_type', move.repair_line_type if move else repair.env.context.get('default_repair_line_type', 'add'))
    source, destination = repair.env['stock.move']._get_repair_locations(kind, repair)
    expected = {'picking_type_id': repair.picking_type_id.id, 'location_id': source.id,
                'location_dest_id': destination.id, 'partner_id': repair.partner_id.id, 'product_packaging_id': False}
    if creating:
        # Native Parts sends empty hidden locations for a new virtual row.
        # Repair.create normally fills these from the repair/type afterwards;
        # apply the same canonical defaults before checking public commands.
        for key in ('picking_type_id', 'location_id', 'location_dest_id'):
            if not values.get(key):
                values[key] = expected[key]
    if any(key in values and values[key] != value for key, value in expected.items()):
        raise AccessError(_('Тип операції, локації та призначення деталей визначає цей ремонт.'))
    for command in values.get('move_line_ids', []):
        if (command[0] not in (0, 1, 2, 5)
                or command[0] in (1, 2) and (not move or command[1] not in move.move_line_ids.ids)):
            raise AccessError(_('Не можна приєднувати сторонні фактичні рядки ремонту.'))
        if command[0] in (0, 1):
            detail = command[2]
            if (detail.keys() - DETAIL_FIELDS
                    or any(detail.get(key) for key in ('owner_id', 'package_id', 'result_package_id'))
                    or 'move_id' in detail and (not move or detail['move_id'] != move.id)
                    or detail.get('company_id', repair.company_id.id) != repair.company_id.id
                    or 'quality_unit_ids' in detail and not unit_allocation_internal(repair.env)):
                raise AccessError(_('Фактичний рядок не приймає чужі зв’язки або складські докази.'))


class NativeRepairParts(models.Model):
    _inherit = 'repair.order'

    quality_native_parts = fields.Boolean(readonly=True, copy=False)

    def _c_scope(self, *, live=False):
        legacy = self.filtered(lambda row: not row.quality_native_alert_id)
        super(NativeRepairParts, legacy)._c_scope(live=live)
        for repair in self - legacy:
            case, source, unit = repair.sudo().quality_c_alert_id, repair.sudo().quality_c_source_line_id, repair.sudo().quality_c_unit_id
            scope = next((row for row in case.production_residual_approval or [] if row['id'] == source.id), None)
            identified = case.production_case_mo_id.quality_unit_identity_enabled
            if (not case._native_operations() or not scope or repair.quality_c_decision_id
                    or repair.product_qty != 1 or repair.product_uom != self.env.ref('uom.product_uom_unit')
                    or repair.product_id != source.product_id or repair.lot_id != source.lot_id
                    or repair.company_id != case.company_id or repair.location_id != source.location_dest_id
                    or not repair.location_id.quality_quarantine or not repair.quality_c_point_ids
                    or set(repair.quality_c_point_ids.ids) != set(case.production_case_check_ids.point_id.ids)
                    or identified and (not unit or unit.id not in scope.get('held_unit_ids', []))
                    or not identified and unit or not repair._c_parts_valid()
                    or repair.quality_incoming_disposition_id or repair.picking_id or repair.sale_order_id or repair.sale_order_line_id):
                raise UserError(_('Ремонт має відповідати підтвердженому браку, партії та карантину.'))
            if live:
                available = case._native_available_scope(excluding=repair)
                current = next((row for row in available if row['id'] == source.id), None)
                if not current or (identified and unit.id not in current.get('held_unit_ids', [])):
                    raise UserError(_('Виріб уже використано іншим документом.'))
                if identified:
                    unit._lock_stock_identity()
                    if unit.state != 'active' or unit._current_stock_line() != source:
                        raise UserError(_('Фізичний виріб не перебуває у вихідному карантині.'))
                # Native repair's finished self-move is created only at completion;
                # component reservations are in their own stock location.
                case._native_check_stock(case._native_available_scope(excluding=repair, claims=False), repair=repair)

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['quality_native_parts']).get('quality_native_parts')
        if not repair_internal(self.env) and any(vals.get('quality_native_parts', default) for vals in vals_list):
            raise AccessError(_('Режим деталей ремонту визначає сервер.'))
        for vals in vals_list:
            if repair_internal(self.env) and vals.get('quality_c_decision_id'):
                decision = self.env['quality.production.case.decision'].browse(vals['quality_c_decision_id'])
                vals['quality_native_parts'] = not any(scope.get('replacement_plan') for scope in decision.scope or [])
        return super().create(vals_list)

    def write(self, vals):
        if not repair_internal(self.env) and 'quality_native_parts' in vals:
            raise AccessError(_('Режим деталей ремонту незмінний.'))
        native = self.filtered('quality_native_parts')
        if not repair_internal(self.env) and self and all(self.mapped('quality_native_alert_id')) and vals.keys() == {'user_id'}:
            self._c_actor()
            if any(repair.state in ('done', 'cancel') for repair in self):
                raise UserError(_('Відповідальний завершеного ремонту незмінний.'))
            user = self.env['res.users'].browse(vals['user_id'])
            if user and (not user.active or user.share or not user.has_group('stock.group_stock_user')
                    or any(repair.company_id not in user.company_ids for repair in self)):
                raise UserError(_('Оберіть внутрішнього виконавця зі стандартними правами складу цієї компанії.'))
            return super(NativeRepairParts, self.with_context(repair_context(self.env))).write(vals)
        if not repair_internal(self.env) and native and 'move_ids' in vals:
            allowed = {'move_ids', 'internal_notes', 'user_id'} if all(native.mapped('quality_native_alert_id')) else {'move_ids'}
            if native != self or vals.keys() - allowed:
                raise AccessError(_('Редагуйте деталі окремо від реквізитів виробу.'))
            native._c_actor()
            if any(repair.state in ('done', 'cancel') for repair in native):
                raise UserError(_('Деталі завершеного ремонту незмінні.'))
            if 'user_id' in vals:
                user = self.env['res.users'].browse(vals['user_id'])
                if user and (not user.active or user.share or not user.has_group('stock.group_stock_user')
                        or any(repair.company_id not in user.company_ids for repair in self)):
                    raise UserError(_('Оберіть виконавця зі стандартними правами складу цієї компанії.'))
            for repair in native:
                for command in vals['move_ids']:
                    if (command[0] not in (0, 1, 2)
                            or command[0] in (1, 2) and command[1] not in repair.move_ids.ids):
                        raise AccessError(_('Не можна приєднувати сторонні рухи до ремонту.'))
                    if command[0] in (0, 1):
                        validate_part_values(repair, command[2],
                            self.env['stock.move'].browse(command[1]) if command[0] == 1 else None,
                            creating=command[0] == 0)
            return super(NativeRepairParts, self.with_context(repair_context(self.env))).write(vals)
        return super().write(vals)

    def _c_parts_valid(self):
        if not self.quality_native_parts:
            return super()._c_parts_valid()
        return all(move.product_id and move.product_id != self.product_id
            and move.company_id == self.company_id and move.repair_line_type in ('add', 'remove', 'recycle')
            and isfinite(move.product_uom_qty) and move.product_uom_qty >= 0
            and not move.picking_id and not move.production_id and not move.raw_material_production_id
            and not move.unbuild_id and not move.consume_unbuild_id for move in self.move_ids)

    def _c_allow_part_create(self, values):
        if not self.quality_native_parts:
            return super()._c_allow_part_create(values)
        return bool(repair_internal(self.env) and self.state not in ('done', 'cancel')
            and values.get('repair_line_type') in ('add', 'remove', 'recycle')
            and values.get('product_id') != self.product_id.id)

    def action_assign(self):
        if self.filtered('quality_native_parts'):
            if not all(self.mapped('quality_native_parts')):
                raise UserError(_('Перевіряйте деталі керованих ремонтів окремо.'))
            self._c_actor()
            return super(NativeRepairParts, self.with_context(repair_context(self.env))).action_assign()
        return super().action_assign()

    def action_unreserve(self):
        if self.filtered('quality_native_parts'):
            if not all(self.mapped('quality_native_parts')):
                raise UserError(_('Знімайте резерви керованих ремонтів окремо.'))
            self._c_actor()
            return super(NativeRepairParts, self.with_context(repair_context(self.env))).action_unreserve()
        return super().action_unreserve()

    def _native_return_source(self, move, line):
        raw = composition_sources(self.quality_c_alert_id.production_case_mo_id)[1]
        matches = raw.filtered(lambda source: source.product_id == move.product_id
            and source.lot_id == line.lot_id
            and (not line.quality_unit_ids or bool(line.quality_unit_ids & source.quality_unit_ids)))
        if move.quality_native_source_line_id:
            matches &= move.quality_native_source_line_id
        if len(matches) != 1:
            raise UserError(_('Оберіть фактично спожитий рядок компонента та його партію для Remove/Recycle.'))
        return matches

    def _c_validate_part_move(self, move):
        if not self.quality_native_parts:
            return super()._c_validate_part_move(move)
        if move.state == 'cancel' and not move.quantity:
            return
        if not repair_internal(self.env) or not self._c_parts_valid():
            raise AccessError(_('Деталі проводить лише штатне виконання цього ремонту.'))
        expected = move._get_repair_locations(move.repair_line_type)
        lines = move.move_line_ids.filtered('quantity')
        if (not lines or (move.location_id, move.location_dest_id) != expected
                or any(line.product_id != move.product_id or line.company_id != self.company_id
                    or not isfinite(line.quantity) or line.quantity <= 0
                    or line.owner_id or line.package_id or line.result_package_id
                    or line.location_id != move.location_id or line.location_dest_id != move.location_dest_id
                    or line.product_id.tracking != 'none' and not line.lot_id
                    for line in lines)):
            raise UserError(_('Перевірте фактичну кількість, партії та локації деталей ремонту.'))
        for line in lines:
            if move.repair_line_type != 'add':
                source = self._native_return_source(move, line)
                line.with_context(repair_context(self.env)).write({'quality_native_removed_source_id': source.id})
                if move.origin_returned_move_id != source.move_id:
                    move.with_context(repair_context(self.env)).write({'origin_returned_move_id': source.move_id.id})
                if line.quality_unit_ids and line.quality_unit_ids - current_component_ids(self.quality_c_unit_id):
                    raise UserError(_('Знята деталь не належить цьому фізичному виробу.'))

    def action_repair_done(self):
        native = self.filtered('quality_native_parts')
        if not native:
            return super().action_repair_done()
        if native != self:
            raise UserError(_('Завершуйте штатні ремонти окремо.'))
        with self.env.cr.savepoint():
            self._c_actor()
            if len(self.company_id) != 1:
                raise UserError(_('Завершуйте ремонти різних компаній окремо.'))
            requests, source_requests, seen = {}, defaultdict(float), set()
            additions = defaultdict(float)
            for repair in self.filtered(lambda record: record.state != 'done'):
                target = repair.with_context(repair_context(self.env))
                for move in target.move_ids.filtered(lambda record: record.state != 'cancel' and record.quantity > 0):
                    target._c_validate_part_move(move)
                    for line in move.move_line_ids.filtered('quantity'):
                        if seen & set(line.quality_unit_ids.ids):
                            raise UserError(_('Один фізичний компонент не можна використати двічі в ремонті.'))
                        seen.update(line.quality_unit_ids.ids)
                        if move.repair_line_type == 'add':
                            additions[line.product_id.id, line.lot_id.id, line.location_id.id] += line.quantity_product_uom
                        else:
                            source = target._native_return_source(move, line)
                            source.move_id.sudo().write({'write_date': fields.Datetime.now()})
                            source.move_id.flush_recordset(['write_date'])
                            key = (source.move_id.id, source.lot_id.id)
                            requests.setdefault(key, [source, 0])[1] += line.quantity_product_uom
                            source_requests[source.id] += line.quantity_product_uom
            # Validate the whole batch against one balance; per-order checks
            # could both accept the same last anonymous replacement component.
            for (product_id, lot_id, location_id), quantity in sorted(additions.items()):
                if self.env['product.product'].browse(product_id).type != 'product':
                    continue  # retain standard consumable semantics
                quants = self.env['stock.quant'].sudo().search([('company_id', '=', self.company_id.id),
                    ('product_id', '=', product_id), ('lot_id', '=', lot_id), ('location_id', '=', location_id)])
                if quants:
                    quants.flush_recordset()
                    self.env.cr.execute('SELECT id FROM stock_quant WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(quants.ids)])
                    quants.invalidate_recordset()
                own = self.move_ids.filtered(lambda move: move.repair_line_type == 'add'
                    and move.state not in ('done', 'cancel')).move_line_ids.filtered(
                    lambda line: line.product_id.id == product_id and line.lot_id.id == lot_id and line.location_id.id == location_id)
                available = sum(quants.mapped('quantity')) - sum(quants.mapped('reserved_quantity')) + sum(own.mapped('quantity_product_uom'))
                if (any(quant.quantity < 0 or quant.owner_id or quant.package_id for quant in quants)
                        or quantity > sum(quants.mapped('quantity')) + 1e-9 or quantity > available + 1e-9):
                    raise UserError(_('Недостатньо придатних нових компонентів без чужого резерву.'))
            for source_id, quantity in source_requests.items():
                if quantity > self.env['stock.move.line'].browse(source_id).quantity_product_uom + 1e-9:
                    raise UserError(_('Фактичний повернений рядок перевищує своє джерело споживання.'))
            for source, quantity in requests.values():
                check_return_budget(source, quantity)
            target = self.with_company(self.company_id)
            result = super(NativeRepairParts, target).action_repair_done()
            for repair in target:
                if repair.move_ids.filtered(lambda move: move.repair_line_type == 'remove' and move.state == 'done'):
                    repair.action_scrap_removed_components()
            return result


class NativeRepairMove(models.Model):
    _inherit = 'stock.move'

    quality_native_source_line_id = fields.Many2one('stock.move.line', string='Спожитий рядок', copy=False,
        ondelete='restrict', help='Лише якщо партія має кілька рядків фактичного споживання.')

    def _get_repair_locations(self, repair_line_type, repair_id=False):
        repair = repair_id or self.repair_id
        if not repair.quality_native_parts or repair_line_type not in ('add', 'remove', 'recycle'):
            return super()._get_repair_locations(repair_line_type, repair_id)
        production = repair.quality_c_alert_id.production_case_mo_id
        warehouse = production.picking_type_id.warehouse_id
        if repair_line_type == 'add':
            return warehouse.lot_stock_id, production.production_location_id
        destination = (warehouse.quality_disassembly_defect_location_id
                       if repair_line_type == 'remove' else repair.recycle_location_id)
        if repair_line_type == 'remove':
            warehouse._quality_check_disassembly_locations()
            if not destination:
                raise UserError(_('Налаштуйте захищений ізолятор знятих компонентів на складі CAB.'))
        if repair_line_type == 'recycle' and (destination.quality_quarantine or destination != warehouse.lot_stock_id):
            raise UserError(_('Для Recycle потрібне стандартне місце придатних компонентів на складі CAB.'))
        return production.production_location_id, destination

    @api.model_create_multi
    def create(self, vals_list):
        repairs = self.env['repair.order'].browse([vals.get('repair_id', self.env.context.get('default_repair_id'))
            for vals in vals_list if vals.get('repair_id', self.env.context.get('default_repair_id'))]).filtered('quality_native_parts')
        if repairs and not repair_internal(self.env):
            repairs._c_actor()
            if any(vals.get('repair_id', self.env.context.get('default_repair_id')) not in repairs.ids for vals in vals_list):
                raise AccessError(_('Не змішуйте деталі керованого ремонту зі сторонніми документами.'))
            if any(vals.get('repair_line_type', self.env.context.get('default_repair_line_type')) not in ('add', 'remove', 'recycle') for vals in vals_list):
                raise AccessError(_('Пряме створення руху готового виробу заборонено.'))
            for vals in vals_list:
                repair = repairs.browse(vals.get('repair_id', self.env.context.get('default_repair_id')))
                validate_part_values(repair, vals, creating=True)
            return super(NativeRepairMove, self.with_context(repair_context(self.env))).create(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        native = self.filtered(lambda move: move.repair_id.quality_native_parts)
        if native and not repair_internal(self.env):
            native.repair_id._c_actor()
            if native != self or any(move.state in ('done', 'cancel') for move in native) or vals.keys() - {
                    'product_id', 'repair_line_type', 'product_uom', 'product_uom_qty', 'quantity',
                    'picked', 'move_line_ids', 'quality_native_source_line_id', 'name', 'sequence'}:
                raise AccessError(_('Реквізити та проведені рухи ремонту незмінні.'))
            for move in native:
                validate_part_values(move.repair_id, vals, move)
            return super(NativeRepairMove, self.with_context(repair_context(self.env))).write(vals)
        return super().write(vals)

    def unlink(self):
        native = self.filtered(lambda move: move.repair_id.quality_native_parts)
        if native:
            native.repair_id._c_actor()
            if any(move.state not in ('draft', 'cancel') for move in native):
                raise UserError(_('Видалити можна лише непроведену деталь.'))
        return super().unlink()

    def _unit_selection_scope(self):
        if self.repair_id.quality_native_parts and self.repair_line_type in ('add', 'remove', 'recycle'):
            return bool(self.product_id.sudo().quality_unit_identity_control)
        return super()._unit_selection_scope()

    def select_physical_unit(self, code, operation='pick'):
        repair = self.repair_id
        if not repair.quality_native_parts or not self.repair_line_type:
            return super().select_physical_unit(code, operation=operation)
        repair._c_actor()
        target = self.with_context(repair_context(self.env))
        if self.repair_line_type == 'add':
            return super(NativeRepairMove, target).select_physical_unit(code, operation=operation)
        # A virtual Production quant is an accounting counterpart, not available
        # stock. Reuse the existing scanner, but prove removals by consumed ID and
        # the native return budget rather than reserving a virtual quant.
        self.ensure_one()
        if (self.state not in ('confirmed', 'partially_available', 'assigned')
                or operation not in ('reserve', 'pick', 'unreserve') or not isinstance(code, str)):
            raise UserError(_('Оберіть підтверджену деталь ремонту та допустиму дію сканування.'))
        unit = self.env['quality.production.unit'].sudo().search([
            ('code', '=', code.strip()), ('company_id', '=', self.company_id.id)], limit=1)
        if not unit:
            raise UserError(_('Невідомий фізичний компонент.'))
        unit._lock_stock_identity()
        unit._check_stock_selection(target)
        existing = self.move_line_ids.filtered(lambda line: unit in line.quality_unit_ids and line.quantity > 0)
        if len(existing) > 1:
            raise UserError(_('Дубльоване призначення фізичного компонента.'))
        context = unit_allocation_context(target.env, quarantine=True)
        if operation == 'unreserve':
            existing.with_context(context).unlink()
        elif not existing:
            amount = self.env.ref('uom.product_uom_unit')._compute_quantity(1, self.product_id.uom_id, round=False)
            if sum(self.move_line_ids.mapped('quantity_product_uom')) + amount > self.product_qty + 1e-9:
                raise UserError(_('Кількість ID перевищує потребу ремонту.'))
            values = target._prepare_move_line_vals(quantity=amount)
            values.update(lot_id=unit.lot_id.id, quality_unit_ids=[Command.set(unit.ids)], picked=operation == 'pick')
            self.env['stock.move.line'].with_context(context).create(values)
        elif operation == 'pick':
            existing.with_context(context).write({'picked': True})
        if operation == 'pick':
            target.write({'picked': True})
        target._recompute_state()
        return {'name': unit.name, 'result': _('Відібрано') if operation != 'unreserve' else _('Резерв знято')}


class NativeRepairComponentIdentity(models.Model):
    _inherit = 'quality.production.unit'

    def _check_stock_selection(self, move, line=False):
        repair = move.repair_id
        if not repair.quality_native_parts or not move.repair_line_type:
            return super()._check_stock_selection(move, line)
        self.ensure_one()
        repair._c_actor()
        current = self._current_stock_line()
        if (self.state != 'active' or self.product_id != move.product_id or self.company_id != repair.company_id
                or current.location_dest_id != move.location_id or line and (line.lot_id != self.lot_id
                    or not isclose(line.quantity_product_uom, self.env.ref('uom.product_uom_unit')._compute_quantity(
                        1, self.product_id.uom_id, round=False), abs_tol=1e-9))):
            raise UserError(_('Фізичний компонент не відповідає джерелу ремонту.'))
        if move.repair_line_type != 'add' and self not in current_component_ids(repair.quality_c_unit_id):
            raise UserError(_('Оберіть компонент саме цього виробу.'))
        return current


class NativeRepairPartDetail(models.Model):
    _inherit = 'stock.move.line'

    quality_native_removed_source_id = fields.Many2one('stock.move.line', readonly=True, copy=False,
                                                       ondelete='restrict')

    def _check_native_part_editor(self, move=None):
        moves = self.move_id | (move or self.env['stock.move'])
        native = moves.filtered(lambda record: record.repair_id.quality_native_parts and record.repair_line_type)
        if native and not repair_internal(self.env):
            native.repair_id._c_actor()
            if any(move.state in ('done', 'cancel') for move in native):
                raise UserError(_('Фактичні рядки завершеного ремонту незмінні.'))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['move_id']).get('move_id')
        source_default = self.default_get(['quality_native_removed_source_id']).get('quality_native_removed_source_id')
        if not repair_internal(self.env) and any(vals.get('quality_native_removed_source_id', source_default) for vals in vals_list):
            raise AccessError(_('Джерело знятого компонента фіксується при проведенні.'))
        native_flags = []
        for vals in vals_list:
            self._check_native_part_editor(self.env['stock.move'].browse(vals.get('move_id', default)))
            move = self.env['stock.move'].browse(vals.get('move_id', default))
            native_flags.append(bool(move.repair_id.quality_native_parts and move.repair_line_type))
            if move.repair_id.quality_native_parts and not repair_internal(self.env) and vals.keys() - DETAIL_FIELDS:
                raise AccessError(_('Фактичний рядок деталі не приймає статус проведення або історичні докази.'))
            if move.repair_id.quality_native_parts and any(vals.get(key) for key in ('owner_id', 'package_id', 'result_package_id')):
                raise UserError(_('Компоненти цього ремонту не приймають власника або пакування.'))
        if not repair_internal(self.env) and any(native_flags):
            if not all(native_flags):
                raise AccessError(_('Створюйте фактичні рядки керованих деталей окремо.'))
            return super(NativeRepairPartDetail, self.with_context(repair_context(self.env))).create(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_native_removed_source_id' in vals and not repair_internal(self.env):
            raise AccessError(_('Історичне джерело знятої деталі незмінне.'))
        self._check_native_part_editor(self.env['stock.move'].browse(vals.get('move_id')))
        native = self.filtered(lambda line: line.move_id.repair_id.quality_native_parts)
        if native and not repair_internal(self.env):
            if ('move_id' in vals and any(line.move_id.id != vals['move_id'] for line in native)
                    or any(vals.get(key) for key in ('owner_id', 'package_id', 'result_package_id'))):
                raise AccessError(_('Рядок не переноситься до іншого руху та не приймає пакування або власника.'))
        if (not repair_internal(self.env) and self.move_id.filtered(lambda move: move.repair_id.quality_native_parts)
                and vals.keys() - DETAIL_FIELDS):
            raise AccessError(_('Не можна підмінити стан або походження фактичного рядка ремонту.'))
        if native and not repair_internal(self.env):
            if native != self:
                raise AccessError(_('Змінюйте фактичні рядки керованих деталей окремо.'))
            return super(NativeRepairPartDetail, self.with_context(repair_context(self.env))).write(vals)
        return super().write(vals)

    def unlink(self):
        self._check_native_part_editor()
        native = self.filtered(lambda line: line.move_id.repair_id.quality_native_parts and line.move_id.repair_line_type)
        if native and not repair_internal(self.env):
            if native != self:
                raise AccessError(_('Видаляйте непроведені рядки керованих деталей окремо.'))
            return super(NativeRepairPartDetail, self.with_context(repair_context(self.env))).unlink()
        return super().unlink()
