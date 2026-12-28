"""Native operations for ordinary defects; historical decisions and MRB stay intact."""
from copy import deepcopy
from math import isclose, isfinite
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .production_residual_stock import case_context, case_internal, check_residual_stock
from .production_disassembly_stock import disassembly_context
from .production_disassembly_composition import requires_finished_ids


class NativeDefectDocuments(models.Model):
    _inherit = 'quality.alert'

    quality_native_scrap_ids = fields.One2many('stock.scrap', 'quality_production_case_id', readonly=True)
    quality_native_can_scrap = fields.Boolean(compute='_compute_native_permissions')
    quality_native_can_unbuild = fields.Boolean(compute='_compute_native_permissions')
    quality_native_can_repair = fields.Boolean(compute='_compute_native_permissions')

    def _native_permissions(self):
        case, user = self.sudo(), self.env.user
        allowed = bool(case._native_operations() and case.production_case_mo_id.state == 'done'
            and case.company_id in self.env.companies and user.active and not user.share
            and user.has_group('stock.group_stock_user'))
        return {kind: bool(allowed and (kind != 'unbuild' or user.has_group('mrp.group_mrp_user'))
            and self.env[model].check_access_rights('create', raise_exception=False)
            and self.env[model].check_access_rights('write', raise_exception=False))
            for kind, model in [('scrap', 'stock.scrap'), ('unbuild', 'mrp.unbuild'), ('repair', 'repair.order')]}

    @api.depends_context('uid', 'allowed_company_ids')
    @api.depends('production_native_operations', 'production_route', 'production_case_mo_id.state', 'company_id',
                 'production_case_held_qty', 'production_residual_approval',
                 'quality_native_scrap_ids.state', 'quality_native_scrap_ids.scrap_qty', 'quality_native_scrap_ids.quality_native_unit_ids',
                 'quality_unbuild_ids.state', 'quality_unbuild_ids.product_qty', 'quality_unbuild_ids.quality_unit_ids',
                 'production_c_repair_ids.state', 'production_c_repair_ids.product_qty', 'production_c_repair_ids.quality_c_unit_id')
    def _compute_native_permissions(self):
        for case in self:
            permissions = case._native_permissions()
            available = case._native_has_available_defect() if any(permissions.values()) else False
            documents = case.sudo()
            pending = {
                'scrap': documents.quality_native_scrap_ids.filtered(lambda row: row.state == 'draft'),
                'unbuild': documents.quality_unbuild_ids.filtered(lambda row: row.state == 'draft'),
                'repair': documents.production_c_repair_ids.filtered(lambda row: row.state not in ('done', 'cancel')),
            }
            for kind, allowed in permissions.items():
                # Reopen the existing native document which owns the claim.
                # Other operations cannot reuse its quantity or physical IDs.
                case['quality_native_can_' + kind] = bool(allowed and (available or pending[kind]))

    def _native_operations(self):
        self.ensure_one()
        case = self.sudo()
        return case.production_native_operations and case.production_route != 'board'

    def _native_has_available_defect(self):
        """Read the existing accounting scope; never create a snapshot in a compute."""
        case = self.sudo()
        return (bool(case._native_available_scope()) if case.production_residual_approval
                else case.production_case_held_qty > 0)

    production_native_progress = fields.Char(string='Усунення невідповідності', compute='_compute_native_progress')

    @api.depends('quality_native_scrap_ids.state', 'quality_unbuild_ids.state', 'production_c_repair_ids.state',
                 'production_c_repair_ids.quality_c_check_id.quality_assignment_state')
    def _compute_native_progress(self):
        for case in self:
            docs = case.sudo()
            scraps = docs.quality_native_scrap_ids.filtered(lambda row: row.state == 'done')
            unbuilds = docs.quality_unbuild_ids.filtered(lambda row: row.state == 'done')
            repairs = docs.production_c_repair_ids.filtered(lambda row: row.state == 'done')
            case.production_native_progress = _('Списань: %(scrap)s; розбирань: %(unbuild)s; ремонтів: %(repair)s. '
                'Результати повторного контролю — у пов’язаних ремонтах.',
                scrap=len(scraps), unbuild=len(unbuilds), repair=len(repairs))

    def _native_operation_lock(self, model):
        """Authorize the actual native document, never an approval or custom role.

        Read-only QC evidence may be elevated; posting remains with the caller.
        MO access is sufficient for the entry from Shop Floor (no Alert.write grant).
        """
        self.ensure_one()
        production = self.sudo().production_case_mo_id.with_user(self.env.user)
        production.check_access_rights('read')
        production.check_access_rule('read')
        user = self.env.user
        if (not self._native_operations() or not production or production.state != 'done'
                or not user.active or user.share or production.company_id not in self.env.companies
                or not user.has_group('stock.group_stock_user')
                or model == 'mrp.unbuild' and not user.has_group('mrp.group_mrp_user')):
            raise AccessError(_('Потрібні стандартні права операції та завершений розподіл ВТК цієї компанії.'))
        self.env[model].check_access_rights('create')
        self.env[model].check_access_rights('write')
        # Same parent lock as release, unbuild and historical decisions.
        production.sudo().write({'write_date': fields.Datetime.now()})
        self.env.cr.execute('SELECT id FROM quality_alert WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if not self._native_operations() or not self.sudo()._is_canonical_production_case(production):
            raise UserError(_('Випадок передано іншим маршрутом. Відкрийте його пов’язані документи.'))
        case = self.sudo()
        if not case.production_residual_approval:
            # An accounting snapshot of confirmed FAIL, not a decision or handoff.
            scope = case._production_residual_scope(lock=True)
            case.with_context(case_context(self.env)).write({'production_residual_approval': scope})
        return case

    def _native_available_scope(self, excluding=None, *, claims=True):
        """Subtract real native operations and pending claims from the bad scope."""
        case = self.sudo()
        scopes = deepcopy(case.production_residual_approval or [])
        scraps = case.quality_native_scrap_ids.filtered(lambda row: row != excluding)
        unbuilds = case.quality_unbuild_ids.filtered(lambda row: row != excluding and row.state != 'cancelled')
        repairs = case.production_c_repair_ids.filtered(lambda row: row != excluding and row.state != 'cancel')
        if not claims:
            scraps = scraps.filtered(lambda row: row.state == 'done')
            unbuilds = unbuilds.filtered(lambda row: row.state == 'done')
            repairs = repairs.filtered(lambda row: row.state == 'done')
        for scope in scopes:
            source = self.env['stock.move.line'].sudo().browse(scope['id'])
            matching_scraps = scraps.filtered(lambda row: row.quality_native_source_id == source)
            matching_unbuilds = unbuilds.filtered(lambda row: source in row.quality_source_line_ids)
            matching_repairs = repairs.filtered(lambda row: row.quality_c_source_line_id == source)
            if scope.get('unit_stock_proven'):
                claimed = matching_scraps.quality_native_unit_ids | matching_unbuilds.quality_unit_ids | matching_repairs.quality_c_unit_id
                units = self.env['quality.production.unit'].sudo().browse(scope.get('held_unit_ids', [])) - claimed
                units = units.filtered(lambda unit: unit.state == 'active' and unit._current_stock_line() == source)
                scope.update(quantity=len(units), held_unit_ids=sorted(units.ids))
            else:
                amount = sum(row.product_uom_id._compute_quantity(row.scrap_qty,
                    self.env.ref('uom.product_uom_unit'), round=False) for row in matching_scraps)
                amount += sum(matching_unbuilds.mapped('product_qty')) + sum(matching_repairs.mapped('product_qty'))
                scope['quantity'] -= amount
        return [row for row in scopes if row['quantity'] > 0]

    def _native_check_stock(self, scopes, *, repair=None):
        from .production_unit_stock import prove_unit_quarantine
        # Repair's finished self-move changes the source line, not the physical
        # quarantine balance. Pending reinspection must still count in that pool.
        case = self.sudo()
        own = self.env['stock.move.line']
        if repair:
            from .production_case_repair import repair_internal
            if len(repair) != 1 or repair.quality_native_alert_id != case:
                raise UserError(_('Резерв має належати цьому ремонту та акту.'))
            own = self.env['stock.move.line'].sudo().search([
                ('move_id.repair_id', '=', repair.id), ('move_id.repair_line_type', '=', False),
                ('state', 'not in', ['done', 'cancel']), ('quantity', '>', 0)])
            if own and (not repair_internal(self.env) or len(own) != 1
                    # Stock line creation validates ID allocation before Repair
                    # assigns its finished move_id (native action_repair_done).
                    or (repair.move_id and own.move_id != repair.move_id) or repair.state != 'under_repair'
                    or own.product_id != repair.product_id or own.company_id != repair.company_id
                    or own.lot_id != repair.lot_id or own.location_id != repair.location_id
                    or own.location_dest_id != repair.location_id or own.owner_id
                    or own.package_id or own.result_package_id
                    or own.quality_unit_ids != repair.quality_c_unit_id
                    or not isclose(own.quantity_product_uom, 1, abs_tol=1e-9)):
                raise UserError(_('Є неочікуваний резерв виробу ремонту.'))
        checks = deepcopy(case.production_residual_approval or [])
        for row in checks:
            source = self.env['stock.move.line'].sudo().browse(row['id'])
            if row.get('unit_stock_proven'):
                units = self.env['quality.production.unit'].sudo().browse(row['held_unit_ids']).filtered(
                    lambda unit: unit.state == 'active' and unit._current_stock_line().location_dest_id == source.location_dest_id)
                row.update(quantity=len(units), held_unit_ids=sorted(units.ids))
                if not units:
                    continue
                proof = prove_unit_quarantine(self.env, source, reservation_lines=own.filtered(
                    lambda line: line.product_id == source.product_id and line.lot_id == source.lot_id
                    and line.location_id == source.location_dest_id))
                if not proof['unit_stock_proven'] or sorted(proof['held_unit_ids']) != sorted(row['held_unit_ids']):
                    raise UserError(_('Фактичні ID карантину не відповідають необробленому браку.'))
                # The original production verifier expects ALL original bad IDs.
                # Here exact remaining identity coverage was proved above after
                # subtracting posted native documents; still check quant balance.
                row['unit_stock_proven'] = False
            else:
                scraps = case.quality_native_scrap_ids.filtered(lambda doc: doc.state == 'done' and doc.quality_native_source_id == source)
                unbuilds = case.quality_unbuild_ids.filtered(lambda doc: doc.state == 'done' and source in doc.quality_source_line_ids)
                children = case.production_c_repair_ids.filtered(lambda doc: doc.quality_c_source_line_id == source).quality_c_check_id.quality_assignment_disposition_id
                row['quantity'] -= sum(doc.product_uom_id._compute_quantity(doc.scrap_qty,
                    self.env.ref('uom.product_uom_unit'), round=False) for doc in scraps)
                row['quantity'] -= sum(unbuilds.mapped('product_qty'))
                row['quantity'] -= sum(child.produced_qty - child.remaining_qty for child in children)
        check_residual_stock(self.env, [row for row in checks if row['quantity'] > 0],
                             lock=True, reservation_lines=own)

    def _native_open(self, kind):
        self.ensure_one()
        model = {'scrap': 'stock.scrap', 'unbuild': 'mrp.unbuild', 'repair': 'repair.order'}[kind]
        case = self._native_operation_lock(model)
        existing = {'scrap': case.quality_native_scrap_ids.filtered(lambda row: row.state == 'draft'),
            'unbuild': case.quality_unbuild_ids.filtered(lambda row: row.state == 'draft'),
            'repair': case.production_c_repair_ids.filtered(lambda row: row.state not in ('done', 'cancel'))}[kind]
        if existing:
            record = existing[:1].with_user(self.env.user)
        else:
            scopes = self._native_available_scope()
            if not scopes:
                raise UserError(_('Немає вільного підтвердженого браку. Перевірте вже відкриті документи.'))
            scope = scopes[0]
            source = self.env['stock.move.line'].browse(scope['id'])
            warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
            values = {'company_id': case.company_id.id, 'product_id': source.product_id.id,
                      'lot_id': source.lot_id.id, 'location_id': source.location_dest_id.id}
            if kind == 'scrap':
                values.update(quality_production_case_id=self.id, quality_native_source_id=source.id,
                    quality_native_disposition_id=case.production_disposition_id.id,
                    quality_native_unit_ids=[(6, 0, scope.get('held_unit_ids', []))],
                    product_uom_id=self.env.ref('uom.product_uom_unit').id,
                    scrap_qty=scope['quantity'], origin=case.production_case_mo_id.name)
                record = self.env[model].with_context(case_context(self.env)).create(values)
            elif kind == 'unbuild':
                warehouse._quality_check_disassembly_locations()
                values.update(quality_alert_id=self.id, mo_id=case.production_case_mo_id.id,
                    bom_id=case.production_case_mo_id.bom_id.id, product_qty=1,
                    quality_unit_ids=[(6, 0, scope.get('held_unit_ids', [])[:1])],
                    product_uom_id=self.env.ref('uom.product_uom_unit').id,
                    location_dest_id=warehouse.quality_disassembly_inspection_location_id.id)
                record = self.env[model].create(values)
            else:
                from .production_case_repair import repair_context
                points = case.production_case_check_ids.point_id
                types = self.env['stock.picking.type'].search([('code', '=', 'repair_operation'),
                    ('warehouse_id', '=', warehouse.id), ('company_id', '=', case.company_id.id)], limit=1)
                if not points or not types:
                    raise UserError(_('Налаштуйте штатний тип ремонту та обов’язкові контрольні точки виробу.'))
                values.update(quality_native_alert_id=self.id, quality_native_parts=True,
                    quality_c_unit_id=scope.get('held_unit_ids', [False])[0] if scope.get('held_unit_ids') else False,
                    quality_c_source_line_id=source.id, quality_c_point_ids=[(6, 0, points.ids)],
                    product_qty=1, product_uom=self.env.ref('uom.product_uom_unit').id,
                    picking_type_id=types.id, user_id=self.env.uid)
                record = self.env[model].with_context(repair_context(self.env)).create(values)
        record.check_access_rights('read')
        record.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'res_model': model, 'view_mode': 'form', 'res_id': record.id}

    def action_open_native_unbuild(self):
        return self._native_open('unbuild') if self._native_operations() else self.action_prepare_quality_disassembly()

    def action_open_native_repair(self):
        return self._native_open('repair') if self._native_operations() else self.action_open_native_defect_document()

    def _quality_disassembly_authority(self):
        if self._native_operations():
            return self._native_operation_lock('mrp.unbuild')
        return super()._quality_disassembly_authority()

    def _quality_disassembly_available_units(self, excluding=False):
        if self._native_operations():
            order = self.env['mrp.unbuild'].browse(excluding) if excluding else None
            return self.env['quality.production.unit'].sudo().browse([
                uid for row in self._native_available_scope(excluding=order) for uid in row.get('held_unit_ids', [])])
        return super()._quality_disassembly_available_units(excluding=excluding)

    def _quality_disassembly_actor_available(self):
        if self._native_operations():
            return (self.env.user.has_group('stock.group_stock_user')
                and self.env.user.has_group('mrp.group_mrp_user')
                and self.company_id in self.env.companies)
        if super()._quality_disassembly_actor_available():
            return True
        case, user = self.sudo(), self.env.user
        decision = case.production_current_decision_id
        return bool(case.decision_type == 'unbuild' and decision.event == 'confirmed'
            and decision.decision_type == 'unbuild' and decision.executor_id == user
            and user.active and not user.share and case.company_id in self.env.companies
            and user.has_group('stock.group_stock_user') and user.has_group('mrp.group_mrp_user')
            and ((case.production_route == 'ordinary' and case.production_executor_id == user
                  and case.production_master_id != user and decision.master_id != user
                  and user.has_group('quality_vataga.group_quality_production_executor'))
                 or (case.production_route == 'board' and case.is_approved and case.approval_user_id == user
                     and user.has_group('quality_vataga.group_quality_board_approval'))))

    def action_prepare_quality_disassembly(self):
        if self._native_operations():
            return self._native_open('unbuild')
        if not self.sudo().production_d_requested_at:
            # Register the existing authorized request while opening its document,
            # rather than presenting another handoff button to the user.
            if self.production_route == 'ordinary':
                super().action_execute_ordinary_production()
            else:
                super().action_execute_board_quarantine()
        self._quality_disassembly_authority()
        drafts = self.quality_unbuild_ids.filtered(lambda order: order.state == 'draft')
        if drafts:
            drafts.check_access_rights('read')
            drafts.check_access_rule('read')
            return {'type': 'ir.actions.act_window', 'res_model': 'mrp.unbuild',
                    'view_mode': 'form', 'res_id': drafts[0].id}
        if not requires_finished_ids(self.production_case_mo_id):
            case = self._quality_disassembly_authority()
            warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
            warehouse._quality_check_disassembly_locations()
            scopes = case.production_residual_approval
            chosen = next((row for row in scopes if sum(scope['quantity'] for scope in scopes if scope['lot_id'] == row['lot_id'])
                > sum(case.quality_unbuild_ids.filtered(lambda order: order.state != 'cancelled'
                    and order.lot_id.id == row['lot_id']).mapped('product_qty'))), None)
            if not chosen or not warehouse.quality_disassembly_inspection_location_id:
                raise UserError(_('Немає вільного залишку або не налаштовано місце компонентів.'))
            source = self.env['stock.move.line'].browse(chosen['id'])
            order = self.env['mrp.unbuild'].create({'quality_alert_id': self.id,
                'mo_id': case.production_case_mo_id.id, 'product_id': case.product_id.id,
                'product_qty': 1, 'product_uom_id': self.env.ref('uom.product_uom_unit').id,
                'bom_id': case.production_case_mo_id.bom_id.id, 'lot_id': chosen['lot_id'],
                'location_id': source.location_dest_id.id,
                'location_dest_id': warehouse.quality_disassembly_inspection_location_id.id,
                'company_id': case.company_id.id})
            return {'type': 'ir.actions.act_window', 'res_model': 'mrp.unbuild',
                    'view_mode': 'form', 'res_id': order.id}
        action = super().action_prepare_quality_disassembly()
        available = self._quality_disassembly_available_units().sorted('id')[:1]
        action['context']['default_quality_unit_ids'] = [(6, 0, available.ids)]
        values = {key[8:]: value for key, value in action['context'].items() if key.startswith('default_')}
        order = self.env['mrp.unbuild'].create(values)
        action['res_id'] = order.id
        action['context'] = dict(self.env.context)
        return action

    @api.depends('production_d_requested_at', 'production_current_decision_id', 'production_executor_id',
                 'production_master_id', 'quality_unbuild_ids.state', 'quality_unbuild_ids.quality_unit_ids')
    @api.depends_context('uid')
    def _compute_quality_disassembly_can_prepare(self):
        super()._compute_quality_disassembly_can_prepare()
        for case in self:
            if case._quality_disassembly_actor_available() and case.quality_unbuild_ids.filtered(lambda order: order.state == 'draft'):
                case.quality_disassembly_can_prepare = True
            elif (case._quality_disassembly_actor_available() and not requires_finished_ids(case.production_case_mo_id)
                    and case.production_case_held_qty > 0):
                case.quality_disassembly_can_prepare = True

    def action_execute_ordinary_production(self):
        if not case_internal(self.env):
            if self.decision_type == 'unbuild':
                return self.action_prepare_quality_disassembly()
            if self.decision_type == 'scrap':
                return self.action_open_native_scrap()
        return super().action_execute_ordinary_production()

    def action_open_native_scrap(self):
        self.ensure_one()
        if self._native_operations():
            return self._native_open('scrap')
        kind = 'executor' if self.production_route == 'ordinary' else 'board'
        self._authority_lock(kind)
        case = self.sudo()
        decision = case.production_current_decision_id
        if not decision or decision.decision_type != 'scrap' or decision.event != 'confirmed':
            raise UserError(_('Потрібне підтверджене рішення про списання.'))
        if case.production_residual_operation_ids:
            scraps = case.production_residual_operation_ids.scrap_id.with_user(self.env.user)
        else:
            # Reuse canonical validation without executing any stock operation.
            if self.production_route == 'ordinary':
                self._authority_assignments(require_executor=True)
            elif not case.is_approved:
                raise UserError(_('Спочатку завершіть погодження техради.'))
            if self._production_residual_scope() != decision.scope or decision.scope != case.production_residual_approval:
                raise UserError(_('Залишок змінився після підтвердження рішення.'))
            scraps = self.env['stock.scrap'].search([('quality_native_decision_id', '=', decision.id)])
            if not scraps:
                piece = self.env.ref('uom.product_uom_unit')
                values = []
                for scope in decision.scope:
                    source = self.env['stock.move.line'].browse(scope['id'])
                    values.append({'quality_production_case_id': self.id,
                        'quality_native_decision_id': decision.id, 'quality_native_source_id': source.id,
                        'company_id': self.company_id.id, 'product_id': source.product_id.id,
                        'product_uom_id': source.product_id.uom_id.id,
                        'scrap_qty': piece._compute_quantity(scope['quantity'], source.product_id.uom_id, round=False),
                        'location_id': source.location_dest_id.id, 'lot_id': source.lot_id.id,
                        'origin': self.display_name, 'should_replenish': False})
                scraps = self.env['stock.scrap'].with_context(case_context(self.env)).create(values)
        scraps.check_access_rights('read')
        scraps.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'name': _('Брак'), 'res_model': 'stock.scrap',
                'view_mode': 'form' if len(scraps) == 1 else 'tree,form',
                'res_id': scraps.id if len(scraps) == 1 else False,
                'domain': [('id', 'in', scraps.ids)], 'context': dict(self.env.context, create=False)}

    def action_open_native_defect_document(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if self.decision_type == 'unbuild' and self.quality_disassembly_can_prepare:
            return self.action_prepare_quality_disassembly()
        if self.decision_type == 'repair' and self.production_c_repair_ids:
            return self.action_open_c_repairs()
        if self.production_case_can_execute:
            if self.decision_type == 'unbuild':
                return self.action_prepare_quality_disassembly()
            if self.decision_type == 'scrap':
                return self.action_open_native_scrap()
            if self.decision_type == 'repair':
                return (self.action_execute_ordinary_production() if self.production_route == 'ordinary'
                        else self.action_execute_board_quarantine())
        documents = (self.quality_unbuild_ids if self.decision_type == 'unbuild'
                     else self.production_residual_operation_ids.scrap_id if self.decision_type == 'scrap' else False)
        if documents:
            documents = documents.with_user(self.env.user)
            try:
                documents.check_access_rights('read')
                documents.check_access_rule('read')
            except AccessError:
                pass
            else:
                return {'type': 'ir.actions.act_window', 'res_model': documents._name,
                    'view_mode': 'form' if len(documents) == 1 else 'tree,form',
                    'res_id': documents.id if len(documents) == 1 else False,
                    'domain': [('id', 'in', documents.ids)], 'context': dict(self.env.context, create=False)}
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.alert',
                'view_mode': 'form', 'res_id': self.id}


