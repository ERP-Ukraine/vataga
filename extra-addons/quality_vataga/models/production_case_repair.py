"""Native Repair of proven C identities, with C authority and fresh B inspection.

One native Repair per physical identity preserves Odoo's single lot/SN source
and gives each completed self-move an unambiguous inspection source. No A hold,
receipt or new identity is created. Component Add/Remove remains denied unless
the narrow replacement extension proves an explicit C-approved plan.
"""
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_residual_stock import case_context
from .production_assigned_inspection import assignment_context
from .production_unit_stock import prove_unit_quarantine, unit_allocation_context


TOKEN = object()
KEY = 'quality_vataga_c_repair'
RO_LINKS = {'quality_c_decision_id', 'quality_c_unit_id', 'quality_c_source_line_id',
            'quality_c_point_ids', 'quality_c_check_id', 'quality_c_alert_id', 'quality_c_disposition_id', 'quality_native_alert_id'}


def repair_internal(env):
    return env.context.get(KEY) is TOKEN


def repair_context(env):
    return dict(case_context(env), **{KEY: TOKEN})


class CRepairDecision(models.Model):
    _inherit = 'quality.production.case.decision'

    decision_type = fields.Selection(selection_add=[('repair', 'Ремонт / доопрацювання')],
                                    ondelete={'repair': 'set null'})


