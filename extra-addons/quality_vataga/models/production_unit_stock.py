"""Identified selection on native stock lines; quantities remain in Stock.

One scanned item occupies one ordinary reservation line. The cursor on an item
references a posted stock line, never a second quantity or location balance.
"""
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_unit_identity import identity_context
from .stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION


UNIT_STOCK_CONTEXT = 'quality_vataga_unit_stock'
UNIT_STOCK_OPERATION = object()
UNIT_ALLOCATION_CONTEXT = 'quality_vataga_unit_allocation'
UNIT_ALLOCATION_OPERATION = object()
UNIT_POSTING_CONTEXT = 'quality_vataga_unit_posting'
UNIT_POSTING_OPERATION = object()


def unit_stock_internal(env):
    return env.context.get(UNIT_STOCK_CONTEXT) is UNIT_STOCK_OPERATION


def unit_stock_context(env):
    # Quant synchronization never grants permission to assign physical IDs.
    return dict(env.context, **{UNIT_STOCK_CONTEXT: UNIT_STOCK_OPERATION})


def unit_allocation_internal(env):
    return env.context.get(UNIT_ALLOCATION_CONTEXT) is UNIT_ALLOCATION_OPERATION


def unit_allocation_context(env, *, quarantine=False):
    context = dict(env.context, **{UNIT_ALLOCATION_CONTEXT: UNIT_ALLOCATION_OPERATION})
    if quarantine:
        context[QUARANTINE_CONTEXT] = QUARANTINE_OPERATION
    return context


def unit_posting_internal(env):
    return env.context.get(UNIT_POSTING_CONTEXT) is UNIT_POSTING_OPERATION


def unit_posting_context(env):
    return dict(env.context, **{UNIT_POSTING_CONTEXT: UNIT_POSTING_OPERATION})


