"""Private native Stock executor for a proved physical D plan.

The public managed-unbuild action proves existing C authority, immutable scope,
prior recoveries and composition under the shared case lock before entry.
"""
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_case_stock_guards import has_production_case
from .production_unit_identity import identity_context
from .production_unit_stock import (
    UNIT_ALLOCATION_CONTEXT, UNIT_ALLOCATION_OPERATION, UNIT_POSTING_CONTEXT, UNIT_POSTING_OPERATION)
from .stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION


DISASSEMBLY_CONTEXT = 'quality_vataga_disassembly'
DISASSEMBLY_OPERATION = object()
PREPARING_CONTEXT = 'quality_vataga_disassembly_preparing'


def disassembly_internal(env):
    return env.context.get(DISASSEMBLY_CONTEXT) is DISASSEMBLY_OPERATION


def disassembly_context(env):
    # Never carry a public default_*, nested create command or posting switch
    # into a context that grants private Stock/identity preparation privileges.
    context = {'allowed_company_ids': [env.company.id] + (env.companies - env.company).ids,
               QUARANTINE_CONTEXT: QUARANTINE_OPERATION,
               UNIT_ALLOCATION_CONTEXT: UNIT_ALLOCATION_OPERATION,
               UNIT_POSTING_CONTEXT: UNIT_POSTING_OPERATION,
               DISASSEMBLY_CONTEXT: DISASSEMBLY_OPERATION}
    for name in ('lang', 'tz'):
        if env.context.get(name):
            context[name] = env.context[name]
    return context


def _stock_quantity(env, product, lot, location):
    quants = env['stock.quant'].sudo().search([
        ('company_id', '=', env.company.id), ('product_id', '=', product.id),
        ('lot_id', '=', lot.id), ('location_id', '=', location.id)])
    if any(quant.quantity < 0 or quant.reserved_quantity or quant.owner_id or quant.package_id for quant in quants):
        raise UserError(_('Розбирання потребує точного залишку без резерву, власника та пакування.'))
    return sum(quants.mapped('quantity'))


