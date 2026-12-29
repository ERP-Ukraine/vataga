"""Native Stock operations for the immutable MRB component inspection scope."""
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .component_recall import recall_context, recall_internal
from .production_release_stock import complete_partial_production_release


def picking_action(pickings):
    return {'type': 'ir.actions.act_window', 'res_model': 'stock.picking',
            'view_mode': 'form' if len(pickings) == 1 else 'tree,form',
            'res_id': pickings.id if len(pickings) == 1 else False,
            'domain': [('id', 'in', pickings.ids)]}


class ComponentInspectionStock(models.Model):
    _inherit = 'quality.check'

    @api.model
    def _component_check_quants(self, scope, empty=False):
        expected = {}
        for source in scope['sources']:
            key = source['owner_id'], source['package_id']
            expected[key] = expected.get(key, 0) + source['quantity']
        for (owner, package), quantity in expected.items():
            quants = self.env['stock.quant'].sudo().search([
                ('company_id', '=', scope['company_id']), ('product_id', '=', scope['product_id']),
                ('lot_id', '=', scope['lot_id']), ('location_id', '=', scope['quarantine_id']),
                ('owner_id', '=', owner), ('package_id', '=', package)])
            if (any(quants.mapped('reserved_quantity')) or not isclose(
                    sum(quants.mapped('quantity')), 0 if empty else quantity, abs_tol=1e-9)):
                raise UserError(_('Без індивідуальних ID залишок цієї партії/власника/пакування в карантині '
                                  'має бути фізично однозначним; змішування з іншим утриманням заборонено.'))

    def _component_isolate(self):
        self.ensure_one()
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Ізоляцію виконує користувач складу.'))
        root, scope = self, self.sudo().quality_component_scope or {}
        if (not recall_internal(self.env) or not scope or root.quality_component_hold_id
                or root.quality_component_root_id != root):
            raise UserError(_('Ізоляцію створює лише нове підтверджене виконання MRB.'))
        context = recall_context(self.env)
        root._component_check_quants(scope, empty=True)
        warehouse = self.env['stock.warehouse'].browse(scope['warehouse_id'])
        product = self.env['product.product'].browse(scope['product_id'])
        quarantine = self.env['stock.location'].browse(scope['quarantine_id'])
        if (not quarantine.quality_quarantine or quarantine.usage != 'internal'
                or quarantine.company_id.id != scope['company_id'] or quarantine.warehouse_id != warehouse):
            raise UserError(_('Потрібна захищена локація карантину вихідного складу CAB.'))
        picking = self.env['stock.picking'].with_context(context).create({
            'picking_type_id': warehouse.int_type_id.id, 'company_id': scope['company_id'],
            'location_id': warehouse.lot_stock_id.id, 'location_dest_id': quarantine.id,
            'origin': root.quality_component_alert_id.display_name})
        for source in scope['sources']:
            location = self.env['stock.location'].browse(source['location_id'])
            lot = self.env['stock.lot'].browse(scope['lot_id'])
            package = self.env['stock.quant.package'].browse(source['package_id'])
            owner = self.env['res.partner'].browse(source['owner_id'])
            move = self.env['stock.move'].with_context(context).create({
                'name': picking.origin, 'origin': picking.origin, 'picking_id': picking.id,
                'picking_type_id': warehouse.int_type_id.id, 'company_id': scope['company_id'],
                'product_id': product.id, 'product_uom': product.uom_id.id,
                'product_uom_qty': source['quantity'], 'location_id': location.id,
                'location_dest_id': quarantine.id, 'quality_component_check_id': root.id})
            move._action_confirm(merge=False)
            if move.move_line_ids:
                raise UserError(_('Нативний рух вже має непідтверджений автоматичний підбір.'))
            quantities = self.env['stock.quant']._get_reserve_quantity(
                product, location, source['quantity'], uom_id=product.uom_id,
                lot_id=lot, package_id=package, owner_id=owner, strict=True)
            if not isclose(sum(quantity for _quant, quantity in quantities), source['quantity'], abs_tol=1e-9):
                raise UserError(_('Вільна кількість компонента вже змінилася. Резерв не знімається.'))
            for quant, quantity in quantities:
                values = move._prepare_move_line_vals(quantity=quantity, reserved_quant=quant)
                values.update(lot_id=lot.id, owner_id=owner.id, package_id=package.id,
                              result_package_id=package.id, picked=True)
                self.env['stock.move.line'].with_context(context).create(values)
            move.picked = True
        picking.with_context(cancel_backorder=True)._action_done()
        root.sudo().with_context(context).write({'quality_component_hold_id': picking.id})
        root._component_prove_isolation()
        return picking

    def _component_prove_isolation(self):
        self.ensure_one()
        scope = self.sudo().quality_component_scope or {}
        picking = self.quality_component_hold_id
        moves = picking.move_ids
        if (not scope or not picking or picking.state != 'done' or not moves
                or any(move.state != 'done' or move.quality_component_check_id != self
                       or move.company_id.id != scope['company_id'] or move.product_id.id != scope['product_id']
                       or move.location_dest_id.id != scope['quarantine_id'] for move in moves)):
            raise UserError(_('Немає проведеного нативного доказу ізоляції компонентів.'))
        expected = {}
        actual = {}
        for row in scope['sources']:
            key = row['location_id'], row['owner_id'], row['package_id']
            expected[key] = expected.get(key, 0) + row['quantity']
        lines = moves.move_line_ids.filtered(lambda line: line.quantity > 0)
        for line in lines:
            if (line.state != 'done' or line.product_id.id != scope['product_id']
                    or line.company_id.id != scope['company_id'] or line.lot_id.id != scope['lot_id']
                    or line.location_dest_id.id != scope['quarantine_id']
                    or line.result_package_id != line.package_id):
                raise UserError(_('Нативна ізоляція підмінила кількість, партію, компанію або призначення.'))
            key = line.location_id.id, line.owner_id.id, line.package_id.id
            actual[key] = actual.get(key, 0) + line.quantity_product_uom
        if set(actual) != set(expected) or any(not isclose(actual[key], expected[key], abs_tol=1e-9) for key in expected):
            raise UserError(_('Проведені рядки не відповідають погодженим джерелам компонентів.'))
        self._component_check_quants(scope)
        return moves, lines

    def action_release_component_control(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if (not self.env.user.has_group('stock.group_stock_user')
                or not self.env.user.has_group('quality.group_quality_user')):
            raise AccessError(_('Приймання після контролю потребує чинних прав ВТК та складу.'))
        root = self.quality_component_root_id
        if not root or root != self:
            raise UserError(_('Відкрийте основну перевірку ізольованих компонентів.'))
        root.sudo().with_context(recall_context(self.env)).write({'write_date': fields.Datetime.now()})
        root.flush_recordset(['write_date'])
        root.invalidate_recordset()
        if root.quality_component_release_ids:
            return picking_action(root.quality_component_release_ids)
        moves, lines = root._component_prove_isolation()
        scope = root.sudo().quality_component_scope
        checks = root._component_checks()
        if (len(checks) != len(scope['point_ids']) or sorted(checks.point_id.ids) != scope['point_ids']
                or any(check.quality_state != 'pass' or not check.measurement_matrix_required
                       or check.automatic_sample_count != scope['quantity']
                       or len(check.sample_ids) != scope['quantity']
                       or any(not row.is_complete or row.sample_result != 'pass' for row in check.sample_ids)
                       for check in checks)):
            raise UserError(_('Без підтвердженої фізичної ідентичності потрібен PASS усіх зразків '
                              'усіх обов’язкових QC. Неперевірене та змішаний результат утримуються.'))
        checks._validate_measurement_sample_structure()
        checks._validate_measurement_can_pass()
        context = recall_context(self.env)
        warehouse = self.env['stock.warehouse'].browse(scope['warehouse_id'])
        with self.env.cr.savepoint():
            releases = self.env['stock.move'].with_context(context).create([{
                'name': self.display_name, 'origin': self.quality_component_alert_id.display_name,
                'company_id': scope['company_id'], 'product_id': scope['product_id'],
                'product_uom': self.env.ref('uom.product_uom_unit').id, 'product_uom_qty': move.quantity,
                'picking_type_id': warehouse.int_type_id.id, 'location_id': scope['quarantine_id'],
                'location_dest_id': warehouse.lot_stock_id.id, 'quality_held_move_id': move.id} for move in moves])
            pickings = complete_partial_production_release(releases, {
                line.id: line.quantity_product_uom for line in lines})
            released = releases.move_line_ids.filtered(lambda line: line.quantity > 0)
            expected, actual = {}, {}
            for line in lines:
                key = line.owner_id.id, line.result_package_id.id
                expected[key] = expected.get(key, 0) + line.quantity_product_uom
            for line in released:
                key = line.owner_id.id, line.package_id.id
                actual[key] = actual.get(key, 0) + line.quantity_product_uom
            if (any(line.state != 'done' or line.product_id.id != scope['product_id']
                    or line.company_id.id != scope['company_id'] or line.lot_id.id != scope['lot_id']
                    or line.location_id.id != scope['quarantine_id']
                    or line.location_dest_id != warehouse.lot_stock_id
                    or line.result_package_id != line.package_id for line in released)
                    or not isclose(sum(released.mapped('quantity_product_uom')), scope['quantity'], abs_tol=1e-9)
                    or set(actual) != set(expected)
                    or any(not isclose(actual[key], expected[key], abs_tol=1e-9) for key in expected)):
                raise UserError(_('Штатний випуск не відповідає повністю перевіреним компонентам.'))
            root.sudo().with_context(context).write({'quality_component_release_ids': [Command.set(pickings.ids)]})
            root.message_post(body=_('Компоненти прийняті після повного PASS; початкове виробництво та його QC не змінені.'))
            return picking_action(pickings)


class ComponentIsolationMove(models.Model):
    _inherit = 'stock.move'

    quality_component_check_id = fields.Many2one('quality.check', readonly=True, copy=False,
                                                ondelete='restrict', check_company=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not recall_internal(self.env):
            if (any(vals.get('quality_component_check_id') for vals in vals_list)
                    or self.default_get(['quality_component_check_id']).get('quality_component_check_id')):
                raise AccessError(_('Рух компонентного розслідування створює лише виконання MRB.'))
            vals_list = [dict(vals, quality_component_check_id=False) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_component_check_id' in vals and any(
                move.quality_component_check_id.id != (vals['quality_component_check_id'] or False) for move in self):
            raise AccessError(_('Джерело компонентного контролю незмінне.'))
        return super().write(vals)

    def _should_assign_at_confirm(self):
        return not self.quality_component_check_id and super()._should_assign_at_confirm()

    def _action_assign(self, force_qty=False):
        return super(ComponentIsolationMove, self.filtered(lambda move: not move.quality_component_check_id))._action_assign(force_qty=force_qty)

    @timed
    def _action_done(self, cancel_backorder=False):
        if self.filtered('quality_component_check_id') and not recall_internal(self.env):
            raise UserError(_('Проведення ізоляції компонентів дозволено лише погодженому виконанню MRB.'))
        with phase(self.env.cr, "ComponentIsolationMove.super._action_done"):
            return super()._action_done(cancel_backorder=cancel_backorder)
