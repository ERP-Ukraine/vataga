"""Explicit one-to-one processing of the SAME physical parts in a later MO.

Native MRP consumes and produces the same SKU/lot. The original unit and its
first production/release remain immutable; only posted movement proofs advance.
"""
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_unit_identity import identity_context
from .production_unit_stock import unit_allocation_context, prove_unit_quarantine


CONTINUATION_CONTEXT = 'quality_vataga_unit_continuation'
CONTINUATION_OPERATION = object()


def continuation_context(env):
    return dict(env.context, **{CONTINUATION_CONTEXT: CONTINUATION_OPERATION})


class PhysicalResidualSource(models.Model):
    _inherit = 'stock.move'

    def _quality_verify_residual_source(self, source, scope):
        self.ensure_one()
        if source.move_id != self or not self.production_id:
            raise UserError(_('Немає підтвердженого виробничого джерела залишку.'))
        return self.production_id._quality_verify_residual_units(source, scope)


class ContinuationFamilyMove(models.Model):
    _inherit = 'stock.move'

    def _check_continuation_family_units(self, units):
        self.ensure_one()
        production = self.sudo().raw_material_production_id
        if not production.quality_unit_continuation or not production.backorder_sequence:
            return
        group = production.procurement_group_id
        if not group:
            raise UserError(_('Немає підтвердженого сімейства дозамовлення фізичних виробів.'))
        used = units.sudo().movement_line_ids.filtered(lambda line: line.state == 'done' and line.quantity > 0
            and line.move_id.raw_material_production_id != production
            and line.move_id.raw_material_production_id.quality_unit_continuation
            and line.move_id.raw_material_production_id.backorder_sequence
            and line.move_id.raw_material_production_id.procurement_group_id == group
            and line.move_id.raw_material_production_id.product_id == production.product_id)
        if used:
            raise UserError(_('Цей фізичний ID уже оброблено в іншій частині цього дозамовлення. Відскануйте інший виріб.'))

    def select_physical_unit(self, code, operation='pick'):
        self.ensure_one()
        # Keep native unreserve available for an invalid pre-upgrade draft.
        # Posting is independently guarded on the actual move lines below.
        if (operation in ('reserve', 'pick') and isinstance(code, str)
                and self.env.user.has_group('stock.group_stock_user')
                and self.sudo().raw_material_production_id.quality_unit_continuation):
            self.check_access_rights('write')
            self.check_access_rule('write')
            units = self.env['quality.production.unit'].sudo().search([
                ('code', '=', code.strip()), ('company_id', '=', self.company_id.id)], limit=1)
            self._check_continuation_family_units(units)
        return super().select_physical_unit(code, operation=operation)


class ContinuationFamilyLine(models.Model):
    _inherit = 'stock.move.line'

    def _check_unit_allocation(self):
        result = super()._check_unit_allocation()
        for line in self.filtered(lambda item: item.quantity > 0 and item.quality_unit_ids):
            line.move_id._check_continuation_family_units(line.quality_unit_ids)
        return result


class ContinuationProcurementGroup(models.Model):
    _inherit = 'procurement.group'

    @api.ondelete(at_uninstall=False)
    def _keep_physical_continuation_family(self):
        if self.env['mrp.production'].sudo().search_count([
                ('procurement_group_id', 'in', self.ids), ('quality_unit_continuation', '=', True)], limit=1):
            raise UserError(_('Не можна видаляти складську групу з історією продовження фізичних виробів.'))