class ProductionUnitStock(models.Model):
    _inherit = 'quality.production.unit'

    current_line_id = fields.Many2one('stock.move.line', string='Останній фактичний рух',
        readonly=True, copy=False, ondelete='restrict', check_company=True)
    movement_line_ids = fields.Many2many('stock.move.line', 'quality_unit_move_line_rel',
        'unit_id', 'line_id', string='Складська простежуваність', readonly=True, copy=False)
    parent_ids = fields.Many2many('quality.production.unit', 'quality_unit_parent_rel',
        'child_id', 'parent_id', string='Фактично використані деталі', readonly=True, copy=False)
    parent_trace_required = fields.Boolean(compute='_compute_parent_trace_required')

    @api.depends('production_id.move_raw_ids.state', 'production_id.move_raw_ids.move_line_ids.quality_unit_ids')
    def _compute_parent_trace_required(self):
        for unit in self:
            unit.parent_trace_required = bool(unit.sudo().production_id.move_raw_ids.filtered(
                lambda move: move.state == 'done').move_line_ids.quality_unit_ids)

    def _lock_stock_identity(self):
        for unit in self.sudo().sorted('id'):
            unit.with_context(identity_context(self.env)).write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        self.invalidate_recordset()

    def _current_stock_line(self):
        self.ensure_one()
        # Existing .60-.63 identities retain their proven original references.
        return self.current_line_id or self.release_line_id or self.source_line_id

    def _receipt_line_for(self, production):
        self.ensure_one()
        if production == self.production_id:
            return self.source_line_id
        return self.movement_line_ids.filtered(lambda line: line.state == 'done'
            and line.move_id.production_id == production and line.product_id == self.product_id
            and line.lot_id == self.lot_id and line.quantity > 0)

    def _check_stock_selection(self, move, line=False):
        self.ensure_one()
        source = self._current_stock_line()
        if (self.state != 'active' or not source or source.state != 'done'
                or source.quantity <= 0 or self.product_id.type != 'product' or source.product_id != self.product_id
                or source.lot_id != self.lot_id or source.company_id != self.company_id
                or self.company_id != move.company_id or self.product_id != move.product_id
                or source.location_dest_id.usage != 'internal'
                or source.location_dest_id.quality_quarantine
                or source.location_dest_id.warehouse_id != move.location_id.warehouse_id
                or source.location_dest_id not in self.env['stock.location'].search([
                    ('id', 'child_of', move.location_id.id)])
                or source.location_dest_id.warehouse_id.code != 'CAB'):
            raise UserError(_('Виріб не є доступним годним залишком джерела цього переміщення.'))
        if self.current_line_id:
            if self not in source.quality_unit_ids:
                raise UserError(_('Проведений рядок не підтверджує рух цього фізичного ID.'))
        else:
            disposition = self.production_id.quality_disposition_ids
            allowed = {key for lot in (disposition.snapshot or {}).get('plan', {}).get('lots', [])
                       for key in lot.get('good_unit_ids', [])}
            if (len(disposition) != 1 or self.id not in allowed
                    or source.move_id not in disposition.release_move_ids):
                raise UserError(_('Початковий випуск цього ID не підтверджено розподілом ВТК.'))
        if not self.current_line_id and self.env['stock.move.line'].sudo().search_count([
                ('state', '=', 'done'), ('quantity', '>', 0), ('quality_unit_ids', '=', False),
                ('product_id', '=', self.product_id.id), ('company_id', '=', self.company_id.id),
                ('lot_id', '=', self.lot_id.id), ('location_id', '=', source.location_dest_id.id),
                '|', ('date', '>', source.date), '&', ('date', '=', source.date), ('id', '>', source.id)], limit=1):
            raise UserError(_('Після початкового випуску є історичний рух без фізичних ID. Не створюйте фіктивне зіставлення.'))
        if line and (line.product_id != self.product_id or line.company_id != self.company_id
                     or line.lot_id != self.lot_id or line.location_id != source.location_dest_id
                     or line.owner_id != source.owner_id or line.package_id != source.result_package_id):
            raise UserError(_('Рядок руху підмінює партію, власника, пакування або місце фізичного виробу.'))
        reserved = self.env['stock.move.line'].sudo().search([
            ('quality_unit_ids', 'in', self.ids), ('state', 'not in', ['done', 'cancel']), ('quantity', '>', 0)])
        if reserved - (line or self.env['stock.move.line']):
            raise UserError(_('Фізичний виріб уже відібрано для іншого складського рядка.'))
        return source

    def action_scan_parent(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        wizard = self.env['quality.production.unit.scan'].create({'output_unit_id': self.id})
        return {'type': 'ir.actions.act_window', 'name': _('Фактично використані деталі'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}

    def bind_consumed_parent(self, code):
        self.ensure_one()
        production = self.production_id
        production.check_access_rights('write')
        production.check_access_rule('write')
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Походження підтверджує працівник складу з доступом до MO.'))
        previous = self.parent_ids.filtered(lambda item: item.code == code)
        if previous:
            return {'name': self.name, 'result': previous.name}
        if production.state != 'done' or production.quality_disposition_ids or self.state != 'active':
            raise UserError(_('Походження фіксується до розподілу нового виробу.'))
        production.sudo().write({'write_date': fields.Datetime.now()})
        production.flush_recordset(['write_date'])
        parents = production.move_raw_ids.filtered(lambda move: move.state == 'done').move_line_ids.quality_unit_ids
        parent = parents.filtered(lambda item: item.code == code)
        if (len(parent) != 1 or parent == self or parent.product_id == self.product_id
                or parent.company_id != self.company_id or parent.state != 'active'):
            raise UserError(_('Код не належить деталі іншої номенклатури, фактично спожитій цим MO.'))
        (self | parent)._lock_stock_identity()
        if self.sudo().search_count([
                ('production_id', '=', production.id), ('id', '!=', self.id),
                ('parent_ids', 'in', parent.ids)], limit=1):
            raise UserError(_('Фізична деталь уже належить іншому виробу цього MO. '
                              'Один спожитий ID не може бути складовою двох виробів.'))
        consumed = production.move_raw_ids.move_line_ids.filtered(
            lambda line: line.state == 'done' and parent in line.quality_unit_ids)
        output = production.move_finished_ids.filtered(lambda move:
            move.state == 'done' and move.product_id == self.product_id).move_line_ids.filtered(
                lambda line: line.lot_id == self.lot_id and line.quantity > 0)
        if (len(consumed) != 1 or parent._current_stock_line() != consumed
                or consumed.location_dest_id != production.production_location_id
                or len(output) != 1 or consumed not in output.consume_line_ids):
            raise UserError(_('Деталь не має єдиного підтвердженого рядка споживання поточного MO.'))
        if parent not in self.parent_ids:
            self.sudo().with_context(identity_context(self.env)).write({'parent_ids': [Command.link(parent.id)]})
            production.message_post(body=_('Виріб %(child)s: підтверджено спожиту деталь %(parent)s.',
                                           child=self.name, parent=parent.name))
        production._quality_release_if_passed()
        return {'name': self.name, 'result': parent.name}


def prove_unit_quarantine(env, source, *, reservation_lines=None):
    """Runtime physical coverage shared by manufacturing and assigned QC.

    The caller proves ownership of the source; this helper proves native stock.
    """
    empty = {'unit_stock_proven': False, 'held_unit_ids': []}
    if (len(source) != 1 or source.state != 'done' or source.quantity <= 0
            or not source.location_dest_id.quality_quarantine or not source.lot_id
            or source.company_id not in env.companies or source.owner_id or source.result_package_id):
        return empty
    candidates = env['quality.production.unit'].sudo().search([
        ('product_id', '=', source.product_id.id), ('company_id', '=', source.company_id.id),
        ('lot_id', '=', source.lot_id.id), ('state', '=', 'active')])
    held = env['quality.production.unit'].sudo()
    piece = env.ref('uom.product_uom_unit')
    for unit in candidates:
        line = unit._current_stock_line()
        if not line or line.location_dest_id != source.location_dest_id:
            continue
        if (line.state != 'done' or line.product_id != source.product_id or line.lot_id != source.lot_id
                or line.company_id != source.company_id or line.owner_id or line.result_package_id):
            return empty
        covered = line.quality_unit_ids
        if not covered and not unit.current_line_id and line == unit.source_line_id:
            # Unmodified .60-.63 origin references are accepted only as a
            # complete proven receipt pool; never infer an ordinal match.
            covered = env['quality.production.unit'].sudo().search([('source_line_id', '=', line.id)])
        if (unit not in covered or not isclose(line.product_uom_id._compute_quantity(
                line.quantity, piece, round=False), len(covered), abs_tol=1e-9)):
            return empty
        held |= unit
    if not held:
        return empty
    quants = env['stock.quant'].sudo().search([
        ('company_id', '=', source.company_id.id), ('product_id', '=', source.product_id.id),
        ('lot_id', '=', source.lot_id.id), ('location_id', '=', source.location_dest_id.id)])
    quantity = source.product_id.uom_id._compute_quantity(sum(quants.mapped('quantity')), piece, round=False)
    own = reservation_lines or env['stock.move.line']
    if (len(own.quality_unit_ids) != len(own) or any(
            line.state in ('done', 'cancel') or line.product_id != source.product_id
            or line.company_id != source.company_id or line.lot_id != source.lot_id
            or line.location_id != source.location_dest_id or line.owner_id or line.package_id
            or line.result_package_id or len(line.quality_unit_ids) != 1
            or line.quality_unit_ids not in held
            or not isclose(line.quantity_product_uom, 1, abs_tol=1e-9) for line in own)):
        return empty
    reserved = source.product_id.uom_id._compute_quantity(sum(quants.mapped('reserved_quantity')), piece, round=False)
    if (any(quant.quantity < 0 or quant.reserved_quantity < 0 or (quant.quantity and (quant.owner_id or quant.package_id))
            for quant in quants) or not isclose(quantity, len(held), abs_tol=1e-9)):
        return empty
    if not isclose(reserved, len(own), abs_tol=1e-9):
        return empty
    exits = env['stock.move.line'].sudo().search([
        ('state', '=', 'done'), ('quantity', '>', 0), ('quality_unit_ids', '=', False),
        ('product_id', '=', source.product_id.id), ('company_id', '=', source.company_id.id),
        ('lot_id', '=', source.lot_id.id), ('location_id', '=', source.location_dest_id.id),
        ('date', '>=', min(held.mapped(lambda unit: unit._current_stock_line().date)))])
    for line in exits:
        # Known legacy B releases may have pointers but no new M2M yet.
        released = env['quality.production.unit'].sudo().search([('release_line_id', '=', line.id)])
        if (not released or any(unit.production_id.quality_disposition_ids.release_move_ids != line.move_id
                               for unit in released)
                or not isclose(line.product_uom_id._compute_quantity(line.quantity, piece, round=False),
                               len(released), abs_tol=1e-9)):
            return empty
    target = held.filtered(lambda unit: unit._current_stock_line() == source)
    return {'unit_stock_proven': True, 'held_unit_ids': sorted(target.ids)}


class UnitStockMove(models.Model):
    _inherit = 'stock.move'

    quality_unit_tracking_required = fields.Boolean(string='Ідентифікований підбір',
        compute='_compute_unit_tracking_required')

    @api.depends('product_id.product_tmpl_id.quality_unit_identity_control', 'location_id', 'quality_held_move_id')
    def _compute_unit_tracking_required(self):
        for move in self:
            move.quality_unit_tracking_required = move._unit_selection_scope()

    def _unit_selection_scope(self):
        self.ensure_one()
        return bool(self.product_id.sudo().quality_unit_identity_control
                    and self.location_id.usage == 'internal' and self.location_id.warehouse_id.code == 'CAB'
                    and not self.location_id.quality_quarantine and not self.quality_held_move_id)

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create([{key: value for key, value in vals.items()
                                 if key != 'quality_unit_tracking_required'} for vals in vals_list])
        if not unit_posting_internal(self.env) and moves.filtered(
                lambda move: move._unit_selection_scope() and move.state == 'done'):
            raise UserError(_('Створіть відкритий рух і проведіть його зі сканованими ID.'))
        return moves

    def write(self, vals):
        if 'quality_unit_tracking_required' in vals:
            raise AccessError(_('Не можна вимкнути ідентифікований підбір руху.'))
        if 'state' in vals:
            for move in self.filtered(lambda item: item._unit_selection_scope() or item.move_line_ids.quality_unit_ids):
                if move.state == vals['state']:
                    continue
                if move.state in ('done', 'cancel') or (
                        vals['state'] in ('done', 'cancel') and not unit_posting_internal(self.env)):
                    raise UserError(_('Статус фізичного руху змінюється лише штатним проведенням або скасуванням.'))
        binding = {'product_id', 'product_uom', 'location_id', 'location_dest_id', 'company_id',
                   'production_id', 'raw_material_production_id', 'workorder_id', 'picking_id'}
        for move in self.filtered(lambda item: item.move_line_ids.quality_unit_ids):
            if any(move[key].id != (vals[key] or False) for key in binding & vals.keys()):
                raise UserError(_('Призначення проведеного фізичного руху незмінне.'))
        return super().write(vals)

    @timed
    def _action_done(self, cancel_backorder=False):
        with phase(self.env.cr, "UnitStockMove.super._action_done"):
            return super(UnitStockMove, self.with_context(unit_posting_context(self.env)))._action_done(
                cancel_backorder=cancel_backorder)

    def _action_cancel(self):
        return super(UnitStockMove, self.with_context(unit_posting_context(self.env)))._action_cancel()

    def _action_assign(self, force_qty=False):
        # No implicit choice of a physical item from an aggregated lot quant.
        ordinary = self.filtered(lambda move: not move._unit_selection_scope())
        return super(UnitStockMove, ordinary)._action_assign(force_qty=force_qty)

    def _should_bypass_set_qty_producing(self):
        return self._unit_selection_scope() or super()._should_bypass_set_qty_producing()

    def action_scan_stock_unit(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self._unit_selection_scope() or self.state in ('done', 'cancel'):
            raise UserError(_('Скануйте вироби у відкритому контрольованому складському русі.'))
        wizard = self.env['quality.production.unit.scan'].create({'move_id': self.id})
        return {'type': 'ir.actions.act_window', 'name': _('Ідентифікований підбір виробів'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}

    def select_physical_unit(self, code, operation='pick'):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Ідентифікований підбір виконує користувач складу.'))
        if (not self._unit_selection_scope() or self.state not in ('confirmed', 'partially_available', 'assigned')
                or operation not in ('reserve', 'pick', 'unreserve') or not isinstance(code, str)):
            raise UserError(_('Оберіть відкритий складський рух та допустиму дію.'))
        if self.location_dest_id.usage == 'internal' and self.location_dest_id.warehouse_id.code != 'CAB':
            raise UserError(_('Поточний процес фізичних ID обмежено складом CAB.'))
        self.write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        unit = self.env['quality.production.unit'].sudo().search([
            ('code', '=', code.strip()), ('company_id', '=', self.company_id.id)], limit=1)
        if not unit:
            raise UserError(_('Невідомий фізичний ідентифікатор.'))
        unit._lock_stock_identity()
        lines = self.move_line_ids.filtered(lambda line: unit in line.quality_unit_ids and line.quantity > 0)
        if len(lines) > 1:
            raise UserError(_('Дубльоване призначення фізичного виробу.'))
        source = unit._check_stock_selection(self, lines)
        if operation == 'unreserve':
            if lines:
                lines.unlink()
                self._recompute_state()
            return {'name': unit.name, 'result': _('Резерв знято')}
        if not lines:
            piece = self.env.ref('uom.product_uom_unit')
            amount = piece._compute_quantity(1, self.product_id.uom_id, round=False)
            selected = sum(line.quantity_product_uom for line in self.move_line_ids)
            if selected + amount > self.product_qty + 1e-9:
                raise UserError(_('Кількість відібраних ID перевищує попит руху.'))
            # Native quant selection and native move-line creation perform the
            # actual reservation. Never write stock.quant quantities here.
            quantities = self.env['stock.quant']._get_reserve_quantity(
                self.product_id, source.location_dest_id, amount, product_packaging_id=self.product_packaging_id,
                uom_id=self.product_uom, lot_id=unit.lot_id, package_id=source.result_package_id,
                owner_id=source.owner_id, strict=True)
            if not isclose(sum(qty for _quant, qty in quantities), amount, abs_tol=1e-9):
                raise UserError(_('Немає незарезервованого фактичного залишку цього виробу.'))
            quant = quantities[0][0]
            values = self._prepare_move_line_vals(quantity=amount, reserved_quant=quant)
            values.update(quality_unit_ids=[Command.set(unit.ids)], picked=operation == 'pick')
            lines = self.env['stock.move.line'].with_context(unit_allocation_context(self.env)).create(values)
        elif operation == 'pick' and not lines.picked:
            lines.write({'picked': True})
        if operation == 'pick':
            self.picked = True
        self._recompute_state()
        return {'name': unit.name, 'result': _('Відібрано') if operation == 'pick' else _('Зарезервовано')}


class UnitStockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    quality_unit_ids = fields.Many2many('quality.production.unit', 'quality_unit_move_line_rel',
        'line_id', 'unit_id', string='Фізичні вироби ВТК', readonly=True, copy=False)

    def _check_unit_trace_write(self, vals):
        if unit_posting_internal(self.env):
            return
        fields_to_check = {'consume_line_ids', 'produce_line_ids'} & vals.keys()
        if not fields_to_check:
            return
        involved = self.sudo()
        creates_trace = False
        for key in fields_to_check:
            involved |= self.sudo()[key]
            for command in vals[key] or []:
                if not isinstance(command, (list, tuple)) or not command:
                    raise UserError(_('Некоректна команда складської простежуваності.'))
                creates_trace |= command[0] != 5 and (command[0] != 6 or bool(command[2]))
                ids = command[2] if command[0] == 6 else [command[1]] if command[0] in (1, 2, 3, 4) else []
                if any(not isinstance(key, int) or isinstance(key, bool) or key <= 0 for key in ids):
                    raise UserError(_('Для простежуваності потрібні точні ID складських рядків.'))
                involved |= self.sudo().browse(ids)
        # Native backorder copy_data includes empty consume/produce commands
        # for a NEW output line. No existing trace is changed or inherited.
        # Clears on existing lines and every nonempty/nested command remain
        # subject to the immutable native-provenance guard below.
        if not self and not creates_trace:
            return
        protected = involved.filtered(lambda line: line.quality_unit_ids
            or line.move_id.production_id.quality_unit_identity_enabled
            or line.move_id.raw_material_production_id.quality_unit_identity_enabled)
        destination = self.env['stock.move'].sudo().browse(vals.get('move_id'))
        if protected or destination.production_id.quality_unit_identity_enabled or destination.raw_material_production_id.quality_unit_identity_enabled:
            raise UserError(_('Походження фізичних виробів фіксують тільки фактичні операції виробництва.'))

    def _check_unit_allocation(self):
        for line in self:
            controlled = bool(line.quality_unit_ids) or (line.move_id and line.move_id._unit_selection_scope()) or (
                not line.move_id and line.product_id.sudo().quality_unit_identity_control
                and line.location_id.usage == 'internal' and line.location_id.warehouse_id.code == 'CAB')
            if line.quantity <= 0 or not controlled:
                continue
            if (not line.move_id or len(line.quality_unit_ids) != 1
                    or line.product_uom_id.category_id != self.env.ref('uom.product_uom_unit').category_id
                    or not isclose(line.product_uom_id._compute_quantity(line.quantity,
                        self.env.ref('uom.product_uom_unit'), round=False), 1, abs_tol=1e-9)):
                raise UserError(_('Кожен фізичний виріб потребує окремого рядка підбору на одну штуку.'))
            unit = line.quality_unit_ids
            if (line.move_id.raw_material_production_id
                    and line.location_dest_id != line.move_id.raw_material_production_id.production_location_id):
                raise UserError(_('Споживання ID повинно вести до виробничої локації цього MO.'))
            if (line.location_dest_id.usage == 'internal' and line.location_dest_id.warehouse_id.code != 'CAB'):
                raise UserError(_('Переміщення фізичних ID поточного процесу обмежено складом CAB.'))
            unit._check_stock_selection(line.move_id, line)

    @api.model_create_multi
    def create(self, vals_list):
        trace_defaults = self.default_get(['consume_line_ids', 'produce_line_ids', 'move_id'])
        for vals in vals_list:
            self._check_unit_trace_write(dict(trace_defaults, **vals))
        if not unit_allocation_internal(self.env) and (
                any('quality_unit_ids' in vals for vals in vals_list)
                or self.default_get(['quality_unit_ids']).get('quality_unit_ids')):
            raise AccessError(_('Фізичні ID призначаються лише явним скануванням.'))
        lines = super(UnitStockMoveLine, self.with_context(unit_stock_context(self.env))).create(vals_list)
        lines._check_unit_allocation()
        return lines

    def write(self, vals):
        self._check_unit_trace_write(vals)
        if 'state' in vals and not unit_posting_internal(self.env) and self.filtered(
                lambda line: line.quality_unit_ids or (line.move_id and line.move_id._unit_selection_scope())):
            raise UserError(_('Не можна підмінити статус фізичного складського рядка.'))
        if 'date' in vals and not unit_posting_internal(self.env) and self.filtered(
                lambda line: line.state == 'done' and (
                    line.quality_unit_ids or (line.move_id and line.move_id._unit_selection_scope()))):
            raise UserError(_('Дата проведеного фізичного руху зберігається в історії.'))
        if 'quality_unit_ids' in vals and not unit_allocation_internal(self.env):
            raise AccessError(_('Не можна підмінити фізичні ID складського рядка.'))
        if 'quantity' in vals and not unit_allocation_internal(self.env) and any(
                line.quality_unit_ids and not isclose(line.quantity, vals['quantity'], abs_tol=1e-9) for line in self):
            raise UserError(_('Змінюйте фізичний підбір скануванням ID, а не загальною кількістю рядка.'))
        binding = {'product_id', 'product_uom_id', 'location_id', 'lot_id', 'move_id', 'company_id',
                   'picking_id', 'package_id', 'owner_id'}
        for line in self.filtered('quality_unit_ids'):
            if any(line[key].id != (vals[key] or False) for key in binding & vals.keys()):
                raise UserError(_('Спочатку зніміть підбір за ID перед зміною призначення складського рядка.'))
        if self.filtered(lambda line: line.state == 'done' and line.quality_unit_ids) and (
                {'quantity', 'lot_id', 'product_id', 'product_uom_id', 'location_id', 'location_dest_id',
                 'move_id', 'company_id', 'package_id', 'result_package_id', 'owner_id', 'quality_unit_ids'} & vals.keys()):
            raise UserError(_('Складські докази фізичного виробу після проведення незмінні.'))
        result = super(UnitStockMoveLine, self.with_context(unit_stock_context(self.env))).write(vals)
        if {'quantity', 'lot_id', 'product_id', 'product_uom_id', 'location_id', 'move_id',
                'company_id', 'package_id', 'owner_id', 'quality_unit_ids'} & vals.keys():
            self.filtered(lambda line: line.state not in ('done', 'cancel'))._check_unit_allocation()
        return result

    @timed
    def _action_done(self):
        pending = self.filtered(lambda line: line.state not in ('done', 'cancel'))
        if not unit_posting_internal(self.env) and pending.filtered(
                lambda line: line.quality_unit_ids or (line.move_id and line.move_id._unit_selection_scope())):
            raise UserError(_('Фізичні рядки проводяться лише через штатний складський рух.'))
        units = pending.quality_unit_ids
        units._lock_stock_identity()
        pending._check_unit_allocation()
        with phase(self.env.cr, "UnitStockMoveLine.super._action_done"):
            result = super(UnitStockMoveLine, self.with_context(unit_stock_context(self.env)))._action_done()
        for line in pending.filtered(lambda item: item.quantity > 0 and item.quality_unit_ids):
            values = {'current_line_id': line.id}
            if line.location_dest_id.scrap_location:
                values.update(state='scrapped', terminal_line_id=line.id)
            line.quality_unit_ids.sudo().with_context(identity_context(self.env)).write(values)
        return result

    def unlink(self):
        return super(UnitStockMoveLine, self.with_context(unit_stock_context(self.env))).unlink()

    @api.ondelete(at_uninstall=False)
    def _keep_posted_unit_line(self):
        if self.filtered(lambda line: line.state == 'done' and line.quality_unit_ids):
            raise UserError(_('Проведений рух фізичного виробу не видаляється.'))


class UnitGenealogyProduction(models.Model):
    _inherit = 'mrp.production'

    @timed
    def _post_inventory(self, cancel_backorder=False):
        for production in self:
            for move in production.move_raw_ids.filtered(lambda item:
                    item._unit_selection_scope() and item.state not in ('done', 'cancel') and item.product_uom_qty > 0):
                selected = move.move_line_ids.filtered(lambda line: line.picked and line.quantity > 0)
                if not selected:
                    raise UserError(_('Спочатку явно відберіть фізичні деталі для кожного контрольованого компонента.'))
                selected._check_unit_allocation()
        with phase(self.env.cr, "UnitGenealogyProduction.super._post_inventory"):
            return super(UnitGenealogyProduction, self.with_context(unit_posting_context(self.env)))._post_inventory(
                cancel_backorder=cancel_backorder)

    def _quality_disposition_options(self, receipts, checks, sources, facts):
        result = super()._quality_disposition_options(receipts, checks, sources, facts)
        parents = self.move_raw_ids.filtered(lambda move: move.state == 'done').move_line_ids.quality_unit_ids
        if self.quality_unit_identity_enabled and parents and not self.quality_unit_continuation:
            children = self.sudo()._quality_scope_units()
            if (not children or any(not unit.parent_ids or unit.parent_ids - parents for unit in children)
                    or children.parent_ids != parents
                    or sum(len(unit.parent_ids) for unit in children) != len(parents)):
                result['parent_trace_complete'] = False
        return result


class UnitStockQuant(models.Model):
    _inherit = 'stock.quant'

    def _check_identified_quant_change(self, values=None):
        if unit_stock_internal(self.env):
            return
        values = values or {}
        product = self.env['product.product'].sudo().browse(values.get('product_id'))
        location = self.env['stock.location'].browse(values.get('location_id'))
        pairs = [(quant.product_id, quant.location_id) for quant in self.sudo()]
        pairs += [(product or quant.product_id, location or quant.location_id) for quant in self.sudo()]
        if not self:
            pairs = [(product, location)]
        for candidate, place in pairs:
            if (candidate.quality_unit_identity_control and place.usage == 'internal' and place.warehouse_id.code == 'CAB'):
                raise UserError(_('Залишок виробів з фізичними ID змінюється лише ідентифікованими складськими рухами.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('quantity') or vals.get('reserved_quantity'):
                self._check_identified_quant_change(vals)
        quants = super().create(vals_list)
        quants.filtered(lambda quant: quant.quantity or quant.reserved_quantity)._check_identified_quant_change()
        return quants

    def write(self, vals):
        if {'quantity', 'reserved_quantity', 'product_id', 'location_id', 'lot_id', 'company_id',
                'package_id', 'owner_id', 'inventory_quantity'} & vals.keys():
            self._check_identified_quant_change(vals)
        return super().write(vals)

    def _apply_inventory(self):
        self._check_identified_quant_change()
        return super()._apply_inventory()

    @api.ondelete(at_uninstall=False)
    def _keep_identified_quant(self):
        self.filtered(lambda quant: quant.quantity or quant.reserved_quantity)._check_identified_quant_change()