class CRepairCase(models.Model):
    _inherit = 'quality.alert'

    decision_type = fields.Selection(selection_add=[('repair', 'Ремонт / доопрацювання')],
                                    ondelete={'repair': 'set null'})
    production_c_repair_ids = fields.One2many('repair.order', 'quality_c_alert_id',
        string='Ремонти фізичних виробів', readonly=True, groups='stock.group_stock_user')
    production_case_status = fields.Selection(selection_add=[('repair', 'Ремонт / повторний контроль')])

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(['decision_type', 'production_case_mo_id'])
        if any(vals.get('decision_type', defaults.get('decision_type')) == 'repair'
               and not vals.get('production_case_mo_id', defaults.get('production_case_mo_id'))
               for vals in vals_list):
            raise UserError(_('Ремонт фізичних ID обирають лише у канонічному випадку C.'))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('decision_type') == 'repair' and any(not case.production_case_mo_id for case in self):
            raise UserError(_('Ремонт фізичних ID обирають лише у канонічному випадку C.'))
        return super().write(vals)

    def _c_repair_plan(self, *, lock=True):
        self.ensure_one()
        case = self.sudo()
        scopes = case._production_residual_scope(lock=lock)
        ids = [uid for scope in scopes for uid in scope.get('held_unit_ids', [])]
        if (not ids or len(ids) != len(set(ids)) or len(ids) != sum(row['quantity'] for row in scopes)
                or any(not row.get('unit_stock_proven') for row in scopes)):
            raise UserError(_('Для ремонту C потрібні доведені фізичні ID всього утриманого залишку.'))
        points = case.production_case_check_ids.point_id
        inspector = case.user_id
        if (not points or any(point.test_type_id.technical_name not in ('passfail', 'measure')
                or not (point.visual_sample_control_required or point.control_parameter_line_ids) for point in points)
                or not inspector.active or inspector.share or not inspector.has_group('quality.group_quality_user')
                or case.company_id not in inspector.company_ids):
            raise UserError(_('Налаштуйте обов’язкові QCP та відповідального інспектора ВТК у сповіщенні C.'))
        warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
        types = self.env['stock.picking.type'].sudo().search([
            ('code', '=', 'repair_operation'), ('warehouse_id', '=', warehouse.id),
            ('company_id', '=', case.company_id.id)], limit=1)
        if warehouse.code != 'CAB' or not types:
            raise UserError(_('Потрібен штатний тип ремонту для складу CAB цієї компанії.'))
        return scopes, points, types

    def action_confirm_ordinary_production(self):
        if self.decision_type == 'repair' and not self.sudo().production_current_decision_id:
            self._authority_lock('master')
            self._c_repair_plan()
        return super().action_confirm_ordinary_production()

    def _prepare_board_quarantine_approval(self):
        if self.production_case_mo_id and self.decision_type == 'repair':
            if self.sudo().production_c_repair_ids.filtered(lambda row: row.state != 'cancel'):
                return {'production_residual_approval': self.production_current_decision_id.scope}
            scopes, _points, _types = self._c_repair_plan()
            if not (self.decision_reason or '').strip():
                raise UserError(_('Вкажіть підставу ремонту.'))
            return {'production_residual_approval': scopes}
        return super()._prepare_board_quarantine_approval()

    def _production_residual_scope(self, *, lock=False):
        if self.sudo().production_c_repair_ids.filtered(lambda row: row.state != 'cancel'):
            raise UserError(_('Залишок уже передано до пов’язаних ремонтів C. Після FAIL відкрийте новий випадок повторного контролю.'))
        return super()._production_residual_scope(lock=lock)

    def _quality_mrb_executed(self):
        return bool(self.sudo().production_c_repair_ids.filtered(lambda row: row.state != 'cancel')) or super()._quality_mrb_executed()

    def action_revoke_ordinary_production(self):
        if self.sudo().production_c_repair_ids.filtered(lambda row: row.state != 'cancel'):
            raise UserError(_('Рішення вже виконано створенням ремонтів; повторний FAIL має новий випадок C.'))
        return super().action_revoke_ordinary_production()

    def action_execute_ordinary_production(self):
        repairs = self.sudo().production_c_repair_ids.filtered(
            lambda row: row.quality_c_decision_id == self.production_current_decision_id)
        if repairs:
            self._authority_lock('executor')
            repairs.with_user(self.env.user)._c_actor()
            return self.action_open_c_repairs()
        return super().action_execute_ordinary_production()

    def action_execute_board_quarantine(self):
        repairs = self.sudo().production_c_repair_ids.filtered(
            lambda row: row.quality_c_decision_id == self.production_current_decision_id)
        if repairs:
            self._authority_lock('board')
            repairs.with_user(self.env.user)._c_actor()
            return self.action_open_c_repairs()
        return super().action_execute_board_quarantine()

    def _execute_production_residual(self):
        if self.decision_type != 'repair':
            return super()._execute_production_residual()
        self._authority_actor('executor' if self.production_route == 'ordinary' else 'board')
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Виконавцю ремонту C потрібні чинні права складу.'))
        if self.production_c_repair_ids.filtered(lambda row: row.quality_c_decision_id == self.production_current_decision_id):
            return self.action_open_c_repairs()
        scopes, points, types = self._c_repair_plan()
        decision = self.sudo().production_current_decision_id
        if not decision or decision.scope != scopes or scopes != self.production_residual_approval:
            raise UserError(_('Ремонт потребує точного підтвердженого рішення C.'))
        with self.env.cr.savepoint():
            for scope in scopes:
                for uid in scope['held_unit_ids']:
                    self.env['repair.order'].with_context(repair_context(self.env)).create({
                        'quality_c_decision_id': decision.id, 'quality_c_unit_id': uid,
                        'quality_c_source_line_id': scope['id'], 'quality_c_point_ids': [Command.set(points.ids)],
                        'product_id': self.product_id.id, 'product_qty': 1,
                        'product_uom': self.env.ref('uom.product_uom_unit').id, 'lot_id': scope['lot_id'],
                        'picking_type_id': types.id, 'location_id': self.env['stock.move.line'].browse(scope['id']).location_dest_id.id,
                        'company_id': self.company_id.id, 'user_id': self.env.uid,
                        'internal_notes': self.decision_reason})
            self._authority_note(_('Створено штатні ремонти конкретних фізичних ID. Залишок ізольований; після фактичного завершення потрібні нові QC.'))
        return self.action_open_c_repairs()

    def action_open_c_repairs(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.env['repair.order'].check_access_rights('read')
        return {'type': 'ir.actions.act_window', 'name': _('Ремонти C'), 'res_model': 'repair.order',
                'view_mode': 'tree,form', 'domain': [('quality_c_alert_id', '=', self.id)]}

    @api.depends('production_c_repair_ids.state')
    def _compute_authority(self):
        super()._compute_authority()
        for case in self:
            if case.sudo().production_c_repair_ids.filtered(lambda row: row.state != 'cancel'):
                case.production_case_can_revoke = False

    @api.depends('production_c_repair_ids.state', 'production_c_repair_ids.quality_c_check_id.quality_assignment_disposition_id.remaining_qty')
    def _compute_case_status(self):
        super()._compute_case_status()
        for case in self.filtered(lambda row: row.production_c_repair_ids.filtered(lambda repair: repair.state != 'cancel')):
            case.production_case_ready = False
            case.production_case_status = 'done' if case.production_disposition_id.remaining_qty <= 0 else 'repair'
            case.production_case_reason = _('Ремонти та подальші випадки C відкриваються у пов’язаних документах. Початковий FAIL збережено.')
        for case in self:
            current = case.production_c_repair_ids.filtered(
                lambda row: row.quality_c_decision_id == case.production_current_decision_id)
            if current and all(row.state == 'cancel' for row in current):
                case.production_case_ready = False
                case.production_case_status = 'review'
                case.production_case_reason = _('Усі ремонти скасовані. Quality Manager має відкликати невиконане рішення перед новим вибором.')


class CRepairOrder(models.Model):
    _inherit = 'repair.order'

    quality_c_decision_id = fields.Many2one('quality.production.case.decision', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Рішення C')
    quality_native_alert_id = fields.Many2one('quality.alert', readonly=True, copy=False, check_company=True, ondelete='restrict')
    quality_c_alert_id = fields.Many2one('quality.alert', compute='_compute_c_case', store=True, string='Сповіщення про якість')
    quality_c_disposition_id = fields.Many2one('quality.production.disposition', compute='_compute_c_case', store=True)

    @api.depends('quality_c_decision_id', 'quality_native_alert_id')
    def _compute_c_case(self):
        for repair in self:
            repair.quality_c_alert_id = repair.quality_native_alert_id or repair.quality_c_decision_id.alert_id
            repair.quality_c_disposition_id = (repair.quality_native_alert_id.production_disposition_id
                if repair.quality_native_alert_id else repair.quality_c_decision_id.disposition_id)
    quality_c_unit_id = fields.Many2one('quality.production.unit', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Фізичний ID')
    quality_c_source_line_id = fields.Many2one('stock.move.line', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Доведений залишок')
    quality_c_point_ids = fields.Many2many('quality.point', readonly=True, copy=False, string='Обов’язкові QCP')
    quality_c_check_id = fields.Many2one('quality.check', readonly=True, copy=False, check_company=True,
        ondelete='restrict', string='Новий контроль після ремонту')

    _sql_constraints = [('c_repair_unit_unique', 'unique(quality_c_decision_id, quality_c_unit_id)',
                         'Ремонт цього ID за рішенням уже створено.')]

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(list(RO_LINKS))
        if not repair_internal(self.env) and any(any(vals.get(key, defaults.get(key)) for key in RO_LINKS) for vals in vals_list):
            raise AccessError(_('Ремонт C створює лише виконання підтвердженого рішення C.'))
        if any(vals.get('quality_c_decision_id') and any(vals.get(key) for key in (
                'move_ids', 'move_id', 'quality_c_check_id', 'quality_incoming_disposition_id',
                'sale_order_id', 'sale_order_line_id')) for vals in vals_list):
            raise AccessError(_('Створення ремонту C не приймає вкладених рухів або чужих зв’язків.'))
        result = super().create(vals_list)
        result._c_scope()
        return result

    def write(self, vals):
        managed = self.filtered('quality_c_alert_id')
        protected = RO_LINKS | {'state', 'move_id', 'move_ids', 'product_id', 'product_qty', 'product_uom',
            'lot_id', 'location_id', 'company_id', 'picking_id', 'picking_type_id', 'user_id',
            'sale_order_id', 'sale_order_line_id', 'quality_incoming_disposition_id', 'quality_c_alert_id',
            'quality_c_disposition_id'}
        if not repair_internal(self.env) and (RO_LINKS & vals.keys() or managed and protected & vals.keys()):
            raise AccessError(_('Джерело, виконавець і стан ремонту C змінюються лише перевіреними діями.'))
        result = super().write(vals)
        managed._c_scope()
        return result

    def _c_scope(self, *, live=False):
        for repair in self.filtered('quality_c_decision_id'):
            case, unit, source = repair.sudo().quality_c_alert_id, repair.sudo().quality_c_unit_id, repair.sudo().quality_c_source_line_id
            decision = repair.quality_c_decision_id
            scopes = decision.scope or []
            if (decision.decision_type != 'repair' or decision.event != 'confirmed'
                    or (repair.state != 'cancel' and case.production_current_decision_id != decision)
                    or not any(row['id'] == source.id and unit.id in row.get('held_unit_ids', []) for row in scopes)
                    or repair.product_qty != 1 or repair.product_uom != self.env.ref('uom.product_uom_unit')
                    or repair.product_id != unit.product_id or repair.lot_id != unit.lot_id
                    or repair.company_id != unit.company_id or repair.company_id != case.company_id
                    or repair.location_id != source.location_dest_id or not repair.location_id.quality_quarantine
                    or repair.location_id.warehouse_id.code != 'CAB' or not repair._c_parts_valid()
                    or repair.quality_incoming_disposition_id or repair.picking_id or repair.sale_order_id
                    or repair.sale_order_line_id or repair.user_id != decision.executor_id
                    or not repair.quality_c_point_ids):
                raise UserError(_('Ремонт C не відповідає незмінному рішенню, фізичному ID та карантинному джерелу.'))
            if live:
                unit._lock_stock_identity()
                own = self.env['stock.move.line'].sudo().search([
                    ('move_id.repair_id', '=', repair.id), ('move_id.repair_line_type', '=', False),
                    ('state', 'not in', ['done', 'cancel']), ('quantity', '>', 0)])
                if own and (not repair_internal(self.env) or len(own) != 1 or own.quality_unit_ids != unit):
                    raise UserError(_('Є неочікуваний підбір фізичного ID ремонту.'))
                if (unit.state != 'active' or unit._current_stock_line() != source
                        or unit.id not in prove_unit_quarantine(self.env, source, reservation_lines=own)['held_unit_ids']):
                    raise UserError(_('Фізичний ID ремонту відсутній у доведеному карантині.'))

    def _c_parts_valid(self):
        """Only a separately validated replacement plan may supply native parts."""
        return not self.move_ids

    def _c_allow_part_create(self, values):
        return False

    def _c_validate_part_move(self, move):
        raise AccessError(_('Компоненти дозволені лише за погодженим планом заміни.'))

    def _c_actor(self):
        for repair in self.sorted('id'):
            repair.check_access_rights('write')
            repair.check_access_rule('write')
            case = repair.quality_c_alert_id
            if repair.quality_native_alert_id:
                case._native_operation_lock('repair.order')
                repair._c_scope(live=repair.state not in ('done', 'cancel'))
                continue
            case._authority_lock('executor' if case.production_route == 'ordinary' else 'board')
            decision = repair.quality_c_decision_id
            if (repair.user_id != self.env.user or decision.executor_id != self.env.user
                    or not self.env.user.has_group('stock.group_stock_user')):
                raise AccessError(_('Виконує лише призначений складський виконавець рішення C.'))
            if case.production_route == 'ordinary':
                case._authority_assignments(require_executor=True)
                if (decision.master_id != case.production_master_id or decision.executor_id != case.production_executor_id
                        or decision.master_id == self.env.user):
                    raise AccessError(_('Підтвердження майстра та виконання ремонту розділено.'))
            else:
                request = case.quality_mrb_request_id
                policy = case._quality_mrb_policy()
                if (not case.is_approved or case.approved_by_id != self.env.user or not request
                        or request.quality_mrb_invalidated_at or request.request_status != 'approved'
                        or request.quality_mrb_snapshot != case._quality_mrb_snapshot()
                        or sorted(request.approver_ids.user_id.ids) != policy['users']
                        or any(row.status != 'approved' or not row.required for row in request.approver_ids)):
                    raise UserError(_('Ремонт потребує всіх чинних погоджень тієї самої версії MRB.'))
            repair._c_scope(live=repair.state not in ('done', 'cancel'))

    def _c_managed(self):
        managed = self.filtered('quality_c_alert_id')
        if managed and managed != self:
            raise UserError(_('Виконуйте ремонти C окремо від інших ремонтів.'))
        managed._c_actor()
        return managed

    def action_validate(self):
        managed = self._c_managed()
        if not managed:
            return super().action_validate()
        self._c_startable(('draft', 'confirmed'))
        pending = self.filtered(lambda row: row.state == 'draft')
        return super(CRepairOrder, pending.with_context(repair_context(self.env))).action_validate() if pending else True

    def action_repair_start(self):
        managed = self._c_managed()
        if not managed:
            return super().action_repair_start()
        self._c_startable(('confirmed', 'under_repair'))
        pending = self.filtered(lambda row: row.state == 'confirmed')
        return super(CRepairOrder, pending.with_context(repair_context(self.env))).action_repair_start() if pending else True

    def _c_startable(self, states):
        for repair in self:
            if repair.quality_native_alert_id:
                if repair.state not in states:
                    raise UserError(_('Цей ремонт уже завершено або скасовано.'))
                continue
            siblings = repair.quality_c_alert_id.production_c_repair_ids.filtered(
                lambda row: row.quality_c_decision_id == repair.quality_c_decision_id)
            if repair.state not in states or siblings.filtered(lambda row: row.state == 'cancel'):
                raise UserError(_('Скасований або завершений ремонт C не відкривається повторно. Якщо скасування розпочато, скасуйте решту нерозпочатих ремонтів рішення та відкличте рішення у Quality Manager.'))

    def action_repair_done(self):
        if not self.filtered('quality_c_alert_id'):
            return super().action_repair_done()
        with self.env.cr.savepoint():
            self._c_managed()
            pending = self.filtered(lambda row: row.state != 'done')
            if any(row.state != 'under_repair' for row in pending):
                raise UserError(_('Спочатку фактично розпочніть підтверджений ремонт C.'))
            if pending:
                super(CRepairOrder, pending.with_context(repair_context(self.env))).action_repair_done()
            for repair in pending:
                lines = repair.move_id.move_line_ids.filtered('quantity')
                if (len(lines) != 1 or repair.move_id.state != 'done' or lines.quality_unit_ids != repair.quality_c_unit_id
                        or lines.lot_id != repair.lot_id or lines.company_id != repair.company_id
                        or lines.location_id != repair.location_id or lines.location_dest_id != repair.location_id
                        or not isclose(lines.quantity_product_uom, 1, abs_tol=1e-9)):
                    raise UserError(_('Штатний рух Repair підмінив конкретний фізичний ID.'))
                if repair.quality_c_unit_id and repair.quality_c_unit_id._current_stock_line() != lines:
                    raise UserError(_('Штатне проведення не зберегло фізичний ID ремонту.'))
                repair.with_context(repair_context(self.env))._c_create_checks()
            return True

    def _c_create_checks(self):
        self.ensure_one()
        if self.quality_c_check_id:
            return self.quality_c_check_id
        if self.state != 'done' or not repair_internal(self.env):
            raise AccessError(_('Нові QC створює лише фактичне завершення ремонту C.'))
        case, unit = self.sudo().quality_c_alert_id, self.sudo().quality_c_unit_id
        inspector, production = case.user_id, case.production_case_mo_id
        if (not inspector.active or inspector.share or not inspector.has_group('quality.group_quality_user')
                or self.company_id not in inspector.company_ids):
            raise UserError(_('Відповідальний сповіщення має бути чинним інспектором ВТК цієї компанії.'))
        context = dict(assignment_context(self.env), **{KEY: TOKEN})
        checks = self.env['quality.check'].sudo().with_context(context).create([{
            'production_id': production.id, 'product_id': self.product_id.id, 'company_id': self.company_id.id,
            'lot_id': self.lot_id.id, 'point_id': point.id, 'team_id': point.team_id.id,
            'test_type_id': point.test_type_id.id, 'quality_state': 'none'} for point in self.quality_c_point_ids.sorted('id')])
        root = checks[:1]
        reason = _('Повторний контроль після фактичного ремонту %s; початковий FAIL збережено.', self.name)
        scope = {'production_id': production.id, 'company_id': self.company_id.id, 'product_id': self.product_id.id,
            'lot_id': self.lot_id.id, 'unit_ids': unit.ids, 'point_ids': sorted(self.quality_c_point_ids.ids),
            'check_ids': checks.ids, 'inspector_id': inspector.id, 'requested_by_id': self.env.uid, 'reason': reason,
            'quantity': self.product_qty}
        root.write({'quality_c_repair_id': self.id, 'quality_assignment_scope': scope,
            'quality_assignment_unit_ids': [Command.set(unit.ids)], 'quality_assignment_inspector_id': inspector.id,
            'quality_assignment_requested_by_id': self.env.uid, 'quality_assignment_reason': reason,
            'quality_assignment_state': 'held'})
        checks.write({'quality_assignment_root_id': root.id})
        self.with_context(repair_context(self.env)).write({'quality_c_check_id': root.id})
        for check in checks:
            check.with_user(inspector).with_context(allowed_company_ids=self.company_id.ids).check_access_rule('write')
            check.with_user(inspector).get_measurement_matrix_data()
        self.message_post(body=_('Створено нові обов’язкові QC конкретного ID; виріб залишається у карантині.'))
        return root

    def _c_can_cancel_before_posting(self):
        return self.state in ('draft', 'confirmed', 'cancel') and not self.move_id and not self.quality_c_check_id

    def action_repair_cancel(self):
        managed = self._c_managed()
        if managed and any(not row._c_can_cancel_before_posting() for row in managed):
            raise UserError(_('Скасувати можна лише нерозпочатий ремонт C без рухів і нового QC.'))
        for repair in managed:
            siblings = repair.quality_c_alert_id.production_c_repair_ids.filtered(
                lambda row: row.quality_c_decision_id == repair.quality_c_decision_id)
            if any(not row._c_can_cancel_before_posting() for row in siblings):
                raise UserError(_('Частину цього рішення вже розпочато. Завершіть ремонт і повторний QC; скасування не може залишити інші ID без маршруту C.'))
        return super(CRepairOrder, self.with_context(repair_context(self.env)) if managed else self).action_repair_cancel()

    def action_repair_cancel_draft(self):
        if self.filtered('quality_c_alert_id'):
            raise UserError(_('Повторна спроба потребує нового підтвердженого рішення після QC FAIL.'))
        return super().action_repair_cancel_draft()

    @api.ondelete(at_uninstall=False)
    def _keep_c_repair(self):
        if self.filtered('quality_c_alert_id'):
            raise UserError(_('Історія ремонту C зберігається.'))


class CRepairCheck(models.Model):
    _inherit = 'quality.check'

    quality_c_repair_id = fields.Many2one('repair.order', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Фактичний ремонт C')

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['quality_c_repair_id']).get('quality_c_repair_id')
        if not repair_internal(self.env) and any(vals.get('quality_c_repair_id', default) for vals in vals_list):
            raise AccessError(_('Підстава повторного QC створюється лише фактичним ремонтом C.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_c_repair_id' in vals and not repair_internal(self.env):
            raise AccessError(_('Підстава повторного контролю незмінна.'))
        return super().write(vals)

    def _assignment_sources(self):
        if not self.quality_c_repair_id:
            return super()._assignment_sources()
        self._assignment_validate()
        repair = self.quality_c_repair_id
        repair._c_scope()
        moves = repair.move_id
        lines = moves.move_line_ids.filtered('quantity')
        if (repair.state != 'done' or repair.quality_c_check_id != self or self.quality_assignment_unit_ids != repair.quality_c_unit_id
                or self.quality_assignment_scope['point_ids'] != sorted(repair.quality_c_point_ids.ids)
                or len(lines) != 1 or moves.state != 'done' or lines.quality_unit_ids != repair.quality_c_unit_id
                or lines.location_id != repair.location_id or lines.location_dest_id != repair.location_id
                or lines.product_id != self.product_id or lines.lot_id != self.lot_id
                or lines.company_id != self.company_id or lines.owner_id or lines.package_id or lines.result_package_id
                or not isclose(lines.quantity_product_uom, 1, abs_tol=1e-9)):
            raise UserError(_('Немає незмінного складського доказу виконаного ремонту конкретного ID.'))
        return moves, lines, [dict(id=lines.id, move_id=moves.id, company_id=self.company_id.id,
            product_id=self.product_id.id, lot_id=self.lot_id.id, package_id=False, owner_id=False,
            quantity=1, exclusive=False, partial_representable=True, **prove_unit_quarantine(self.env, lines))]


class CRepairMove(models.Model):
    _inherit = 'stock.move'

    @api.model_create_multi
    def create(self, vals_list):
        managed = False
        for vals in vals_list:
            repair = self.env['repair.order'].browse(vals.get('repair_id', self.env.context.get('default_repair_id')))
            if repair.quality_c_alert_id:
                if not repair_internal(self.env):
                    raise AccessError(_('У ремонті C цього етапу дозволено лише штатний рух самого виробу.'))
                if vals.get('repair_line_type'):
                    if not repair._c_allow_part_create(vals):
                        raise AccessError(_('Компоненти дозволені лише за погодженим планом заміни.'))
                    continue
                managed = True
                for command in vals.get('move_line_ids', []):
                    if command[0] != Command.CREATE:
                        raise AccessError(_('Потрібна нова штатна строка фактичного ремонту.'))
                    command[2]['quality_unit_ids'] = [Command.set(repair.quality_c_unit_id.ids)]
        if managed:
            from .production_unit_stock import unit_posting_context
            return super(CRepairMove, self.with_context(unit_posting_context(
                self.with_context(unit_allocation_context(self.env, quarantine=True)).env))).create(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        target = self.env['repair.order'].browse(vals.get('repair_id'))
        if (not repair_internal(self.env) and
                (target.quality_c_alert_id or self.repair_id.quality_c_alert_id) and
                {'repair_id', 'repair_line_type', 'product_id', 'product_uom', 'product_uom_qty',
                 'location_id', 'location_dest_id', 'move_line_ids', 'company_id', 'state'} & vals.keys()):
            raise AccessError(_('Рух ремонту C змінюється лише штатним виконанням підтвердженого ремонту.'))
        return super().write(vals)

    @timed
    def _action_done(self, cancel_backorder=False):
        managed = self.filtered(lambda row: row.repair_id.quality_c_alert_id)
        if managed and not repair_internal(self.env):
            raise AccessError(_('Пряме проведення руху ремонту C заборонено.'))
        for move in managed:
            repair = move.repair_id
            repair._c_actor()
            if move.repair_line_type:
                repair._c_validate_part_move(move)
                continue
            lines = move.move_line_ids.filtered('quantity')
            if (move.repair_line_type or len(lines) != 1 or lines.quality_unit_ids != repair.quality_c_unit_id
                    or move.product_id != repair.product_id or move.company_id != repair.company_id
                    or move.location_id != repair.location_id or move.location_dest_id != repair.location_id
                    or lines.lot_id != repair.lot_id or lines.owner_id or lines.package_id or lines.result_package_id
                    or not isclose(lines.quantity_product_uom, 1, abs_tol=1e-9)):
                raise UserError(_('Рух має підтверджувати саме один призначений фізичний ID у карантині.'))
        with phase(self.env.cr, "CRepairMove.super._action_done"):
            return super()._action_done(cancel_backorder=cancel_backorder)

    def _quality_verify_residual_source(self, source, scope):
        if self.repair_id.quality_c_alert_id:
            root = self.repair_id.quality_c_check_id
            return root._assignment_verify_residual(source, scope)
        return super()._quality_verify_residual_source(source, scope)


class CRepairUnit(models.Model):
    _inherit = 'quality.production.unit'

    def _check_stock_selection(self, move, line=False):
        repair = move.repair_id
        if not repair.quality_c_alert_id or not repair_internal(self.env):
            return super()._check_stock_selection(move, line)
        self.ensure_one()
        repair._c_scope(live=True)
        if (repair.quality_c_unit_id != self or move.product_id != self.product_id or move.company_id != self.company_id
                or move.location_id != repair.location_id or move.location_dest_id != repair.location_id
                or not line or line.lot_id != self.lot_id or line.quality_unit_ids != self
                or not isclose(line.quantity_product_uom, 1, abs_tol=1e-9)):
            raise UserError(_('Ремонт C не може підмінити фізичний ID або його кількість.'))


class CRepairDisposition(models.Model):
    _inherit = 'quality.production.disposition'

    quality_c_repair_ids = fields.One2many('repair.order', 'quality_c_disposition_id', readonly=True)

    @api.depends('quality_c_repair_ids.quality_c_check_id.quality_assignment_disposition_id.released_qty',
                 'quality_c_repair_ids.quality_c_check_id.quality_assignment_disposition_id.disposed_qty',
                 'quality_c_repair_ids.quality_c_check_id.quality_assignment_disposition_id.accepted_deviation_qty')
    def _compute_processing(self):
        super()._compute_processing()
        for disposition in self:
            children = disposition.sudo().quality_c_repair_ids.quality_c_check_id.quality_assignment_disposition_id
            released, disposed = sum(children.mapped('released_qty')), sum(children.mapped('disposed_qty'))
            disposition.released_qty += released
            disposition.accepted_deviation_qty += sum(children.mapped('accepted_deviation_qty'))
            disposition.disposed_qty += disposed
            disposition.remaining_qty -= released + disposed