class ProductionUnitContinuation(models.Model):
    _inherit = 'mrp.production'

    quality_unit_continuation = fields.Boolean(string='Продовження тих самих виробів', readonly=True, copy=True)
    quality_continued_unit_ids = fields.Many2many('quality.production.unit', 'quality_mo_continued_unit_rel',
        'production_id', 'unit_id', string='Передані фізичні вироби', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        internal = self.env.context.get(CONTINUATION_CONTEXT) is CONTINUATION_OPERATION
        return super().create([dict(vals, quality_unit_continuation=bool(vals.get('quality_unit_continuation'))
                                   if internal else False,
                                   quality_continued_unit_ids=[Command.clear()]) for vals in vals_list])

    def write(self, vals):
        if {'quality_unit_continuation', 'quality_continued_unit_ids'} & vals.keys() and (
                self.env.context.get(CONTINUATION_CONTEXT) is not CONTINUATION_OPERATION):
            raise AccessError(_('Передачу фізичних виробів фіксує лише підтверджений процес продовження.'))
        if self.env.context.get(CONTINUATION_CONTEXT) is not CONTINUATION_OPERATION:
            for production in self.filtered('quality_unit_continuation'):
                if (('procurement_group_id' in vals and production.procurement_group_id.id != (vals['procurement_group_id'] or False))
                        or ('backorder_sequence' in vals and production.backorder_sequence != vals['backorder_sequence'])):
                    raise UserError(_('Сімейство дозамовлення фізичних виробів змінює лише штатний поділ MO.'))
        if 'lot_producing_id' in vals and any(mo.quality_unit_continuation and mo.state == 'done'
                and mo.lot_producing_id.id != (vals['lot_producing_id'] or False) for mo in self):
            raise UserError(_('Партію фактично переданих фізичних виробів після проведення не змінюють.'))
        return super().write(vals)

    def _quality_scope_units(self):
        return super()._quality_scope_units() | self.quality_continued_unit_ids

    @api.onchange('product_id', 'move_raw_ids')
    def _onchange_product_id(self):
        for production in self:
            original = production._origin
            moves = production.move_raw_ids
            # Native MRP removes self-SKU inputs from the form. Only the
            # already persisted, explicitly prepared continuation is exempt.
            # Client flags or newly substituted lines cannot enable this.
            if (original.quality_unit_continuation and production.quality_unit_identity_enabled
                    and production.product_id == original.product_id and len(moves) == 1
                    and moves.product_id == production.product_id
                    and moves._origin == original.move_raw_ids):
                continue
            warning = super(ProductionUnitContinuation, production)._onchange_product_id()
            if warning:
                return warning

    def _quality_held_unit_proof(self, source):
        self.ensure_one()
        empty = {'unit_stock_proven': False, 'held_unit_ids': []}
        if not self.quality_unit_identity_enabled or source.move_id.production_id != self:
            return empty
        proof = prove_unit_quarantine(self.env, source)
        target = self.env['quality.production.unit'].sudo().browse(proof['held_unit_ids'])
        return empty if target - self.sudo()._quality_scope_units() else proof

    def _quality_annotate_unit_sources(self, sources):
        if not self.quality_unit_identity_enabled:
            return
        for values in sources:
            line = self.env['stock.move.line'].sudo().browse(values['id'])
            values.update(self._quality_held_unit_proof(line))

    def _quality_disposition_facts(self):
        receipts, checks, sources, facts = super()._quality_disposition_facts()
        self._quality_annotate_unit_sources(sources)
        return receipts, checks, sources, facts

    def _quality_disposition_options(self, receipts, checks, sources, facts):
        result = super()._quality_disposition_options(receipts, checks, sources, facts)
        # Initial source tags have now been fixed by the existing unit planner.
        self._quality_annotate_unit_sources(sources)
        if self.quality_unit_identity_enabled:
            result['require_stock_unit_proof'] = True
        return result

    def _quality_verify_residual_units(self, source, scope):
        self.ensure_one()
        proof = self._quality_held_unit_proof(source)
        disposition = self.quality_disposition_ids
        bad = {key for lot in (disposition.snapshot or {}).get('plan', {}).get('lots', [])
               if lot['lot_id'] == source.lot_id.id for key in lot.get('bad_unit_ids', [])}
        if (len(disposition) != 1 or not proof['unit_stock_proven']
                or proof['held_unit_ids'] != scope.get('held_unit_ids')
                or set(proof['held_unit_ids']) != bad or len(bad) != scope['quantity']):
            raise UserError(_('Залишок не має повного фізичного покриття та фактичного кількісного доказу.'))
        return True

    def action_prepare_unit_continuation(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Передачу виробів готує працівник складу з доступом до MO.'))
        self.write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        if self.quality_unit_continuation:
            return True
        if (not self.quality_unit_identity_enabled or self.state != 'confirmed' or self.qty_producing
                or self.move_raw_ids or self._quality_scope_units()
                or not self._quality_required_points(self._quality_matrix_checks())
                or self.move_finished_ids.filtered(lambda move: move.product_id != self.product_id)):
            raise UserError(_('Потрібне нове підтверджене MO фізичних виробів на складі CAB без компонентів і фактичної кількості, з обов’язковим планом ВТК.'))
        self.with_context(continuation_context(self.env)).write({'quality_unit_continuation': True})
        values = self._get_move_raw_values(self.product_id, self.product_qty, self.product_uom_id)
        move = self.env['stock.move'].create(values)
        move._action_confirm(merge=False)
        # Complete native WO linkage before physical selection freezes the
        # move's stock/production bindings. Later web_save must be idempotent.
        self._link_workorders_and_moves()
        self.message_post(body=_('Продовження тих самих фізичних виробів: потрібен явний підбір ID і збереження партії. Нові ID не створюються.'))
        return True

    def _continuation_inputs(self):
        self.ensure_one()
        if not self.quality_unit_continuation:
            return self.env['stock.move.line']
        moves = self.move_raw_ids.filtered(lambda move: move.state != 'cancel' and move.product_uom_qty > 0)
        lines = moves.move_line_ids.filtered(lambda line: line.picked and line.quantity > 0)
        unit = self.env.ref('uom.product_uom_unit')
        quantity = self.product_uom_id._compute_quantity(self.qty_producing, unit, round=False)
        if (not self.quality_unit_identity_enabled or len(moves) != 1 or moves.product_id != self.product_id
                or not quantity or quantity != int(quantity) or len(lines) != quantity
                or len(lines.quality_unit_ids) != quantity or lines.lot_id != self.lot_producing_id
                or len(lines.lot_id) != 1 or self.move_finished_ids.filtered(
                    lambda move: move.product_id != self.product_id)):
            raise UserError(_('Продовження потребує рівно одного відібраного ID на кожен фактичний виріб тієї самої номенклатури та партії.'))
        lines._check_unit_allocation()
        if self.product_tracking == 'serial' and quantity != 1:
            raise UserError(_('Одна серія продовження відповідає одному фізичному виробу.'))
        return lines

    @timed
    def _check_sn_uniqueness(self):
        if self.quality_unit_continuation and self.product_tracking == 'serial':
            # A narrowly proven 1:1 continuation is not manufacture of a second
            # serial. No other products/byproducts or unscanned inputs exist.
            self._continuation_inputs()
            return
        with phase(self.env.cr, "ProductionUnitContinuation.super._check_sn_uniqueness"):
            return super()._check_sn_uniqueness()

    def _split_productions(self, amounts=False, cancel_remaining_qty=False, set_consumed_qty=False):
        result = super(ProductionUnitContinuation, self.with_context(continuation_context(self.env)))._split_productions(
            amounts=amounts, cancel_remaining_qty=cancel_remaining_qty, set_consumed_qty=set_consumed_qty)
        return self.browse(result.ids)

    @timed
    def _post_inventory(self, cancel_backorder=False):
        selected = {}
        for production in self.filtered(lambda mo: mo.quality_unit_identity_enabled and not mo.quality_unit_continuation):
            if production.move_raw_ids.filtered(lambda move: move.product_id == production.product_id
                                                and move.state != 'cancel' and move.product_uom_qty > 0):
                raise UserError(_('Ті самі фізичні вироби потребують явного режиму продовження, без створення нових ID.'))
        for production in self.filtered('quality_unit_continuation'):
            lines = production._continuation_inputs()
            lines.quality_unit_ids._lock_stock_identity()
            selected[production.id] = (lines, lines.quality_unit_ids)
        with phase(self.env.cr, "ProductionUnitContinuation.super._post_inventory"):
            result = super()._post_inventory(cancel_backorder=cancel_backorder)
        piece = self.env.ref('uom.product_uom_unit')
        for production in self.filtered('quality_unit_continuation'):
            consumed, units = selected[production.id]
            receipt = production.move_finished_ids.filtered(lambda move: move.state == 'done'
                and move.product_id == production.product_id).move_line_ids.filtered(lambda line: line.quantity > 0)
            if (len(receipt) != 1 or receipt.lot_id != units.lot_id or not receipt.location_dest_id.quality_quarantine
                    or receipt.company_id != production.company_id or receipt.owner_id or receipt.result_package_id
                    or set(receipt.consume_line_ids.ids) != set(consumed.ids) or any(line.state != 'done' for line in consumed)
                    or set(units.current_line_id.ids) != set(consumed.ids) or any(unit.state != 'active' for unit in units)
                    or not isclose(receipt.product_uom_id._compute_quantity(receipt.quantity, piece, round=False),
                                   len(units), abs_tol=1e-9)):
                raise UserError(_('Фактичне продовження не зберегло фізичні ID та нативний баланс споживання/випуску.'))
            receipt.sudo().with_context(unit_allocation_context(self.env, quarantine=True)).write({
                'quality_unit_ids': [Command.set(units.ids)]})
            units.sudo().with_context(identity_context(self.env)).write({'current_line_id': receipt.id})
            production.sudo().with_context(continuation_context(self.env)).write({
                'quality_continued_unit_ids': [Command.set(units.ids)]})
            production.message_post(body=_('Ті самі фізичні ID передано фактичним споживанням у наступне MO; первинні етикетки та QC збережено.'))
        return result