def complete_exact_unbuild(unbuild, source, recovery_plan):
    """Post a prepared native unbuild from Q into protected component inspection.

    Quantities in recovery_plan are native product UoM, never an MO proportion.
    Public callers cannot manufacture the identity-based private context token.
    No stock operation uses sudo. A failure must roll back the calling action.
    """
    unbuild.ensure_one()
    sources = source
    source = sources[:1]
    env = unbuild.env
    if not disassembly_internal(env):
        raise AccessError(_('Потрібне підтверджене виконання керованої розбірки.'))
    unbuild.check_access_rights('write')
    unbuild.check_access_rule('write')
    production = unbuild.mo_id
    from .production_disassembly_composition import composition_sources, requires_finished_ids
    from .production_component_replacement import current_component_ids, line_production
    stages, allowed_raw, _children = composition_sources(production)
    # Different continuation MOs may recover components from the SAME original
    # consumption. Update its native rows, not just the final MO, so PostgreSQL
    # serialization/retry protects the shared recovery ceiling across cases.
    for move in allowed_raw.move_id.sudo().sorted('id'):
        move.write({'write_date': fields.Datetime.now()})
    allowed_raw.move_id.flush_recordset(['write_date'])
    origin_production = (source.move_id.production_id or source.move_id.quality_assignment_check_id.production_id
                         or source.move_id.repair_id.quality_c_alert_id.production_case_mo_id)
    if (not sources or unbuild.state != 'draft' or unbuild.produce_line_ids or unbuild.consume_line_ids
            or production.state != 'done' or production != origin_production
            or source.state != 'done' or source.quantity <= 0 or source.owner_id or source.result_package_id
            or source.product_id != unbuild.product_id or source.company_id != unbuild.company_id
            or unbuild.company_id != env.company or source.lot_id != unbuild.lot_id
            or source.location_dest_id != unbuild.location_id or not unbuild.location_id.quality_quarantine
            or not unbuild.location_dest_id.quality_quarantine
            or unbuild.location_id == unbuild.location_dest_id
            or unbuild.location_id.warehouse_id.code != 'CAB'
            or unbuild.location_dest_id.warehouse_id != unbuild.location_id.warehouse_id
            or unbuild.location_dest_id.company_id != unbuild.company_id
            or unbuild.location_dest_id.usage != 'internal' or not unbuild.location_dest_id.active):
        raise UserError(_('Документ розбирання не відповідає фактичному карантину та захищеній зоні перевірки компонентів.'))
    if any(line.state != 'done' or line.quantity <= 0 or line.owner_id or line.result_package_id
            or line.product_id != unbuild.product_id or line.company_id != unbuild.company_id
            or line.lot_id != unbuild.lot_id or line.location_dest_id != unbuild.location_id
            or (line.move_id.production_id or line.move_id.quality_assignment_check_id.production_id
                or line.move_id.repair_id.quality_c_alert_id.production_case_mo_id) != production
            for line in sources):
        raise UserError(_('Рядки джерела не належать одній фактичній партії утриманих виробів цього MO.'))
    production.sudo().write({'write_date': fields.Datetime.now()})
    production.flush_recordset(['write_date'])
    piece = env.ref('uom.product_uom_unit')
    quantity = unbuild.product_uom_id._compute_quantity(unbuild.product_qty, piece, round=False)
    ids = recovery_plan.get('finished_unit_ids', [])
    identified = requires_finished_ids(production)
    if ((identified and (not ids or quantity != len(ids)))
            or (not identified and (ids or recovery_plan.get('finished_quantity') != quantity))
            or any(isinstance(key, bool) or not isinstance(key, int) or key <= 0 for key in ids)
            or len(ids) != len(set(ids))
            or not recovery_plan.get('components')):
        raise UserError(_('План розбирання потребує точних фізичних виробів та фактичного складу.'))
    finished_units = env['quality.production.unit'].sudo().browse(ids).exists()
    finished_units._lock_stock_identity()
    if (len(finished_units) != len(ids) or any(
            item.state != 'active' or item.product_id != source.product_id
            or item.company_id != source.company_id or item.lot_id != source.lot_id
            or item._current_stock_line() not in sources
            or item._current_stock_line().location_dest_id != unbuild.location_id
            for item in finished_units)):
        raise UserError(_('Обрані фізичні вироби не утримуються в цьому карантині.'))
    original_receipts = env['stock.move.line'].sudo()
    for item in finished_units:
        original_receipts |= item._receipt_line_for(production)
    if not identified:
        original_receipts = production.move_finished_ids.move_line_ids.filtered(lambda line:
            line.state == 'done' and line.quantity > 0 and line.product_id == unbuild.product_id
            and line.lot_id == unbuild.lot_id and line.company_id == unbuild.company_id)
    if (len(original_receipts.move_id) != 1 or any(line.state != 'done'
            or line.move_id.production_id != production or line.product_id != unbuild.product_id
            or line.lot_id != unbuild.lot_id for line in original_receipts)):
        raise UserError(_('Немає однозначного первинного виробничого випуску обраних ID для native unbuild.'))
    native_finished = piece._compute_quantity(quantity, unbuild.product_id.uom_id, round=False)
    before_finished = _stock_quantity(env, unbuild.product_id, unbuild.lot_id, unbuild.location_id)
    if before_finished + 1e-9 < native_finished:
        raise UserError(_('Недостатньо фактичних виробів у карантині. Негативний залишок заборонено.'))
    rows, seen, balances, budgets = [], set(), {}, {}
    for row in recovery_plan['components']:
        original = env['stock.move.line'].browse(row['raw_line_id']).exists()
        if (len(original) != 1 or original.id in seen or original.state != 'done'
                or original not in allowed_raw
                or original.company_id != unbuild.company_id or original.owner_id or original.package_id
                or original.result_package_id or original.location_dest_id != line_production(original).production_location_id):
            raise UserError(_('Компонент не має точного фактичного рядка споживання цього MO.'))
        seen.add(original.id)
        amount = row['quantity']
        if (isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 < amount <= original.quantity_product_uom
                or not isclose(amount / original.product_id.uom_id.rounding,
                               round(amount / original.product_id.uom_id.rounding), rel_tol=0, abs_tol=1e-9)):
            raise UserError(_('Кількість відновлення не відповідає фактичному споживанню та одиниці вимірювання.'))
        parents = env['quality.production.unit'].sudo().browse(row.get('unit_ids', [])).exists()
        parents._lock_stock_identity()
        if original.quality_unit_ids:
            expected = ((current_component_ids(finished_units) & original.quality_unit_ids)
                        if identified else original.quality_unit_ids)
            if (not parents or set(parents.ids) != set(row.get('unit_ids', [])) or set(parents.ids) != set(expected.ids)
                    or parents - original.quality_unit_ids or any(
                        item.state != 'active' or item._current_stock_line() != original for item in parents)
                    or not isclose(piece._compute_quantity(len(parents), original.product_id.uom_id, round=False),
                                   amount, rel_tol=0, abs_tol=1e-9)):
                raise UserError(_('Відновлюються лише підтверджені фізичні компоненти обраних виробів.'))
        elif parents or row.get('unit_ids'):
            raise UserError(_('Не створюйте фізичні відповідності непідтверджених компонентів.'))
        budget_key = (original.move_id.id, original.lot_id.id)
        if budget_key not in budgets:
            consumed = original.move_id.move_line_ids.filtered(lambda line:
                line.state == 'done' and line.lot_id == original.lot_id and line.quantity > 0)
            returned = env['stock.move.line'].sudo().search([
                ('state', '=', 'done'), ('quantity', '>', 0),
                ('move_id.origin_returned_move_id', '=', original.move_id.id),
                ('product_id', '=', original.product_id.id), ('lot_id', '=', original.lot_id.id)])
            budgets[budget_key] = [sum(consumed.mapped('quantity_product_uom')),
                                   sum(returned.mapped('quantity_product_uom')), 0]
        budgets[budget_key][2] += amount
        key = (original.product_id.id, original.lot_id.id)
        if key not in balances:
            balances[key] = [original.product_id, original.lot_id,
                _stock_quantity(env, original.product_id, original.lot_id, unbuild.location_dest_id), 0]
        balances[key][3] += amount
        rows.append((row, original, parents))
    # A virtual production quant is an accounting counterpart, not available
    # component stock. Manufactured components may legitimately have a zero or
    # negative net virtual balance. The ceiling is actual consumed lot lines
    # minus real earlier unbuild returns, serialized by the native MO touch.
    if any(previous + requested > consumed + 1e-9 for consumed, previous, requested in budgets.values()):
        raise UserError(_('Компонент уже відновлено: повторне повернення перевищує фактичне споживання цієї партії.'))
    context = disassembly_context(env)
    preparing = dict(context, **{PREPARING_CONTEXT: True})
    document = unbuild.with_context(preparing)
    finished_move = document._generate_move_from_existing_move(
        original_receipts.move_id, 1, unbuild.location_id, production.production_location_id)
    finished_move.write({'product_uom_qty': piece._compute_quantity(quantity, finished_move.product_uom, round=False)})
    finished_move._action_confirm(merge=False)
    finished_move.move_line_ids.unlink()
    finished_move = finished_move.with_context(context)
    finished_values = [dict(document._prepare_finished_move_line_vals(finished_move),
        quantity=1, product_uom_id=piece.id, quality_unit_ids=[Command.set(item.ids)], picked=True)
        for item in finished_units] if identified else [dict(
            document._prepare_finished_move_line_vals(finished_move),
            quantity=piece._compute_quantity(quantity, finished_move.product_uom, round=False), picked=True)]
    finished_move.write({'move_line_ids': [Command.create(values) for values in finished_values], 'picked': True})
    recovered = env['stock.move'].with_context(context)
    expected = []
    for row, original, parents in rows:
        move = document._generate_move_from_existing_move(
            original.move_id, 1, original.location_dest_id, unbuild.location_dest_id)
        move.write({'product_uom_qty': original.product_id.uom_id._compute_quantity(
            row['quantity'], move.product_uom, round=False)})
        move._action_confirm(merge=False)
        move.move_line_ids.unlink()
        move = move.with_context(context)
        quantities = [(piece._compute_quantity(1, original.product_uom_id, round=False), item)
                      for item in parents] if parents else [(original.product_id.uom_id._compute_quantity(
                          row['quantity'], original.product_uom_id, round=False), parents)]
        move.write({'move_line_ids': [Command.create(dict(
            document._prepare_move_line_vals(move, original, amount),
            quality_unit_ids=[Command.set(item.ids)], picked=True)) for amount, item in quantities], 'picked': True})
        recovered |= move
        expected.append((move, row, original, parents))
    finished_move._action_done()
    recovered._action_done()
    finished_move.move_line_ids.with_context(context).write({
        'produce_line_ids': [Command.set(recovered.move_line_ids.ids)]})
    for line in finished_move.move_line_ids.filtered(lambda item: item.quantity > 0):
        line.quality_unit_ids.sudo().with_context(identity_context(env)).write({
            'state': 'unbuilt', 'terminal_line_id': line.id})
    unbuild.with_context(context).write({'state': 'done'})
    valid = isclose(sum(finished_move.move_line_ids.mapped('quantity_product_uom')),
                    native_finished, rel_tol=0, abs_tol=1e-9)
    valid &= set(finished_move.move_line_ids.quality_unit_ids.ids) == set(ids)
    valid &= all(line.state == 'done' and line.location_id == unbuild.location_id
        and line.location_dest_id == production.production_location_id
        and line.product_id == unbuild.product_id and line.lot_id == unbuild.lot_id
        and not line.owner_id and not line.package_id and not line.result_package_id
        for line in finished_move.move_line_ids)
    for move, row, original, parents in expected:
        valid &= isclose(sum(move.move_line_ids.mapped('quantity_product_uom')),
                         row['quantity'], rel_tol=0, abs_tol=1e-9)
        valid &= set(move.move_line_ids.quality_unit_ids.ids) == set(parents.ids)
        valid &= all(line.state == 'done' and line.location_id == original.location_dest_id
            and line.location_dest_id == unbuild.location_dest_id and line.product_id == original.product_id
            and line.lot_id == original.lot_id and not line.owner_id and not line.package_id
            and not line.result_package_id for line in move.move_line_ids)
    valid &= isclose(before_finished - _stock_quantity(env, unbuild.product_id, unbuild.lot_id,
        unbuild.location_id), native_finished, rel_tol=0, abs_tol=1e-9)
    valid &= all(isclose(_stock_quantity(env, product, lot, unbuild.location_dest_id) - before,
        amount, rel_tol=0, abs_tol=1e-9) for product, lot, before, amount in balances.values())
    if not valid:
        raise UserError(_('Післяконтроль розбирання не підтвердив точні складські рухи.'))
    return unbuild


