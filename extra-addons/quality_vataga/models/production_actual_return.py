"""Actual recovered parts on the native unbuild, not a composition of every output."""
from math import isclose, isfinite

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_round

from .production_disassembly_composition import composition_sources, requires_finished_ids
from .production_disassembly_stock import disassembly_context, disassembly_internal, _stock_quantity
from .production_disassembly_plan import plan_actual_component_recovery
from .production_residual_stock import case_context


class ActualReturnLine(models.Model):
    _name = 'quality.unbuild.return.line'
    _description = 'Фактичне повернення компонента при розбиранні'
    _order = 'id'

    unbuild_id = fields.Many2one('mrp.unbuild', required=True, ondelete='cascade', index=True)
    raw_line_id = fields.Many2one('stock.move.line', required=True, ondelete='restrict',
                                string='Спожитий компонент / партія')
    product_id = fields.Many2one(related='raw_line_id.product_id', string='Компонент')
    lot_id = fields.Many2one(related='raw_line_id.lot_id', string='Партія')
    uom_id = fields.Many2one(related='product_id.uom_id', string='Од. виміру')
    quantity = fields.Float(string='Фактично повертається', digits='Product Unit of Measure')

    def _check_editor(self):
        for row in self:
            order = row.unbuild_id
            order.check_access_rights('write')
            order.check_access_rule('write')
            order.quality_alert_id._quality_disassembly_authority()
            if order.state != 'draft' or not order.quality_actual_return:
                raise UserError(_('Фактичне повернення змінюється лише у чернетці розбирання.'))
            allowed = composition_sources(order.mo_id)[1]
            if row.raw_line_id not in allowed or not isfinite(row.quantity) or row.quantity < 0:
                raise UserError(_('Оберіть фактично спожитий компонент цього виробництва та невід’ємну кількість.'))

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        rows._check_editor()
        return rows

    def write(self, vals):
        self._check_editor()
        if 'unbuild_id' in vals and any(row.unbuild_id.id != vals['unbuild_id'] for row in self):
            raise AccessError(_('Рядок повернення не переноситься до іншого документа.'))
        result = super().write(vals)
        self._check_editor()
        return result

    def unlink(self):
        self._check_editor()
        return super().unlink()