class NativeCaseScrap(models.Model):
    _inherit = 'stock.scrap'

    quality_native_decision_id = fields.Many2one('quality.production.case.decision', readonly=True,
                                                copy=False, ondelete='restrict')
    quality_native_source_id = fields.Many2one('stock.move.line', readonly=True, copy=False, ondelete='restrict')
    quality_native_disposition_id = fields.Many2one('quality.production.disposition', readonly=True, copy=False, ondelete='restrict')
    quality_native_unit_ids = fields.Many2many('quality.production.unit', 'quality_native_scrap_unit_rel',
        'scrap_id', 'unit_id', string='Браковані вироби', copy=False)
    quality_native_allowed_unit_ids = fields.Many2many('quality.production.unit', compute='_compute_native_allowed_units')

    def _compute_native_allowed_units(self):
        for scrap in self:
            rows = scrap.quality_production_case_id._native_available_scope(excluding=scrap) if scrap._is_direct_scrap() else []
            scrap.quality_native_allowed_unit_ids = self.env['quality.production.unit'].browse([
                uid for row in rows if row['id'] == scrap.quality_native_source_id.id for uid in row.get('held_unit_ids', [])])

    @api.onchange('quality_native_unit_ids')
    def _onchange_native_scrap_units(self):
        if self._is_direct_scrap() and self.quality_native_unit_ids:
            self.scrap_qty = len(self.quality_native_unit_ids)

    def _is_direct_scrap(self):
        return bool(self.quality_production_case_id._native_operations()) if self.quality_production_case_id else False

    def _native_scrap_scope(self):
        self.ensure_one()
        case = self.quality_production_case_id
        case._native_operation_lock('stock.scrap')
        source = self.quality_native_source_id
        scopes = case._native_available_scope(excluding=self)
        scope = next((row for row in scopes if row['id'] == source.id), None)
        amount = self.product_uom_id._compute_quantity(self.scrap_qty, self.env.ref('uom.product_uom_unit'), round=False)
        ids = self.quality_native_unit_ids.ids
        if (not scope or not isfinite(amount) or not 0 < amount <= scope['quantity'] or amount != int(amount)
                or self.product_id != source.product_id or self.lot_id != source.lot_id
                or self.company_id != source.company_id or self.location_id != source.location_dest_id
                or self.quality_native_disposition_id != case.production_disposition_id
                or self.owner_id or self.package_id or self.should_replenish
                or not self.scrap_location_id.scrap_location or self.scrap_location_id.usage != 'inventory'
                or scope.get('unit_stock_proven') and (len(ids) != amount or set(ids) - set(scope['held_unit_ids']))
                or not scope.get('unit_stock_proven') and ids):
            raise UserError(_('Списуйте лише вільний підтверджений брак із правильного карантину.'))
        # Validate the actual current pool, including the selected pending claim.
        case._native_check_stock(case._native_available_scope(excluding=self, claims=False))
        return case

    def _prepare_move_values(self):
        values = super()._prepare_move_values()
        if self._is_direct_scrap() and self.quality_native_unit_ids:
            template = values['move_line_ids'][0][2]
            values['move_line_ids'] = [(0, 0, dict(template, quantity=1,
                quality_unit_ids=[(6, 0, unit.ids)])) for unit in self.quality_native_unit_ids]
        return values

    def do_scrap(self):
        direct = self.filtered(lambda row: row._is_direct_scrap())
        if not direct:
            return super().do_scrap()
        if len(self) != 1:
            raise UserError(_('Проводьте документи браку окремо.'))
        self.check_access_rights('write')
        self.check_access_rule('write')
        case = self.quality_production_case_id
        case._native_operation_lock('stock.scrap')
        if self.state == 'done':
            return True
        self._native_scrap_scope()
        from .production_unit_stock import unit_allocation_context, unit_posting_context
        context = unit_posting_context(self.with_context(unit_allocation_context(
            self.with_context(case_context(self.env)).env, quarantine=True)).env)
        result = super(NativeCaseScrap, self.with_context(context)).do_scrap()
        self.with_context(case_context(self.env)).write({'production_id': case.production_case_mo_id.id})
        case._authority_note(_('Виконано стандартне списання %s. Первинний контроль збережено.', self.name))
        return result

    _sql_constraints = [('quality_native_scrap_source_unique',
        'unique(quality_native_decision_id, quality_native_source_id)', 'Документ списання цього джерела вже існує.')]

    @api.model_create_multi
    def create(self, vals_list):
        protected = ('quality_native_decision_id', 'quality_native_source_id', 'quality_native_disposition_id', 'quality_native_unit_ids')
        defaults = self.default_get(list(protected))
        if not case_internal(self.env) and any(any(dict(defaults, **vals).get(key)
                for key in protected) for vals in vals_list):
            raise AccessError(_('Пов’язаний «Брак» створюється з підтвердженого рішення.'))
        return super().create(vals_list)

    def write(self, vals):
        if not case_internal(self.env) and {'quality_native_decision_id', 'quality_native_source_id',
                'quality_native_disposition_id', 'quality_production_case_id'} & vals.keys():
            raise AccessError(_('Зв’язок із підтвердженим браком встановлює сервер.'))
        direct = self.filtered(lambda row: row._is_direct_scrap())
        if not case_internal(self.env) and 'quality_native_unit_ids' in vals and direct != self:
            raise AccessError(_('Фізичні ID браку змінюються лише у пов’язаному документі.'))
        if direct and not case_internal(self.env):
            if direct != self or vals.keys() - {'scrap_qty', 'quality_native_unit_ids', 'message_main_attachment_id'}:
                raise AccessError(_('Джерело та проведений документ браку незмінні.'))
            for scrap in direct:
                if scrap.state != 'draft':
                    raise UserError(_('Проведене списання незмінне.'))
                scrap.quality_production_case_id._native_operation_lock('stock.scrap')
            result = super(NativeCaseScrap, self.with_context(case_context(self.env))).write(vals)
            for scrap in direct:
                scrap._native_scrap_scope()
            return result
        if not case_internal(self.env) and self.filtered('quality_native_decision_id'):
            if vals.keys() - {'message_main_attachment_id'}:
                raise AccessError(_('Товар, партія та підтверджений обсяг списання незмінні. Поверніть невиконане рішення на доопрацювання.'))
        return super().write(vals)

    def action_validate(self):
        if self.filtered(lambda row: row._is_direct_scrap()):
            return self.do_scrap()
        native = self.filtered('quality_native_decision_id')
        if not native or case_internal(self.env):
            return super().action_validate()
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        case = self.quality_production_case_id
        case._authority_lock('executor' if case.production_route == 'ordinary' else 'board')
        if self.state == 'done':
            return True
        if case.production_current_decision_id != self.quality_native_decision_id:
            raise UserError(_('Рішення змінено або відкликано. Ця чернетка не проводиться.'))
        # Existing executor posts the exact approved scope, adopts these native
        # drafts and retains the immutable operations ledger and physical IDs.
        target = case.with_context(case_context(self.env))
        if case.production_route == 'ordinary':
            target.action_execute_ordinary_production()
        else:
            target.action_execute_board_quarantine()
        return True

    @api.ondelete(at_uninstall=False)
    def _keep_native_case_scrap(self):
        if self.filtered('quality_native_decision_id'):
            raise UserError(_('Історичний документ не видаляється; непроведений документ втрачає чинність після відкликання рішення.'))


