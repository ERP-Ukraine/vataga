"""Navigate to native documents; retain the existing master/executor and MRB authority."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .production_residual_stock import case_context, case_internal
from .production_disassembly_stock import disassembly_context
from .production_disassembly_composition import requires_finished_ids


class NativeDefectDocuments(models.Model):
    _inherit = 'quality.alert'

    def _quality_disassembly_actor_available(self):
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

    _sql_constraints = [('quality_native_scrap_source_unique',
        'unique(quality_native_decision_id, quality_native_source_id)', 'Документ списання цього джерела вже існує.')]

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(['quality_native_decision_id', 'quality_native_source_id'])
        if not case_internal(self.env) and any(any(dict(defaults, **vals).get(key)
                for key in ('quality_native_decision_id', 'quality_native_source_id')) for vals in vals_list):
            raise AccessError(_('Пов’язаний «Брак» створюється з підтвердженого рішення.'))
        return super().create(vals_list)

    def write(self, vals):
        if not case_internal(self.env) and self.filtered('quality_native_decision_id'):
            if vals.keys() - {'message_main_attachment_id'}:
                raise AccessError(_('Товар, партія та підтверджений обсяг списання незмінні. Поверніть невиконане рішення на доопрацювання.'))
        return super().write(vals)

    def action_validate(self):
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

    @api.depends('quality_production_case_ids')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_has_native_quality_document(self):
        alerts = self.env['quality.alert']
        visible = set()
        if alerts.check_access_rights('read', raise_exception=False):
            visible = {production.id for production, count in alerts._read_group(
                [('production_case_mo_id', 'in', self.ids)], ['production_case_mo_id'], ['__count']) if count}
        for production in self:
            production.quality_has_production_defect = production.id in visible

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
