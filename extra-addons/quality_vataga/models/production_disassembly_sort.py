"""Native QC matrices and Stock sorting of proven recovered physical parts."""
from collections import defaultdict
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_disassembly_stock import disassembly_context, disassembly_internal, _stock_quantity
from .production_unit_stock import prove_unit_quarantine
from .production_release_plan import plan_production_release


SORT_ORDER_FIELDS = {'quality_sort_scope', 'quality_sort_picking_id'}
SORT_CHECK_FIELDS = {'quality_d_unbuild_id', 'quality_d_unit_ids', 'quality_d_source_line_ids'}


class DisassemblyComponentInspection(models.Model):
    _inherit = 'mrp.unbuild'

    quality_sort_inspector_id = fields.Many2one('res.users', string='Інспектор компонентів', copy=False)
    quality_sort_check_ids = fields.One2many('quality.check', 'quality_d_unbuild_id',
        string='Перевірки компонентів', readonly=True, groups='quality.group_quality_user')
    quality_sort_scope = fields.Json(readonly=True, copy=False)
    quality_sort_picking_id = fields.Many2one('stock.picking', string='Сортування компонентів',
        readonly=True, copy=False, check_company=True, ondelete='restrict')

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env):
            names = SORT_ORDER_FIELDS | {'quality_sort_inspector_id', 'quality_sort_check_ids'}
            defaults = self.default_get(list(names))
            if any(any(dict(defaults, **vals).get(key) for key in names) for vals in vals_list):
                raise AccessError(_('Інспектор і докази сортування призначаються після підтвердженої розбірки.'))
        return super().create(vals_list)

    def write(self, vals):
        if not disassembly_internal(self.env):
            if (SORT_ORDER_FIELDS | {'quality_sort_check_ids'}) & vals.keys():
                raise AccessError(_('Докази контролю та складський документ сортування незмінні.'))
            if 'quality_sort_inspector_id' in vals:
                if set(vals) != {'quality_sort_inspector_id'}:
                    raise UserError(_('Призначайте інспектора окремою дією після розбирання.'))
                for order in self:
                    order._quality_sort_coordinator()
                    if order.quality_sort_scope or order.state != 'done':
                        raise UserError(_('Інспектор призначається завершеній розбірці до створення QC.'))
                    inspector = self.env['res.users'].browse(vals['quality_sort_inspector_id'])
                    order._quality_sort_check_inspector(inspector)
                return super(DisassemblyComponentInspection, self.with_context(disassembly_context(self.env))).write(vals)
        return super().write(vals)

    def _quality_sort_coordinator(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.quality_alert_id or not self.env.user.has_group('quality.group_quality_manager'):
            raise AccessError(_('Контроль відновлених компонентів призначає координатор Quality Manager.'))
        self.mo_id.sudo().write({'write_date': fields.Datetime.now()})
        self.mo_id.flush_recordset(['write_date'])
        self.invalidate_recordset()

    def _quality_sort_check_inspector(self, inspector):
        if (not inspector or not inspector.active or inspector.share
                or not inspector.has_group('quality.group_quality_user')
                or self.company_id not in inspector.company_ids):
            raise UserError(_('Призначте активного інспектора ВТК цієї компанії.'))

    def _quality_sort_sources(self, *, held=True):
        self.ensure_one()
        if not self.quality_alert_id or self.state != 'done' or not self.quality_recovery_plan:
            raise UserError(_('Потрібне проведене кероване розбирання з точним складом.'))
        warehouse = self.mo_id.picking_type_id.warehouse_id
        warehouse._quality_check_disassembly_locations()
        if self.location_dest_id != warehouse.quality_disassembly_inspection_location_id:
            raise UserError(_('Відновлення не належить захищеній зоні перевірки D.'))
        lines = self.produce_line_ids.filtered(lambda move: move.product_id != self.product_id).move_line_ids.filtered(
            lambda line: line.quantity > 0)
        expected = {key for row in self.quality_recovery_plan['components'] for key in row['unit_ids']}
        units = lines.quality_unit_ids
        piece = self.env.ref('uom.product_uom_unit')
        amounts = defaultdict(float)
        actual = defaultdict(float)
        for row in self.quality_recovery_plan['components']:
            original = self.env['stock.move.line'].browse(row['raw_line_id'])
            amounts[original.move_id.id, original.product_id.id, original.lot_id.id] += row['quantity']
        for line in lines:
            actual[line.move_id.origin_returned_move_id.id, line.product_id.id, line.lot_id.id] += line.quantity_product_uom
        if (not lines or set(units.ids) != expected or set(amounts) != set(actual)
                or any(not isclose(actual[key], quantity, abs_tol=1e-9) for key, quantity in amounts.items())
                or any(line.state != 'done' or line.company_id != self.company_id
                    or line.owner_id or line.package_id or line.result_package_id
                    or line.location_dest_id != self.location_dest_id
                    or (line.quality_unit_ids and (len(line.quality_unit_ids) != 1
                        or line.product_id != line.quality_unit_ids.product_id or line.lot_id != line.quality_unit_ids.lot_id
                        or not isclose(line.product_uom_id._compute_quantity(line.quantity, piece, round=False), 1, abs_tol=1e-9)
                        or held and (line.quality_unit_ids.state != 'active'
                            or line.quality_unit_ids._current_stock_line() != line))) for line in lines)):
            raise UserError(_('Компоненти не мають повного незмінного доказу фізичного відновлення.'))
        if held:
            required = defaultdict(float)
            for line in lines:
                required[line.product_id.id, line.lot_id.id] += line.quantity_product_uom
                if line.quality_unit_ids:
                    proof = prove_unit_quarantine(self.env, line)
                    if not proof['unit_stock_proven'] or set(proof['held_unit_ids']) != set(line.quality_unit_ids.ids):
                        raise UserError(_('Карантин компонентів не має повного фізичного покриття фактичного залишку.'))
            for (product_id, lot_id), quantity in required.items():
                if _stock_quantity(self.with_company(self.company_id).env,
                        self.env['product.product'].browse(product_id), self.env['stock.lot'].browse(lot_id),
                        self.location_dest_id) + 1e-9 < quantity:
                    raise UserError(_('Фактичний залишок компонента змінився до сортування.'))
        return lines

    def action_prepare_disassembly_component_checks(self):
        with self.env.cr.savepoint():
            return self._quality_prepare_disassembly_component_checks()

    def _quality_prepare_disassembly_component_checks(self):
        self._quality_sort_coordinator()
        if self.quality_sort_scope:
            return self._quality_sort_checks_action()
        self._quality_sort_check_inspector(self.quality_sort_inspector_id)
        lines = self.sudo()._quality_sort_sources()
        grouped = defaultdict(list)
        for line in lines:
            unit = line.quality_unit_ids
            if unit:
                grouped[unit.production_id.id, unit.product_id.id, unit.lot_id.id, 0].append(unit.id)
            else:
                grouped[self.mo_id.id, line.product_id.id, line.lot_id.id, line.id] = []
        context = disassembly_context(self.with_company(self.company_id).env)
        checks = self.env['quality.check']
        groups = []
        for (production_id, product_id, lot_id, source_id), ids in sorted(grouped.items()):
            product = self.env['product.product'].browse(product_id)
            points = self.quality_alert_id._component_points(product, self.mo_id.picking_type_id.warehouse_id,
                                                           required=not self.quality_actual_return)
            current = self.env['quality.check'].with_context(context).create([
                {'production_id': production_id, 'product_id': product_id, 'lot_id': lot_id,
                 'company_id': self.company_id.id, 'point_id': point.id, 'team_id': point.team_id.id,
                 'test_type_id': point.test_type_id.id, 'user_id': self.quality_sort_inspector_id.id,
                 'workorder_id': False, 'quality_state': 'none', 'quality_d_unbuild_id': self.id,
                 'quality_d_source_line_ids': [Command.set([source_id] if source_id else [])],
                 'quality_d_unit_ids': [Command.set(sorted(ids))]} for point in points.sorted('id')])
            checks |= current
            groups.append({'production_id': production_id, 'product_id': product_id, 'lot_id': lot_id,
                'unit_ids': sorted(ids), 'source_line_ids': [source_id] if source_id else [],
                'point_ids': sorted(points.ids), 'check_ids': sorted(current.ids)})
        self.with_context(context).write({'quality_sort_scope': {'groups': groups,
            'inspector_id': self.quality_sort_inspector_id.id, 'source_line_ids': sorted(lines.ids)}})
        for check in checks.with_user(self.quality_sort_inspector_id).with_context(allowed_company_ids=self.company_id.ids):
            check.check_access_rights('read')
            check.check_access_rights('write')
            check.check_access_rule('read')
            check.check_access_rule('write')
        self.with_context(context).message_post(author_id=self.env.user.partner_id.id,
            body=_('Призначено поштучний контроль відновлених компонентів. Початкові результати MO збережено.'))
        return self._quality_sort_checks_action()

    def _quality_sort_checks_action(self):
        self.check_access_rights('read')
        self.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.check', 'view_mode': 'tree,form',
                'name': _('Перевірки компонентів після розбирання'),
                'domain': [('quality_d_unbuild_id', '=', self.id)]}

    def action_sort_disassembly_components(self):
        with self.env.cr.savepoint():
            return self._quality_sort_disassembly_components()

    def _quality_sort_disassembly_components(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.quality_alert_id._quality_disassembly_authority()
        self.invalidate_recordset()
        if self.quality_sort_picking_id:
            return self._quality_sort_picking_action()
        scope = self.sudo().quality_sort_scope or {}
        self._quality_sort_check_inspector(self.sudo().quality_sort_inspector_id)
        lines = self.sudo()._quality_sort_sources()
        if sorted(lines.ids) != scope.get('source_line_ids'):
            raise UserError(_('Немає незмінного призначення контролю всіх відновлених компонентів.'))
        checks = self.sudo().quality_sort_check_ids
        if sorted(checks.ids) != sorted(key for group in scope['groups'] for key in group['check_ids']):
            raise UserError(_('Змінився склад обов’язкових перевірок компонентів.'))
        results = {}
        raw_results = {}
        for group in scope['groups']:
            current = checks.browse(group['check_ids'])
            if group.get('source_line_ids'):
                group_lines = lines.filtered(lambda line: line.id in group['source_line_ids'])
                if (len(group_lines) != 1 or group_lines.quality_unit_ids
                        or sorted(current.point_id.ids) != group['point_ids'] or len(current) != len(group['point_ids'])
                        or any(check.quality_state not in ('pass', 'fail') or not check.measurement_matrix_required
                            or check.user_id.id != scope['inspector_id'] or check.production_id.id != group['production_id']
                            or check.product_id.id != group['product_id'] or check.lot_id.id != group['lot_id']
                            or check.company_id != self.company_id or check.quality_d_unit_ids
                            or check.quality_d_source_line_ids != group_lines or not check.equipment_selection_complete
                            or len(check.sample_ids) != check.automatic_sample_count or not check.automatic_sample_count
                            or any(not row.is_complete or row.sample_result not in ('pass', 'fail') for row in check.sample_ids)
                            for check in current)):
                    raise UserError(_('Завершіть усі обов’язкові QC фактично відновленого матеріалу.'))
                current._validate_measurement_sample_structure()
                current.filtered(lambda check: check.quality_state == 'pass')._validate_measurement_can_pass()
                count = current[0].automatic_sample_count
                facts = [dict(id=check.id, point_id=check.point_id.id, lot_id=check.lot_id.id,
                    state=check.quality_state, automatic_count=check.automatic_sample_count,
                    structure_valid=True, equipment_complete=True,
                    samples=[dict(id=row.id, result=row.sample_result, complete=row.is_complete)
                        for row in check.sample_ids]) for check in current]
                # Existing B1: one matrix may prove a quantity split; several
                # partial failing matrices never identify units by row ordinal.
                plan = plan_production_release([dict(id=group_lines.id, lot_id=group_lines.lot_id.id,
                    quantity=count, exclusive=True, partial_representable=True)], facts,
                    group['point_ids'], group_lines.product_id.tracking)
                if not plan['ready'] or plan['unidentified'] or plan['good'] + plan['bad'] != count or plan['reasons']:
                    raise UserError(_('QC не доводять однозначний розподіл матеріалу. Кілька частково невдалих матриць без фізичних ID залишаються в карантині.'))
                portions = {result: group_lines.quantity * plan[key] / count
                    for result, key in [('pass', 'good'), ('fail', 'bad')] if plan[key]}
                if any(not isclose(amount / group_lines.product_uom_id.rounding,
                        round(amount / group_lines.product_uom_id.rounding), abs_tol=1e-9) for amount in portions.values()):
                    raise UserError(_('Розподіл не можна точно подати в одиниці фактичного матеріалу.'))
                raw_results[group_lines.id] = portions
                continue
            if (sorted(current.point_id.ids) != group['point_ids'] or len(current) != len(group['point_ids'])
                    or any(check.quality_state not in ('pass', 'fail') or not check.measurement_matrix_required
                        or check.user_id.id != scope['inspector_id'] or check.production_id.id != group['production_id']
                        or check.product_id.id != group['product_id'] or check.lot_id.id != group['lot_id']
                        or check.company_id != self.company_id or not check.equipment_selection_complete
                        or sorted(check.quality_d_unit_ids.ids) != group['unit_ids']
                        or check.automatic_sample_count != len(group['unit_ids'])
                        or len(check.sample_ids) != len(group['unit_ids'])
                        or sorted(check.sample_ids.unit_id.ids) != group['unit_ids']
                        or any(not row.is_complete or row.sample_result not in ('pass', 'fail')
                               for row in check.sample_ids) for check in current)):
                raise UserError(_('Завершіть усі призначені поштучні QC. Неперевірені компоненти не випускаються.'))
            current._validate_measurement_sample_structure()
            current.filtered(lambda check: check.quality_state == 'pass')._validate_measurement_can_pass()
            group_lines = lines.filtered(lambda line: line.quality_unit_ids.id in group['unit_ids'])
            sources = [dict(id=line.id, lot_id=line.lot_id.id, quantity=1, exclusive=False,
                partial_representable=True, **prove_unit_quarantine(self.env, line)) for line in group_lines]
            facts = [dict(id=check.id, point_id=check.point_id.id, lot_id=check.lot_id.id,
                state=check.quality_state, automatic_count=check.automatic_sample_count,
                structure_valid=True, equipment_complete=check.equipment_selection_complete,
                samples=[dict(id=row.id, unit_id=row.unit_id.id, result=row.sample_result,
                              complete=row.is_complete) for row in check.sample_ids]) for check in current]
            plan = plan_production_release(sources, facts, group['point_ids'], group_lines.product_id.tracking,
                unit_sources=[dict(id=line.quality_unit_ids.id, lot_id=line.lot_id.id, source_id=line.id,
                                   state='quarantine') for line in group_lines],
                require_unit_identity=True, require_stock_unit_proof=True)
            if not plan['ready'] or plan['unidentified'] or plan['good'] + plan['bad'] != len(group['unit_ids']):
                raise UserError(_('Результати не доводять безпечний поштучний розподіл. Загальний FAIL без визначених поганих ID утримує компоненти.'))
            for lot in plan['lots']:
                results.update({key: 'pass' for key in lot['good_unit_ids']})
                results.update({key: 'fail' for key in lot['bad_unit_ids']})
        if (set(results) != set(lines.quality_unit_ids.ids)
                or set(raw_results) != set(lines.filtered(lambda line: not line.quality_unit_ids).ids)):
            raise UserError(_('Результати не покривають усі фізично відновлені компоненти.'))
        target = self.with_company(self.company_id)
        context = disassembly_context(target.env)
        warehouse = self.mo_id.picking_type_id.warehouse_id
        picking = self.env['stock.picking'].with_context(context).create({
            'picking_type_id': warehouse.int_type_id.id, 'company_id': self.company_id.id,
            'location_id': self.location_dest_id.id, 'location_dest_id': warehouse.lot_stock_id.id,
            'origin': self.name})
        expected = {}
        for line in lines.sorted('id'):
            portions = ({results[line.quality_unit_ids.id]: line.quantity}
                if line.quality_unit_ids else raw_results[line.id])
            for result, amount in portions.items():
                destination = (warehouse.lot_stock_id if result == 'pass'
                               else warehouse.quality_disassembly_defect_location_id)
                move = self.env['stock.move'].with_context(context).create({
                    'name': self.name, 'origin': self.name, 'company_id': self.company_id.id,
                    'product_id': line.product_id.id, 'product_uom': line.product_uom_id.id,
                    'product_uom_qty': amount, 'location_id': self.location_dest_id.id,
                    'location_dest_id': destination.id, 'picking_id': picking.id,
                    'move_orig_ids': [Command.set(line.move_id.ids)],
                    'quality_disassembly_sort_id': self.id})
                move._action_confirm(merge=False)
                move.move_line_ids.unlink()
                move.write({'move_line_ids': [Command.create({
                    'product_id': line.product_id.id, 'product_uom_id': line.product_uom_id.id,
                    'quantity': amount, 'lot_id': line.lot_id.id, 'location_id': line.location_dest_id.id,
                    'picking_id': picking.id,
                    'location_dest_id': destination.id, 'quality_unit_ids': [Command.set(line.quality_unit_ids.ids)],
                    'picked': True})], 'picked': True})
                expected[move.id] = (line, amount, destination)
        picking.with_context(cancel_backorder=True)._action_done()
        for line in lines:
            _stock_quantity(target.env, line.product_id, line.lot_id, self.location_dest_id)
        posted = picking.move_line_ids.filtered(lambda line: line.quantity > 0)
        if (picking.state != 'done' or len(posted) != len(expected) or set(posted.move_id.ids) != set(expected)
                or set(posted.ids) != set(picking.move_ids.move_line_ids.filtered(lambda line: line.quantity > 0).ids)
                or set(posted.quality_unit_ids.ids) != set(results)
                or any((line.quality_unit_ids and line.quality_unit_ids._current_stock_line() != line) or line.state != 'done'
                    or len(line.quality_unit_ids) > 1 or line.owner_id or line.package_id or line.result_package_id
                    or line.location_id != self.location_dest_id or line.company_id != self.company_id
                    or line.quality_unit_ids != expected[line.move_id.id][0].quality_unit_ids
                    or line.product_id != expected[line.move_id.id][0].product_id
                    or line.lot_id != expected[line.move_id.id][0].lot_id
                    or line.move_id.move_orig_ids != expected[line.move_id.id][0].move_id
                    or not isclose(line.product_uom_id._compute_quantity(line.quantity,
                        expected[line.move_id.id][0].product_uom_id, round=False), expected[line.move_id.id][1], abs_tol=1e-9)
                    or line.location_dest_id != expected[line.move_id.id][2] for line in posted)):
            raise UserError(_('Післяконтроль не підтвердив точне поштучне сортування компонентів.'))
        self.with_context(context).write({'quality_sort_picking_id': picking.id})
        self.with_context(context).message_post(author_id=self.env.user.partner_id.id,
            body=_('Компоненти розподілено за завершеними QC стандартним переміщенням %s.', picking.name))
        return self._quality_sort_picking_action()

    def _quality_sort_picking_action(self):
        return {'type': 'ir.actions.act_window', 'res_model': 'stock.picking', 'view_mode': 'form',
                'res_id': self.quality_sort_picking_id.id}


class DisassemblyComponentChecks(models.Model):
    _inherit = 'quality.check'

    quality_d_unbuild_id = fields.Many2one('mrp.unbuild', string='Розбирання D', readonly=True,
        copy=False, check_company=True, ondelete='restrict', index=True)
    quality_d_unit_ids = fields.Many2many('quality.production.unit', 'quality_d_check_unit_rel',
        'check_id', 'unit_id', string='Відновлені фізичні компоненти', readonly=True, copy=False)
    quality_d_source_line_ids = fields.Many2many('stock.move.line', 'quality_d_check_source_rel',
        'check_id', 'line_id', string='Фактично відновлений матеріал', readonly=True, copy=False)

    @api.depends('quality_d_source_line_ids')
    def _compute_unit_identity_required(self):
        super()._compute_unit_identity_required()
        for check in self.filtered('quality_d_source_line_ids'):
            check.quality_unit_identity_required = False

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env):
            defaults = self.default_get(list(SORT_CHECK_FIELDS))
            if any(any(dict(defaults, **vals).get(name) for name in SORT_CHECK_FIELDS) for vals in vals_list):
                raise AccessError(_('Перевірки D створює лише явне призначення контролю компонентів.'))
            vals_list = [dict(vals, quality_d_unbuild_id=False, quality_d_unit_ids=[Command.clear()],
                             quality_d_source_line_ids=[Command.clear()]) for vals in vals_list]
        else:
            vals_list = [vals for vals in vals_list if vals.get('quality_d_unbuild_id') or not (
                vals.get('picking_id') and self.env['stock.picking'].browse(vals['picking_id']).move_ids.quality_disassembly_sort_id)]
        return super().create(vals_list)

    def _quality_d_inspector(self):
        order = self.sudo().quality_d_unbuild_id
        if (order.quality_sort_picking_id or order.quality_sort_scope.get('inspector_id') != self.env.uid
                or self.user_id != self.env.user or not self.env.user.active
                or not self.env.user.has_group('quality.group_quality_user')):
            raise AccessError(_('Матрицю D заповнює призначений інспектор до фізичного сортування.'))
        order._quality_sort_sources()

    def _ensure_measurement_editable(self, *args, **kwargs):
        for check in self.filtered('quality_d_unbuild_id'):
            check._quality_d_inspector()
        return super()._ensure_measurement_editable(*args, **kwargs)

    def _get_in_process_sample_quantity(self):
        self.ensure_one()
        if self.quality_d_unbuild_id:
            if self.quality_d_source_line_ids:
                line = self.quality_d_source_line_ids
                piece = self.env.ref('uom.product_uom_unit')
                if line.product_uom_id.category_id == piece.category_id:
                    quantity = line.product_uom_id._compute_quantity(line.quantity, piece, round=False)
                    if not isclose(quantity, round(quantity), abs_tol=1e-9):
                        return 0, _('Потрібна ціла фактична кількість дискретних компонентів.')
                    return int(quantity), False
                # Non-piece raw materials are inspected as the explicitly
                # quantified native recovery line, never fictitious identities.
                return 1, False
            return len(self.sudo().quality_d_unit_ids), False
        return super()._get_in_process_sample_quantity()

    def _get_operation_product_quantity_source(self):
        self.ensure_one()
        if self.quality_d_unbuild_id:
            piece = self.env.ref('uom.product_uom_unit')
            if self.quality_d_source_line_ids:
                line = self.quality_d_source_line_ids
                return line.quantity, line.product_uom_id, line.product_id.uom_id
            return len(self.sudo().quality_d_unit_ids), piece, piece
        return super()._get_operation_product_quantity_source()

    def _unit_source_disposition_frozen(self):
        return not self.quality_d_unbuild_id and super()._unit_source_disposition_frozen()

    def _quality_result_used_in_initial_release(self):
        return not self.quality_d_unbuild_id and super()._quality_result_used_in_initial_release()

    def do_alert(self):
        self.ensure_one()
        if not self.quality_d_unbuild_id:
            return super().do_alert()
        self.check_access_rights('read')
        self.check_access_rule('read')
        case = self.quality_d_unbuild_id.quality_alert_id
        case.check_access_rights('read')
        case.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.alert', 'view_mode': 'form', 'res_id': case.id}

    def write(self, vals):
        if SORT_CHECK_FIELDS & vals.keys() and not disassembly_internal(self.env):
            raise AccessError(_('Не можна змінити джерело або фізичні ID перевірки D.'))
        for check in self.filtered('quality_d_unbuild_id'):
            # Native PASS/FAIL stamps the current user again. The state guard
            # below still verifies that the signed-in user is the assigned inspector.
            inspector_change = 'user_id' in vals and (
                vals['user_id'] != check.user_id.id or vals.get('quality_state') not in ('pass', 'fail')
            )
            if inspector_change or {'production_id', 'product_id', 'company_id', 'point_id', 'lot_id', 'workorder_id',
                    'picking_id', 'component_id', 'move_line_id', 'test_type_id', 'measure_on'} & vals.keys():
                raise UserError(_('План, джерело та інспектор призначеної перевірки D незмінні.'))
            if 'quality_state' in vals:
                check._quality_d_inspector()
                if check.quality_state != 'none' and vals['quality_state'] != check.quality_state:
                    raise UserError(_('Початковий результат перевірки компонента зберігається.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _quality_keep_d_checks(self):
        if self.filtered('quality_d_unbuild_id'):
            raise UserError(_('Історія перевірок розібраних компонентів зберігається.'))


class DisassemblyComponentUnits(models.Model):
    _inherit = 'quality.production.unit'

    @api.model
    def _for_check(self, check, create=False):
        if not check.quality_d_unbuild_id:
            return super()._for_check(check, create=create)
        order = check.sudo().quality_d_unbuild_id
        lines = order._quality_sort_sources()
        units = check.sudo().quality_d_unit_ids
        if check.quality_d_source_line_ids:
            if (units or check.quality_d_source_line_ids - lines or order.quality_sort_picking_id
                    or check.quality_d_source_line_ids.quality_unit_ids):
                raise UserError(_('Немає точного фактичного джерела матеріалу для QC D.'))
            return units
        if (order.quality_sort_picking_id or units - lines.quality_unit_ids
                or len(units) != check.automatic_sample_count or len(check.sample_ids) != len(units)
                or check.automatic_sample_lot_id != units.lot_id):
            raise UserError(_('Немає повного фізичного обсягу цієї перевірки компонентів D.'))
        return units


class DisassemblyComponentProduction(models.Model):
    _inherit = 'mrp.production'

    @timed
    def _quality_matrix_checks(self):
        return super()._quality_matrix_checks().filtered(lambda check: not check.quality_d_unbuild_id)


class DisassemblySortMove(models.Model):
    _inherit = 'stock.move'

    quality_disassembly_sort_id = fields.Many2one('mrp.unbuild', readonly=True, copy=False,
        check_company=True, ondelete='restrict')

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env):
            if (any(vals.get('quality_disassembly_sort_id') for vals in vals_list)
                    or self.default_get(['quality_disassembly_sort_id']).get('quality_disassembly_sort_id')):
                raise AccessError(_('Рух сортування D створює лише перевірене виконання.'))
            vals_list = [dict(vals, quality_disassembly_sort_id=False) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if (self.quality_disassembly_sort_id or vals.get('quality_disassembly_sort_id')) and not disassembly_internal(self.env):
            raise AccessError(_('Рухи сортування D зберігаються незмінними.'))
        return super().write(vals)

    def _should_assign_at_confirm(self):
        return not self.quality_disassembly_sort_id and super()._should_assign_at_confirm()

    @timed
    def _action_done(self, cancel_backorder=False):
        if self.quality_disassembly_sort_id and not disassembly_internal(self.env):
            raise AccessError(_('Сортування виконується лише з підтвердженого документа D.'))
        with phase(self.env.cr, "DisassemblySortMove.super._action_done"):
            return super()._action_done(cancel_backorder=cancel_backorder)