class DisassemblyUnbuild(models.Model):
    _inherit = 'mrp.unbuild'

    def _check_production_case(self, values=None):
        if not disassembly_internal(self.env):
            return super()._check_production_case(values)


class DisassemblyMove(models.Model):
    _inherit = 'stock.move'

    def _check_disassembly_case(self, values=None):
        if disassembly_internal(self.env):
            return
        values = values or {}
        orders = (self.sudo().unbuild_id | self.sudo().consume_unbuild_id
                  | self.env['mrp.unbuild'].sudo().browse(values.get('unbuild_id'))
                  | self.env['mrp.unbuild'].sudo().browse(values.get('consume_unbuild_id')))
        if has_production_case(orders.mo_id):
            raise UserError(_('Рухи розбирання випадку C виконує лише підтверджене кероване рішення D.'))

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            self._check_disassembly_case(values)
        moves = super().create(vals_list)
        moves._check_disassembly_case()
        return moves

    def write(self, vals):
        self._check_disassembly_case(vals)
        result = super().write(vals)
        self._check_disassembly_case()
        return result

    @timed
    def _action_done(self, cancel_backorder=False):
        self._check_disassembly_case()
        with phase(self.env.cr, "DisassemblyMove.super._action_done"):
            return super()._action_done(cancel_backorder=cancel_backorder)


class DisassemblyMoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _check_unit_allocation(self):
        if not disassembly_internal(self.env):
            return super()._check_unit_allocation()
        if self.env.context.get(PREPARING_CONTEXT):
            return
        piece = self.env.ref('uom.product_uom_unit')
        for line in self.filtered(lambda item: item.quantity > 0):
            units = line.quality_unit_ids
            if not units and not line.product_id.sudo().quality_unit_identity_control:
                continue
            if (len(units) != 1 or units.product_id != line.product_id or units.lot_id != line.lot_id
                    or units.company_id != line.company_id or units.state != 'active'
                    or not isclose(line.product_uom_id._compute_quantity(line.quantity, piece, round=False),
                                   1, rel_tol=0, abs_tol=1e-9)
                    or units._current_stock_line().location_dest_id != line.location_id):
                raise UserError(_('Розбирання не може підмінити кількість, партію або фізичний ID компонента.'))
