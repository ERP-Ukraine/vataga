"""MRB-authorized investigation of actual consumed component lots.

Stock remains authoritative. Identified manufactured components reuse the
existing assigned-inspection engine; ordinary supplier lots use native QC.
"""
from math import isclose
from markupsafe import Markup

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .component_recall_plan import plan_component_recall
from .quality_alert import APPROVAL_GROUP, BOARD_STAGE_XMLIDS
from .stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION


RECALL_CONTEXT = 'quality_vataga_component_recall'
RECALL_OPERATION = object()
CHECK_FIELDS = {'quality_component_request_id', 'quality_component_root_id', 'quality_component_scope',
                'quality_component_hold_id', 'quality_component_release_ids'}


def recall_internal(env):
    return env.context.get(RECALL_CONTEXT) is RECALL_OPERATION


def recall_context(env):
    return dict(env.context, **{RECALL_CONTEXT: RECALL_OPERATION,
                               QUARANTINE_CONTEXT: QUARANTINE_OPERATION})


class ComponentRecallAlert(models.Model):
    _inherit = 'quality.alert'

    decision_type = fields.Selection(selection_add=[('component_control', 'Контроль підозрілої партії компонентів')])
    quality_component_proposal = fields.Json(readonly=True, copy=False)
    quality_component_can_prepare = fields.Boolean(compute='_compute_component_presentation')
    quality_component_evidence_text = fields.Text(compute='_compute_component_presentation', string='Обсяг та винятки')
    quality_component_check_ids = fields.One2many('quality.check', 'quality_component_alert_id',
                                                 string='Контроль компонентів', readonly=True)

    @api.depends_context('uid')
    @api.depends('quality_component_proposal', 'is_approved', 'stage_id', 'check_id.production_id',
                 'production_residual_operation_ids', 'production_d_requested_at', 'production_current_decision_id',
                 'quality_component_check_ids.quality_state', 'quality_component_check_ids.quality_component_release_ids')
    def _compute_component_presentation(self):
        for alert in self:
            case = alert.sudo()
            production = case.production_case_mo_id or case.check_id.production_id
            alert.quality_component_can_prepare = bool(self.env.user.has_group('quality.group_quality_manager')
                and case.is_board_analysis_stage and not case.is_approved and not case._quality_mrb_executed()
                and not case.production_current_decision_id and production.state == 'done'
                and production.company_id in self.env.companies and production.picking_type_id.warehouse_id.code == 'CAB'
                and production.move_raw_ids.move_line_ids.filtered(lambda row: row.state == 'done' and row.lot_id and row.quantity > 0)
                and not case.incoming_hold_id)
            scope = case.quality_component_proposal or {}
            if not scope:
                alert.quality_component_evidence_text = False
                continue
            component = self.env['product.product'].sudo().browse(scope['product_id'])
            lot = self.env['stock.lot'].sudo().browse(scope['lot_id'])
            receipt_names = self.env['stock.move.line'].sudo().browse(scope['supplier_receipt_line_ids']).picking_id.mapped('name')
            proven_names = self.env['stock.move.line'].sudo().browse(scope.get('proven_supplier_receipt_line_ids', [])).picking_id.mapped('name')
            reserved = sum(row['quantity'] for row in scope['excluded'] if row['reason'] == 'reserved')
            alert.quality_component_evidence_text = _(
                'MO: %(mo)s\nКомпонент: %(product)s\nПартія / SN: %(lot)s\n'
                'Фактично спожито: %(consumed)s; не відновлюється.\n'
                'Погоджений вільний залишок на складі CAB: %(free)s шт.\n'
                'Виключено зарезервованих: %(reserved)s. Резерви не знімаються.\n'
                'Фізичних ID: %(units)s; обов’язкових QCP: %(points)s.\n'
                'Інші розташування та віртуальні зустрічні записи не переміщуються.\n'
                'Нативні зв’язки з надходженнями: %(proved)s.\n'
                'Документи постачальника цієї партії: %(receipts)s. Це фактичні надходження того самого lot ID, '
                'не вигаданий розподіл конкретного споживання між постачальниками.',
                mo=production.display_name, product=component.display_name, lot=lot.display_name,
                consumed=scope['consumption_proof']['quantity'], free=scope['quantity'], reserved=reserved,
                units=len(scope['unit_ids']), points=len(scope['point_ids']),
                receipts=', '.join(receipt_names) or _('не доведено'),
                proved=', '.join(proven_names) or _('не доведено; лише кандидати'))
            # Existing narrowly scoped C roles do not gain generic component-QC
            # or Stock access. Expose only this already-authorized case's audit
            # summary; full native linked forms retain their original ACLs.
            for root in case.quality_component_check_ids.filtered('quality_component_request_id'):
                checks = root._assignment_checks() if root.quality_assignment_root_id else root._component_checks()
                summary = ', '.join('%s: %s' % (check.display_name, check.quality_state) for check in checks)
                held = root.quality_assignment_hold_id or root.quality_component_hold_id
                released = root.quality_assignment_disposition_id.release_move_ids.picking_id or root.quality_component_release_ids
                alert.quality_component_evidence_text += _('\nКонтроль: %(checks)s\nІзоляція: %(held)s; приймання: %(released)s.',
                    checks=summary, held=held.display_name or _('очікує'),
                    released=', '.join(released.mapped('name')) or _('не виконано'))

    @api.model_create_multi
    def create(self, vals_list):
        if not recall_internal(self.env):
            if any(vals.get('quality_component_proposal') for vals in vals_list):
                raise AccessError(_('Обсяг компонентів визначає лише підтверджений підбір зі споживання MO.'))
            vals_list = [dict(vals, quality_component_proposal=False) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_component_proposal' in vals and not recall_internal(self.env):
            raise AccessError(_('Не можна підмінити доказаний обсяг контролю компонентів.'))
        return super().write(vals)

    def _component_production(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self._check_incoming_board_action()
        case = self.sudo()
        production = case.production_case_mo_id or case.check_id.production_id
        if (not production or production.state != 'done' or production.company_id != self.company_id
                or production.company_id not in self.env.companies
                or production.picking_type_id.warehouse_id.code != 'CAB'
                or not production._quality_quarantine_location()):
            raise UserError(_('Потрібне завершене виробниче MO на складі CAB із захищеним карантином.'))
        if self.env.su:
            return production  # private MRB snapshot, never a Stock executor
        actual = production.with_user(self.env.user)
        actual.check_access_rights('read')
        actual.check_access_rule('read')
        return actual

    def action_prepare_component_control(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.env.user.has_group('quality.group_quality_manager'):
            raise AccessError(_('Обсяг розслідування готує координатор Quality Manager.'))
        self._component_production()
        if not self.is_board_analysis_stage or self.is_approved or self._quality_mrb_executed():
            raise UserError(_('Спочатку поверніть невиконане рішення MRB до аналізу.'))
        return {'type': 'ir.actions.act_window', 'name': _('Фактично спожита партія компонентів'),
                'res_model': 'quality.component.control', 'view_mode': 'form', 'target': 'new',
                'context': {'default_alert_id': self.id}}

    def _component_points(self, product, warehouse, *, required=True):
        points = self.env['quality.point'].sudo().search([
            ('company_id', '=', self.company_id.id), ('x_control_stage', '=', 'in_process'),
            ('picking_type_ids', 'in', warehouse.int_type_id.ids), ('operation_id', '=', False),
            '|', ('product_ids', '=', False), ('product_ids', 'in', product.ids),
            '|', ('product_category_ids', '=', False), ('product_category_ids', 'parent_of', product.categ_id.id)])
        if not points and not required:
            return points
        if not points or any(point.test_type_id.technical_name not in ('passfail', 'measure')
                             or not (point.visual_sample_control_required or point.control_parameter_line_ids)
                             for point in points):
            raise UserError(_('Налаштуйте всі обов’язкові QCP компонентів для внутрішніх операцій складу CAB, '
                              'міжопераційний етап, без прив’язки до робочої операції.'))
        return points

    def _component_receipt_provenance(self, consumed):
        """Follow real same-SKU move ancestry; never infer an allocation by name."""
        pending, seen = consumed.sudo().move_id, self.env['stock.move'].sudo()
        proved = self.env['stock.move.line'].sudo()
        while pending:
            moves = pending - seen
            if not moves:
                break
            seen |= moves
            relevant = moves.filtered(lambda move: move.product_id == consumed.product_id
                                      and move.company_id == consumed.company_id and move.state == 'done')
            proved |= relevant.move_line_ids.filtered(lambda line: line.lot_id == consumed.lot_id
                and line.product_id == consumed.product_id and line.company_id == consumed.company_id
                and line.quantity > 0 and line.location_id.usage == 'supplier')
            pending = (relevant.move_orig_ids | relevant.origin_returned_move_id) - seen
        candidates = self.env['stock.move.line'].sudo().search([
            ('company_id', '=', consumed.company_id.id), ('product_id', '=', consumed.product_id.id),
            ('lot_id', '=', consumed.lot_id.id), ('state', '=', 'done'), ('quantity', '>', 0),
            ('location_id.usage', '=', 'supplier')])
        return {'supplier_receipt_line_ids': sorted(candidates.ids),
                'proven_supplier_receipt_line_ids': sorted(proved.ids),
                'supplier_provenance': 'native_move_graph' if proved else 'candidate_receipts_not_allocated'}

    def _component_plan(self, line):
        production = self._component_production()
        if (line not in production.move_raw_ids.move_line_ids or line.state != 'done'
                or line.quantity <= 0 or line.company_id != production.company_id
                or not line.lot_id or line.lot_id.product_id != line.product_id
                or line.lot_id.company_id != production.company_id
                or line.location_dest_id != production.production_location_id
                or line.product_id.type != 'product'):
            raise UserError(_('Оберіть справжній проведений рядок споживання компонента цього MO.'))
        warehouse = production.picking_type_id.warehouse_id
        product = line.product_id
        if product.uom_id != self.env.ref('uom.product_uom_unit'):
            raise UserError(_('Поточний поштучний контроль компонентів потребує одиниці «шт.».'))
        quants = self.env['stock.quant'].sudo().search([
            ('product_id', '=', product.id), ('lot_id', '=', line.lot_id.id), ('quantity', '!=', 0)])
        facts = [{'id': quant.id, 'company_id': quant.company_id.id, 'product_id': quant.product_id.id,
                  'lot_id': quant.lot_id.id, 'warehouse_id': quant.location_id.warehouse_id.id,
                  'location_id': quant.location_id.id, 'usage': quant.location_id.usage,
                  'quarantine': quant.location_id.quality_quarantine, 'quantity': quant.quantity,
                  'reserved_quantity': quant.reserved_quantity, 'owner_id': quant.owner_id.id,
                  'package_id': quant.package_id.id} for quant in quants]
        units = self.env['quality.production.unit'].sudo().search([
            ('company_id', '=', production.company_id.id), ('product_id', '=', product.id), ('lot_id', '=', line.lot_id.id)])
        unit_facts = []
        for unit in units:
            source = unit._current_stock_line()
            if source.location_dest_id not in quants.location_id or source.location_dest_id.usage != 'internal':
                continue
            reservations = self.env['stock.move.line'].sudo().search_count([
                ('quality_unit_ids', 'in', unit.ids), ('state', 'not in', ['done', 'cancel']), ('quantity', '>', 0)])
            unit_facts.append({'id': unit.id, 'company_id': unit.company_id.id, 'product_id': unit.product_id.id,
                               'lot_id': unit.lot_id.id, 'location_id': source.location_dest_id.id,
                               'owner_id': source.owner_id.id, 'package_id': source.result_package_id.id,
                               'state': unit.state, 'proven_line_id': source.id if source.state == 'done' else False,
                               'reserved': bool(reservations)})
        try:
            plan = plan_component_recall({
                'id': line.id, 'production_id': production.id, 'company_id': production.company_id.id,
                'warehouse_id': warehouse.id, 'product_id': product.id, 'lot_id': line.lot_id.id,
                'state': line.state, 'quantity': line.quantity_product_uom, 'tracking': product.tracking,
                'unit_controlled': bool(product.sudo().quality_unit_identity_control)}, facts, unit_facts)
        except ValueError as error:
            raise UserError(_('Немає безпечного залишку підозрілих компонентів: %s', str(error))) from error
        if not isclose(plan['quantity'], round(plan['quantity']), abs_tol=1e-9):
            raise UserError(_('Залишок не є цілою фактичною кількістю деталей.'))
        selected = units.browse(plan['unit_ids'])
        if selected:
            if any(row['owner_id'] or row['package_id'] for row in plan['sources']):
                raise UserError(_('Наявний призначений поштучний контроль не підтримує стороннього власника '
                                  'або пакування; обсяг утримано без зміни простежуваності.'))
            points = self.env['quality.point']
            for origin in selected.production_id:
                if origin.state != 'done' or not origin.quality_disposition_ids or not origin.quality_quarantine_point_ids:
                    raise UserError(_('Фізичні компоненти потребують завершеного первинного розподілу ВТК.'))
                points |= origin.quality_quarantine_point_ids
        else:
            self.env['quality.check']._component_check_quants(dict(plan,
                quarantine_id=production._quality_quarantine_location().id), empty=True)
            points = self._component_points(product, warehouse)
        return dict(plan, quarantine_id=production._quality_quarantine_location().id,
                    consumption_proof={'move_id': line.move_id.id, 'quantity': line.quantity_product_uom,
                        'source_id': line.location_id.id, 'destination_id': line.location_dest_id.id,
                        'uom_id': line.product_uom_id.id},
                    point_ids=sorted(points.ids), point_versions={str(point.id): str(point.write_date) for point in points},
                    **self._component_receipt_provenance(line))

    def _component_validate_proposal(self):
        # A narrowly appointed C master can read the case/MO without generic
        # Stock access. Only already-authorized immutable evidence is elevated.
        scope = self.sudo().quality_component_proposal or {}
        if not scope:
            raise UserError(_('Спочатку підготуйте обсяг кнопкою «Перевірити партію компонентів».'))
        production = self._component_production().sudo()
        line = self.env['stock.move.line'].sudo().browse(scope.get('consumption_line_id')).exists()
        inspector = self.env['res.users'].sudo().browse(scope.get('inspector_id')).exists()
        if (not line or line not in production.move_raw_ids.move_line_ids or line.state != 'done'
                or line.product_id.id != scope.get('product_id') or line.lot_id.id != scope.get('lot_id')
                or line.company_id != production.company_id or scope.get('production_id') != production.id
                or not inspector.active or inspector.share or not inspector.has_group('quality.group_quality_user')
                or self.company_id not in inspector.company_ids):
            raise UserError(_('Незмінне споживання або призначений інспектор більше не підтверджені.'))
        if scope.get('consumption_proof') != {
                'move_id': line.move_id.id, 'quantity': line.quantity_product_uom,
                'source_id': line.location_id.id, 'destination_id': line.location_dest_id.id,
                'uom_id': line.product_uom_id.id}:
            raise UserError(_('Первинний проведений рядок споживання змінився після підготовки.'))
        points = self.env['quality.point'].sudo().browse(scope.get('point_ids', [])).exists()
        if (not points or {str(point.id): str(point.write_date) for point in points} != scope.get('point_versions')):
            raise UserError(_('План компонентного контролю змінився. Поверніть рішення MRB на доопрацювання.'))
        return scope

    def _prepare_board_quarantine_approval(self):
        if self.decision_type == 'component_control':
            self._component_validate_proposal()
            if not self._quality_mrb_configured():
                raise UserError(_('Контроль компонентів потребує налаштованого колективного MRB.'))
            return {}
        return super()._prepare_board_quarantine_approval()

    def _quality_mrb_snapshot(self):
        result = super()._quality_mrb_snapshot()
        if self.decision_type == 'component_control':
            result['component_control'] = self._component_validate_proposal()
        return result

    def _quality_mrb_request_reason(self, snapshot):
        result = super()._quality_mrb_request_reason(snapshot)
        if snapshot.get('component_control'):
            result += Markup('<pre>%s</pre>') % self.sudo().quality_component_evidence_text
        return result

    def _quality_mrb_requires_root_cause(self):
        return self.decision_type != 'component_control' and super()._quality_mrb_requires_root_cause()

    def _quality_mrb_record_consensus(self):
        if self.decision_type != 'component_control':
            return super()._quality_mrb_record_consensus()

    def action_execute_component_control(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if (not self.env.user.has_group(APPROVAL_GROUP) or not self.env.user.has_group('stock.group_stock_user')
                or self.approval_user_id != self.env.user):
            raise AccessError(_('Ізолює призначений учасник MRB з правами Stock User.'))
        production = self._component_production()
        production.sudo().write({'write_date': fields.Datetime.now()})
        self._lock_board_records()
        self._quality_mrb_write_metadata({'write_date': fields.Datetime.now()})
        request = self.quality_mrb_request_id
        roots = self.env['quality.check'].search([('quality_component_request_id', '=', request.id)]) if request else self.env['quality.check']
        if roots:
            return roots._component_action()
        if (self.decision_type != 'component_control' or not self.is_approved
                or self.stage_id != self.env.ref(BOARD_STAGE_XMLIDS[2])
                or self.approved_by_id != self.env.user
                or (self.production_case_mo_id and self.production_route != 'board')):
            raise UserError(_('Потрібне повне погодження точної версії компонентного розслідування.'))
        request._quality_mrb_require_consensus()
        scope = self._component_validate_proposal()
        line = self.env['stock.move.line'].browse(scope['consumption_line_id'])
        line.lot_id.sudo().write({'write_date': fields.Datetime.now()})
        line.lot_id.flush_recordset(['write_date'])
        current = self._component_plan(line)
        if current != {key: value for key, value in scope.items() if key != 'inspector_id'}:
            raise UserError(_('Свободний залишок, резерв або план змінився після погодження. Рух не створено.'))
        with self.env.cr.savepoint():
            context = recall_context(self.env)
            if scope['unit_ids']:
                selected = self.env['quality.production.unit'].browse(scope['unit_ids'])
                for origin in selected.production_id.sorted('id'):
                    # Same proven unit IDs, same existing assigned inspection,
                    # no new identities and no cross-operation ordinal join.
                    wizard = self.env['quality.production.inspection.request'].create({
                        'production_id': origin.id, 'inspector_id': scope['inspector_id'],
                        'reason': self.decision_reason, 'unit_ids': [Command.set((selected & origin._quality_scope_units()).ids)]})
                    wizard.action_assign()
                    root = wizard.assigned_check_id
                    root.sudo().with_context(context).write({'quality_component_request_id': request.id,
                                                            'quality_component_alert_id': self.id})
                    root._assignment_checks().sudo().with_context(context).write({'quality_component_alert_id': self.id})
                    root.action_isolate_assigned_units()
                    roots |= root
            else:
                root = self.env['quality.check'].sudo().with_context(context)._component_create_checks(self, request, scope)
                root.with_user(self.env.user).with_context(context)._component_isolate()
                roots |= root
            request._quality_mrb_invalidate(_('Компонентне розслідування виконано: залишок ізольовано; '
                                              'потрібне нове окреме рішення щодо виробничого браку.'))
            self.message_post(body=_('MRB: створено окремий контроль компонентів. Первинні QC та випущені вироби не змінено.'))
            return roots._component_action()


class ComponentControlWizard(models.TransientModel):
    _name = 'quality.component.control'
    _description = 'Вибір фактично спожитої партії для MRB'

    alert_id = fields.Many2one('quality.alert', required=True, readonly=True)
    production_id = fields.Many2one(related='alert_id.check_id.production_id')
    consumption_line_id = fields.Many2one('stock.move.line', required=True, string='Проведене споживання',
        domain="[('move_id.raw_material_production_id', '=', production_id), ('state', '=', 'done'), ('lot_id', '!=', False)]")
    inspector_id = fields.Many2one('res.users', required=True, string='Інспектор ВТК', default=lambda self: self.env.user)
    reason = fields.Text(required=True, string='Причина підозри / розслідування')

    def action_prepare(self):
        self.ensure_one()
        self.alert_id.action_prepare_component_control()  # existing coordinator/record/state checks
        if not (self.reason or '').strip():
            raise UserError(_('Вкажіть причину підозри.'))
        scope = self.alert_id._component_plan(self.consumption_line_id)
        scope['inspector_id'] = self.inspector_id.id
        self.alert_id.with_context(recall_context(self.env)).write({
            'quality_component_proposal': scope, 'decision_type': 'component_control',
            'decision_reason': self.reason.strip()})
        self.alert_id._component_validate_proposal()
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.alert',
                'res_id': self.alert_id.id, 'view_mode': 'form'}


class ComponentQualityCheck(models.Model):
    _inherit = 'quality.check'

    quality_component_alert_id = fields.Many2one('quality.alert', string='Виробниче сповіщення', readonly=True, copy=False, ondelete='restrict', check_company=True)
    quality_component_request_id = fields.Many2one('approval.request', string='Погоджене розслідування MRB', readonly=True, copy=False, ondelete='restrict', check_company=True)
    quality_component_root_id = fields.Many2one('quality.check', string='Основна перевірка партії', readonly=True, copy=False, ondelete='restrict', check_company=True)
    quality_component_scope = fields.Json(readonly=True, copy=False)
    quality_component_hold_id = fields.Many2one('stock.picking', string='Ізоляція компонентів', readonly=True, copy=False, ondelete='restrict', check_company=True)
    quality_component_release_ids = fields.Many2many('stock.picking', 'quality_component_release_picking_rel',
        'check_id', 'picking_id', string='Приймання після контролю', readonly=True, copy=False, check_company=True)
    quality_component_can_release = fields.Boolean(compute='_compute_component_can_release')

    @api.depends_context('uid')
    @api.depends('quality_component_root_id', 'quality_component_hold_id', 'quality_component_release_ids',
                 'quality_state', 'quality_component_alert_id.quality_component_check_ids.quality_state')
    def _compute_component_can_release(self):
        for check in self:
            checks = check._component_checks() if check.quality_component_root_id == check else self.browse()
            check.quality_component_can_release = bool(checks and check.quality_component_hold_id
                and not check.quality_component_release_ids and all(item.quality_state == 'pass' for item in checks)
                and self.env.user.has_group('quality.group_quality_user')
                and self.env.user.has_group('stock.group_stock_user'))

    def _component_action(self):
        self.check_access_rights('read')
        self.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'name': _('Контроль компонентів MRB'),
                'res_model': 'quality.check', 'view_mode': 'form' if len(self) == 1 else 'tree,form',
                'res_id': self.id if len(self) == 1 else False, 'domain': [('id', 'in', self.ids)]}

    @api.model_create_multi
    def create(self, vals_list):
        names = CHECK_FIELDS | {'quality_component_alert_id'}
        if not recall_internal(self.env):
            if any(any(vals.get(key) for key in names) for vals in vals_list):
                raise AccessError(_('Компонентний контроль створює лише погоджене розслідування MRB.'))
            vals_list = [dict(vals, **{key: [Command.clear()] if key == 'quality_component_release_ids' else False
                                     for key in names}) for vals in vals_list]
        if recall_internal(self.env) or self.env.context.get(QUARANTINE_CONTEXT) is QUARANTINE_OPERATION:
            # Native Quality may generate internal picking QC during confirm.
            # The existing release executor deliberately replaces its context
            # with the private Stock token. Follow its real held-source link;
            # do not broaden or change that executor's warehouse permissions.
            vals_list = [vals for vals in vals_list if vals.get('quality_component_alert_id') or not (
                vals.get('picking_id') and (
                    self.env['stock.picking'].browse(vals['picking_id']).move_ids.quality_component_check_id
                    or self.env['stock.picking'].browse(vals['picking_id']).move_ids.quality_held_move_id.quality_component_check_id))]
        return super().create(vals_list)

    @api.model
    def _component_create_checks(self, alert, request, scope):
        if not recall_internal(self.env):
            raise AccessError(_('Потрібне підтверджене виконання MRB.'))
        checks = self.create([{'product_id': scope['product_id'], 'company_id': alert.company_id.id,
            'lot_id': scope['lot_id'], 'point_id': point.id, 'team_id': point.team_id.id,
            'test_type_id': point.test_type_id.id, 'quality_component_alert_id': alert.id}
            for point in self.env['quality.point'].browse(scope['point_ids']).sorted('id')])
        root = checks[:1]
        root.write({'quality_component_request_id': request.id, 'quality_component_scope': scope})
        checks.write({'quality_component_root_id': root.id})
        for check in checks.with_user(scope['inspector_id']).with_context(allowed_company_ids=alert.company_id.ids):
            check.check_access_rights('read')
            check.check_access_rights('write')
            check.check_access_rule('read')
            check.check_access_rule('write')
        return root

    def _component_checks(self):
        return self.search([('quality_component_root_id', '=', self.id)], order='id')

    def _component_inspector(self):
        root = self.quality_component_root_id
        if (root and (not root.quality_component_hold_id or root.quality_component_release_ids
                or root.quality_component_scope.get('inspector_id') != self.env.uid
                or not self.env.user.has_group('quality.group_quality_user'))):
            raise AccessError(_('Контроль ізольованих компонентів виконує призначений інспектор ВТК.'))
        if root:
            root.sudo()._component_prove_isolation()

    def _ensure_measurement_editable(self, *args, **kwargs):
        for check in self.filtered('quality_component_root_id'):
            check._component_inspector()
        return super()._ensure_measurement_editable(*args, **kwargs)

    def _get_in_process_sample_quantity(self):
        root = self.quality_component_root_id
        if not root:
            return super()._get_in_process_sample_quantity()
        if not root.quality_component_hold_id:
            return 0, _('Спочатку підтвердіть фактичну ізоляцію компонентів.')
        return int(root.quality_component_scope['quantity']), False

    def _get_operation_product_quantity_source(self):
        root = self.quality_component_root_id
        if not root:
            return super()._get_operation_product_quantity_source()
        piece = self.env.ref('uom.product_uom_unit')
        return root.quality_component_scope['quantity'], piece, piece

    def write(self, vals):
        if (CHECK_FIELDS | {'quality_component_alert_id'}) & vals.keys() and not recall_internal(self.env):
            raise AccessError(_('Джерело, обсяг і складські документи компонентної QC незмінні.'))
        managed = self.filtered('quality_component_root_id')
        binding = {'product_id', 'company_id', 'point_id', 'lot_id', 'production_id', 'workorder_id',
                   'picking_id', 'component_id', 'move_line_id', 'test_type_id', 'measure_on'}
        for check in managed:
            for key in binding & vals.keys():
                current = check[key].id if check._fields[key].type == 'many2one' else check[key]
                if current != (vals[key] or False):
                    raise UserError(_('Не можна підмінити компонент, партію або критерії контрольованої QC.'))
            if 'quality_state' in vals:
                check._component_inspector()
                if check.quality_state != 'none' and check.quality_state != vals['quality_state']:
                    raise UserError(_('Початковий результат компонентної QC зберігається.'))
                if vals['quality_state'] in ('pass', 'fail'):
                    count, _message = check._get_in_process_sample_quantity()
                    if len(check.sample_ids) != count or any(not row.is_complete for row in check.sample_ids):
                        raise UserError(_('Завершіть суцільний контроль усіх фактично ізольованих компонентів.'))
                    if vals['quality_state'] == 'fail' and not any(row.has_failure for row in check.sample_ids):
                        raise UserError(_('Спочатку зафіксуйте відхилення у матриці.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _component_keep_history(self):
        if self.filtered(lambda row: row.quality_component_root_id or row.quality_component_request_id):
            raise UserError(_('Історія MRB та контролю ізольованих компонентів не видаляється.'))