class ActualReturnUnbuild(models.Model):
    _inherit = 'mrp.unbuild'

    quality_actual_return = fields.Boolean(readonly=True, copy=False)
    quality_return_requires_ids = fields.Boolean(compute='_compute_return_requires_ids', compute_sudo=True)
    quality_return_line_ids = fields.One2many('quality.unbuild.return.line', 'unbuild_id',
        string='Компоненти, що повертаються', copy=False)

    @api.depends('mo_id', 'mo_id.quality_unit_identity_enabled', 'mo_id.quality_unit_ids', 'quality_alert_id')
    def _compute_return_requires_ids(self):
        for order in self:
            production = order.mo_id or order.quality_alert_id.production_case_mo_id
            order.quality_return_requires_ids = bool(production and requires_finished_ids(production))

    def _quality_disassembly_selection(self, *, unit_ids=None, quantity=None, lot_id=None):
        production = self.quality_alert_id.production_case_mo_id
        if requires_finished_ids(production):
            return super()._quality_disassembly_selection(unit_ids=unit_ids, quantity=quantity, lot_id=lot_id)
        self.ensure_one()
        case = self.quality_alert_id._quality_disassembly_authority()
        amount = self.product_qty if quantity is None else quantity
        lot = self.lot_id.id if lot_id is None else lot_id
        selected = self.quality_unit_ids.ids if unit_ids is None else unit_ids
        scopes = [row for row in case.production_residual_approval if row['lot_id'] == lot]
        occupied = sum(case.quality_unbuild_ids.filtered(lambda order: order.state != 'cancelled'
            and order.id != self._origin.id and order.lot_id.id == lot).mapped('product_qty'))
        if (selected or not scopes or isinstance(amount, bool) or not isfinite(amount)
                or amount <= 0 or amount != int(amount)
                or amount > sum(row['quantity'] for row in scopes) - occupied + 1e-9):
            raise UserError(_('Оберіть партію та фактичну кількість у межах вільного підтвердженого залишку.'))
        sources = self.env['stock.move.line'].browse([row['id'] for row in scopes]).exists()
        if len(sources.location_dest_id) != 1:
            raise UserError(_('Джерело розбирання має належати одному фактичному карантину.'))
        return case, sources, []

    def _quality_disassembly_prove_live(self, case, source):
        if requires_finished_ids(case.production_case_mo_id):
            return super()._quality_disassembly_prove_live(case, source)
        lot = source[:1].lot_id
        approved = sum(row['quantity'] for row in case.production_residual_approval if row['lot_id'] == lot.id)
        completed = sum(case.quality_unbuild_ids.filtered(lambda order: order.state == 'done' and order.lot_id == lot).mapped('product_qty'))
        expected = self.env.ref('uom.product_uom_unit')._compute_quantity(approved - completed,
            case.product_id.uom_id, round=False)
        available = _stock_quantity(self.with_company(case.company_id).env, case.product_id, lot, source.location_dest_id)
        if not isclose(available, expected, abs_tol=1e-9):
            raise UserError(_('Фактична партія карантину змінилася після погодження.'))

    def _quality_actual_return_defaults(self):
        """Native proportion is a draft suggestion, never physical composition evidence."""
        self.ensure_one()
        from .production_component_replacement import current_component_ids, removed_sources
        stages, raw, _children = composition_sources(self.mo_id)
        removed, removed_ids = removed_sources(raw)
        piece = self.env.ref('uom.product_uom_unit')
        selected = self.quality_unit_ids
        identified = requires_finished_ids(self.mo_id)
        parents = current_component_ids(selected) if identified else raw.quality_unit_ids
        values = []
        for line in raw:
            available = line.quantity_product_uom - removed[line.id]
            if available <= 0:
                continue
            if line.quality_unit_ids:
                quantity = (piece._compute_quantity(len(parents & line.quality_unit_ids - removed_ids),
                            line.product_id.uom_id, round=False) if identified else 0)
            else:
                stage = line.move_id.raw_material_production_id
                stage = stage or self.mo_id
                count = len(stage._quality_scope_units()) if identified else stage.product_uom_id._compute_quantity(stage.qty_produced, piece, round=False)
                quantity = float_round(available * (len(selected) if identified else self.product_qty) / count,
                                       precision_rounding=line.product_id.uom_id.rounding) if count else 0
            values.append(Command.create({'raw_line_id': line.id, 'quantity': quantity}))
        return values

    @api.onchange('quality_unit_ids')
    def _onchange_actual_return_units(self):
        if self.quality_alert_id and not self.quality_alert_id.quality_disassembly_plan and self.quality_unit_ids:
            self.product_qty = len(self.quality_unit_ids)
            self.quality_return_line_ids = [Command.clear()] + self._quality_actual_return_defaults()

    @api.onchange('product_qty')
    def _onchange_actual_return_quantity(self):
        if self.quality_actual_return and not self.quality_return_requires_ids and self.product_qty > 0:
            self.quality_return_line_ids = [Command.clear()] + self._quality_actual_return_defaults()

    def _quality_disassembly_components(self, case, selected):
        if case.quality_disassembly_plan and not self.quality_actual_return:
            return super()._quality_disassembly_components(case, selected)
        # A draft may be saved and corrected before its actual quantities exist.
        if not self.id or not isinstance(self.id, int):
            return {'finished_unit_ids': sorted(selected), 'components': [], 'actual_return': True}
        from .production_component_replacement import current_component_ids, removed_sources
        raw = composition_sources(case.production_case_mo_id)[1]
        removed, removed_ids = removed_sources(raw)
        identified = requires_finished_ids(case.production_case_mo_id)
        parents = (current_component_ids(self.env['quality.production.unit'].sudo().browse(selected))
                   if identified else raw.quality_unit_ids)
        piece = self.env.ref('uom.product_uom_unit')
        sources = [dict(id=line.id, quantity=line.quantity_product_uom - removed[line.id],
            rounding=line.product_id.uom_id.rounding, tracking=line.product_id.tracking,
            identified=bool(line.quality_unit_ids),
            expected_unit_ids=sorted((parents & line.quality_unit_ids - removed_ids).ids),
            unit_quantity=piece._compute_quantity(1, line.product_id.uom_id, round=False)
                if line.quality_unit_ids or line.product_id.tracking == 'serial' else 1) for line in raw]
        requests = [dict(raw_line_id=row.raw_line_id.id, quantity=row.quantity,
            unit_ids=sorted((parents & row.raw_line_id.quality_unit_ids - removed_ids).ids))
            for row in self.quality_return_line_ids]
        try:
            return plan_actual_component_recovery(sources, requests, selected,
                finished_quantity=None if identified else self.product_qty)
        except (ValueError, KeyError, TypeError) as error:
            raise UserError(_('Перевірте фактично повернені кількості, партії та ID у документі розбирання: %s', str(error))) from error

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env) and any('quality_actual_return' in vals for vals in vals_list):
            raise AccessError(_('Режим фактичного повернення визначається сервером.'))
        # The existing managed creator validates the case, selected IDs and source.
        # Let it create the draft without requiring a composition of good outputs.
        commands = [vals.pop('quality_return_line_ids', None) for vals in vals_list]
        orders = super().create(vals_list)
        for order, lines in zip(orders, commands):
            if order.quality_alert_id and not order.quality_alert_id.quality_disassembly_plan:
                order.with_context(disassembly_context(self.env)).write({'quality_actual_return': True})
                order.write({'quality_return_line_ids': lines if lines is not None else order._quality_actual_return_defaults()})
            elif lines:
                raise AccessError(_('Фактичні компоненти задаються лише у новому керованому розбиранні.'))
        return orders

    def write(self, vals):
        if disassembly_internal(self.env):
            return super().write(vals)
        if 'quality_actual_return' in vals:
            raise AccessError(_('Режим фактичного повернення незмінний.'))
        if 'quality_return_line_ids' in vals:
            for order in self:
                order.check_access_rights('write')
                order.check_access_rule('write')
                order.quality_alert_id._quality_disassembly_authority()
                if not order.quality_actual_return or order.state != 'draft':
                    raise UserError(_('Компоненти проведеного документа незмінні.'))
            commands = vals['quality_return_line_ids']
            if any(command[0] not in (Command.CREATE, Command.UPDATE, Command.DELETE, Command.CLEAR)
                   or command[0] == Command.UPDATE and self.env['quality.unbuild.return.line'].browse(command[1]).unbuild_id not in self
                   or command[0] == Command.DELETE and self.env['quality.unbuild.return.line'].browse(command[1]).unbuild_id not in self
                   for command in commands):
                raise AccessError(_('Не можна під’єднати сторонній рядок повернення.'))
            rest = {key: value for key, value in vals.items() if key != 'quality_return_line_ids'}
            # Apply the changed component table before validating a simultaneous
            # change of selected finished IDs. Otherwise old parent quantities
            # incorrectly block the new selection despite a correct onchange.
            with self.env.cr.savepoint():
                super(ActualReturnUnbuild, self.with_context(disassembly_context(self.env))).write(
                    {'quality_return_line_ids': commands})
                return super().write(rest) if rest else True
        return super().write(vals)

    def action_open_quality_disassembly_cancel(self):
        self.ensure_one()
        self.quality_alert_id._quality_disassembly_authority()
        if self.state != 'draft':
            raise UserError(_('Скасувати можна лише чернетку.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'mrp.unbuild', 'res_id': self.id,
                'views': [(self.env.ref('quality_vataga.quality_unbuild_cancel_form').id, 'form')],
                'target': 'new', 'name': _('Скасування розбирання')}


class ReturnToDraft(models.Model):
    _inherit = 'quality.alert'

    @api.depends_context('uid')
    @api.depends('production_route', 'production_current_decision_id', 'production_d_requested_at',
                 'production_residual_operation_ids', 'quality_unbuild_ids.state')
    def _compute_authority(self):
        super()._compute_authority()
        for case in self:
            if (case.production_route == 'ordinary' and case.decision_type == 'unbuild'
                    and case.production_current_decision_id and case.production_d_requested_at
                    and not case.production_residual_operation_ids
                    and self.env.user.has_group('quality.group_quality_manager')
                    and all(order.state in ('draft', 'cancelled') and not order.produce_line_ids
                            and not order.consume_line_ids for order in case.quality_unbuild_ids)):
                case.production_case_can_revoke = True

    def _production_residual_scope(self, *, lock=False):
        scopes = super()._production_residual_scope(lock=lock)
        if self.decision_type == 'unbuild' and not self.quality_disassembly_plan:
            warehouse = self.production_case_mo_id.picking_type_id.warehouse_id
            warehouse._quality_check_disassembly_locations()
            if not warehouse.quality_disassembly_inspection_location_id:
                raise UserError(_('Налаштуйте захищені місця компонентів до підтвердження розбирання.'))
            composition_sources(self.sudo().production_case_mo_id)
            if requires_finished_ids(self.production_case_mo_id) and any(not row.get('unit_stock_proven') for row in scopes):
                raise UserError(_('До підтвердження розбирання потрібні фактичні ID утриманих виробів.'))
        return scopes

    def action_revoke_ordinary_production(self):
        self._authority_lock('coordinator')
        case = self.sudo()
        if case.production_d_requested_at:
            if (case.production_route != 'ordinary' or case.decision_type != 'unbuild'
                    or case.production_residual_operation_ids
                    or any(order.state not in ('draft', 'cancelled') or order.produce_line_ids or order.consume_line_ids
                           for order in case.quality_unbuild_ids)):
                raise UserError(_('Виконані складські операції не повертаються у чернетку.'))
            if not (case.production_assignment_reason or '').strip():
                raise UserError(_('Вкажіть причину повернення на доопрацювання.'))
            for order in case.quality_unbuild_ids.filtered(lambda order: order.state == 'draft'):
                order.with_context(disassembly_context(self.env)).write({
                    'state': 'cancelled', 'quality_cancel_reason': case.production_assignment_reason})
                order.message_post(body=_('Непроведене розбирання скасовано при поверненні рішення на доопрацювання.'))
            case.with_context(case_context(self.env)).write({
                'production_d_requested_at': False, 'production_d_requested_by_id': False})
        return super().action_revoke_ordinary_production()