class ProductionNativeDefectNavigation(models.Model):
    _inherit = 'mrp.production'

    quality_has_production_defect = fields.Boolean(compute='_compute_has_native_quality_document')
    quality_shop_floor_can_print_labels = fields.Boolean(compute='_compute_can_print_native_labels')
    quality_native_can_scrap = fields.Boolean(compute='_compute_has_native_quality_document')
    quality_native_can_unbuild = fields.Boolean(compute='_compute_has_native_quality_document')
    quality_native_can_repair = fields.Boolean(compute='_compute_has_native_quality_document')
    quality_native_operations = fields.Boolean(compute='_compute_has_native_quality_document')

    @api.depends('state', 'quality_production_case_enabled', 'quality_all_production_case_ids', 'quality_all_production_case_ids.production_native_operations',
                 'quality_all_production_case_ids.production_route', 'quality_all_production_case_ids.quality_native_can_scrap',
                 'quality_all_production_case_ids.quality_native_can_unbuild', 'quality_all_production_case_ids.quality_native_can_repair')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_has_native_quality_document(self):
        alerts = self.env['quality.alert']
        visible = set()
        if alerts.check_access_rights('read', raise_exception=False):
            visible = {production.id for production, count in alerts._read_group(
                [('production_case_mo_id', 'in', self.ids)], ['production_case_mo_id'], ['__count']) if count}
        for production in self:
            roots = production.sudo().quality_production_case_ids
            cases = (production.sudo().quality_all_production_case_ids.filtered(
                lambda case: case.production_case_held_qty > 0).sorted('id', reverse=True)[:1] or roots).with_user(self.env.user)
            production.quality_native_operations = bool(roots.filtered('production_native_operations')
                or production.quality_production_case_enabled and production.state == 'done' and not roots)
            for kind in ('scrap', 'unbuild', 'repair'):
                production['quality_native_can_' + kind] = bool(len(cases) == 1 and cases['quality_native_can_' + kind])
            production.quality_has_production_defect = (production.id in visible
                or bool(production.sudo().quality_production_case_ids.filtered('production_native_operations')))

    @api.depends('quality_unit_ids', 'quality_unit_ids.state')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_can_print_native_labels(self):
        allowed = self.env['quality.production.unit'].check_access_rights('read', raise_exception=False)
        for production in self:
            units = production._quality_scope_units().filtered(lambda unit: unit.state == 'active') if allowed else self.env['quality.production.unit']
            try:
                units.check_access_rule('read')
            except AccessError:
                units = self.env['quality.production.unit']
            production.quality_shop_floor_can_print_labels = bool(units)

    def action_print_quality_unit_labels(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        return self._quality_scope_units().filtered(lambda unit: unit.state == 'active').action_print_labels()

    def action_open_native_quality_document(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        cases = self.env['quality.alert'].search([('production_case_mo_id', '=', self.id)])
        if len(cases) == 1:
            return cases.action_open_native_defect_document()
        return {'type': 'ir.actions.act_window', 'name': _('Сповіщення про якість'),
                'res_model': 'quality.alert', 'view_mode': 'tree,form',
                'domain': [('id', 'in', cases.ids)], 'context': dict(self.env.context, create=False)}

    def _open_native_defect_for_order(self, operation):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        cases = self.sudo().quality_all_production_case_ids.filtered(lambda case: case.production_case_held_qty > 0)
        # A failed reinspection and the untouched part of the batch have
        # separate evidence. Never silently pick the newest alert for both.
        cases = cases or self.sudo().quality_production_case_ids
        if len(cases) > 1:
            return self.action_open_native_quality_document()
        if len(cases) != 1:
            raise UserError(_('Потрібне підтверджене сповіщення про виробничий брак.'))
        # Only metadata lookup is elevated; document ACLs and stock posting are not.
        return operation(cases.with_user(self.env.user))

    def action_open_defect_scrap(self):
        return self._open_native_defect_for_order(lambda case: case.action_open_native_scrap())

    def action_open_defect_unbuild(self):
        return self._open_native_defect_for_order(lambda case: case.action_open_native_unbuild())

    def action_open_defect_repair(self):
        return self._open_native_defect_for_order(lambda case: case.action_open_native_repair())

    def button_scrap(self):
        if len(self) == 1 and self.quality_native_operations:
            return self.action_open_defect_scrap()
        return super().button_scrap()

    def button_unbuild(self):
        if len(self) == 1 and self.quality_native_operations:
            return self.action_open_defect_unbuild()
        return super().button_unbuild()


class WorkorderNativeDefectNavigation(models.Model):
    _inherit = 'mrp.workorder'

    def button_scrap(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        production = self.production_id
        if production.state == 'done' and production.sudo().quality_production_case_enabled:
            # The native WO menu does not call the MO method itself. Reuse its
            # existing quarantine/legacy routing, ACLs and quantity protection.
            action = production.button_scrap()
            if action.get('type') == 'ir.actions.act_window':
                # Native MrpMenuDialog invokes doAction on this dictionary,
                # without the object-button controller's action cleanup.
                action.setdefault('views', [(False, mode) for mode in action.get('view_mode', 'form').split(',')])
            return action
        return super().button_scrap()


class NativeUnbuildSelection(models.Model):
    _inherit = 'mrp.unbuild'

    def _quality_disassembly_selection(self, *, unit_ids=None, quantity=None, lot_id=None):
        result = super()._quality_disassembly_selection(unit_ids=unit_ids, quantity=quantity, lot_id=lot_id)
        case, sources, ids = result
        if case._native_operations():
            available = case._native_available_scope(excluding=self)
            scope = [row for row in available if row['id'] in sources.ids]
            amount = self.product_qty if quantity is None else quantity
            pool = {uid for row in scope for uid in row.get('held_unit_ids', [])}
            if amount > sum(row['quantity'] for row in scope) or set(ids) - pool:
                raise UserError(_('Цей брак уже зайнято іншим стандартним документом.'))
        return result

    def _quality_disassembly_prove_live(self, case, source):
        if not case._native_operations():
            return super()._quality_disassembly_prove_live(case, source)
        case._native_check_stock(case._native_available_scope(excluding=self, claims=False))


class NativeScrapIdentity(models.Model):
    _inherit = 'quality.production.unit'

    def _check_stock_selection(self, move, line=False):
        scrap = move.scrap_id
        if not scrap or not scrap._is_direct_scrap() or not case_internal(self.env):
            return super()._check_stock_selection(move, line)
        self.ensure_one()
        if (self not in scrap.quality_native_unit_ids or self.state != 'active'
                or self._current_stock_line() != scrap.quality_native_source_id
                or self.product_id != move.product_id or self.lot_id != scrap.lot_id
                or self.company_id != move.company_id or move.location_id != scrap.location_id
                or not move.location_dest_id.scrap_location or not line or line.quality_unit_ids != self
                or not isclose(line.quantity_product_uom, 1, abs_tol=1e-9)):
            raise UserError(_('Списання не відповідає конкретному бракованому виробу.'))


class NativeDefectDisposition(models.Model):
    _inherit = 'quality.production.disposition'

    quality_native_scrap_ids = fields.One2many('stock.scrap', 'quality_native_disposition_id', readonly=True)

    @api.depends('quality_native_scrap_ids.state', 'quality_native_scrap_ids.scrap_qty')
    def _compute_processing(self):
        super()._compute_processing()
        piece = self.env.ref('uom.product_uom_unit')
        for disposition in self:
            done = disposition.sudo().quality_native_scrap_ids.filtered(lambda row: row.state == 'done' and not row.quality_native_decision_id)
            quantity = sum(row.product_uom_id._compute_quantity(row.scrap_qty, piece, round=False) for row in done)
            disposition.disposed_qty += quantity
            disposition.remaining_qty -= quantity
