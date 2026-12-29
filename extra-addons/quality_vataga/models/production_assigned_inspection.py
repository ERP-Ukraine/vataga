"""Explicit post-MO QC assignments over existing physical IDs and native Stock."""
from math import isclose

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .quality_alert import APPROVAL_GROUP
from .production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION, REASONS
from .production_release_plan import plan_production_release
from .production_release_stock import complete_partial_production_release
from .production_unit_identity import identity_context
from .production_unit_stock import prove_unit_quarantine, unit_allocation_context
from .stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION


ASSIGNMENT_CONTEXT = 'quality_vataga_assigned_inspection'
ASSIGNMENT_OPERATION = object()
ASSIGNMENT_FIELDS = {
    'quality_assignment_root_id', 'quality_assignment_scope', 'quality_assignment_unit_ids',
    'quality_assignment_inspector_id', 'quality_assignment_reason', 'quality_assignment_requested_by_id',
    'quality_assignment_state', 'quality_assignment_hold_id', 'quality_assignment_disposition_id',
    'quality_assignment_alert_id',
}


def assignment_internal(env):
    return env.context.get(ASSIGNMENT_CONTEXT) is ASSIGNMENT_OPERATION


def assignment_context(env):
    return {'allowed_company_ids': env.companies.ids, ASSIGNMENT_CONTEXT: ASSIGNMENT_OPERATION,
            QUARANTINE_CONTEXT: QUARANTINE_OPERATION}


def check_assignment_request(production):
    production.ensure_one()
    production.check_access_rights('read')
    production.check_access_rule('read')
    user = production.env.user
    if not (user.has_group('quality.group_quality_user') or user.has_group(APPROVAL_GROUP)):
        raise AccessError(_('Окремий контроль призначає ВТК або технічна рада.'))
    if (production.state != 'done' or not production.quality_unit_identity_enabled
            or not production.quality_disposition_ids or not production.quality_quarantine_point_ids
            or production.company_id not in production.env.companies
            or production.picking_type_id.warehouse_id.code != 'CAB'):
        raise UserError(_('Потрібне завершене поштучне MO на складі CAB із зафіксованим первинним розподілом ВТК.'))


def check_assignment_units(production, units):
    """Use the existing selection validator without creating any stock document."""
    if (not units or units - production.sudo()._quality_scope_units() or len(units.lot_id) != 1
            or units.product_id != production.product_id or units.company_id != production.company_id):
        raise UserError(_('Відскануйте існуючі вироби одного товару, MO та спільної партії.'))
    warehouse = production.picking_type_id.warehouse_id
    probe = production.env['stock.move'].new({
        'product_id': production.product_id.id, 'company_id': production.company_id.id,
        'location_id': warehouse.lot_stock_id.id,
        'location_dest_id': production._quality_quarantine_location().id})
    for unit in units:
        source = unit._check_stock_selection(probe)
        if source.owner_id or source.result_package_id:
            raise UserError(_('Окремий контроль потребує залишку без стороннього власника та пакування.'))


class ProductionAssignedInspection(models.Model):
    _inherit = 'mrp.production'

    quality_assigned_check_ids = fields.One2many('quality.check', 'production_id',
        domain=[('quality_assignment_root_id', '!=', False)], readonly=True, string='Окремі перевірки ВТК',
        groups='quality.group_quality_user,quality_vataga.group_quality_production_master,quality_vataga.group_quality_production_executor')

    @timed
    def _quality_matrix_checks(self):
        return super()._quality_matrix_checks().filtered(lambda check: not check.quality_assignment_root_id)

    def action_assign_quality_inspection(self):
        check_assignment_request(self)
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.production.inspection.request',
                'view_mode': 'form', 'target': 'new', 'name': _('Призначити окремий контроль'),
                'context': {'default_production_id': self.id}}

    def action_open_assigned_inspections(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.env['quality.check'].check_access_rights('read')
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.check', 'view_mode': 'tree,form',
                'name': _('Окремі перевірки ВТК'), 'domain': [('id', 'in', self.quality_assigned_check_ids.ids)]}


class AssignedInspectionRequest(models.TransientModel):
    _name = 'quality.production.inspection.request'
    _inherit = 'barcodes.barcode_events_mixin'
    _description = 'Призначення окремого контролю існуючих виробів'

    production_id = fields.Many2one('mrp.production', required=True, readonly=True)
    inspector_id = fields.Many2one('res.users', required=True, string='Призначений інспектор',
                                  default=lambda self: self.env.user)
    reason = fields.Text(required=True, string='Підстава окремої перевірки')
    code = fields.Char(string='Код етикетки')
    unit_ids = fields.Many2many('quality.production.unit', 'quality_inspection_request_unit_rel',
                              'request_id', 'unit_id', readonly=True, string='Відскановані вироби')
    assigned_check_id = fields.Many2one('quality.check', readonly=True)

    def _add_code(self, code):
        self.ensure_one()
        check_assignment_request(self.production_id)
        if self.assigned_check_id:
            raise UserError(_('Призначення вже створено.'))
        if not isinstance(code, str) or not code.strip():
            raise UserError(_('Відскануйте код виробу.'))
        unit = self.env['quality.production.unit'].search([('code', '=', code.strip())])
        selected = self.unit_ids | unit
        if not unit:
            raise UserError(_('Невідомий код виробу.'))
        check_assignment_units(self.production_id, selected)
        self.unit_ids = [Command.set(selected.ids)]
        self.code = False

    def on_barcode_scanned(self, barcode):
        self._add_code(barcode)

    def action_add_code(self):
        self._add_code(self.code)
        return self._request_action()

    def _request_action(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new', 'name': _('Призначити окремий контроль')}

    def action_assign(self):
        self.ensure_one()
        check_assignment_request(self.production_id)
        # A touch gives concurrent calls the normal Odoo serialization retry.
        self.write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        if self.assigned_check_id:
            return self.assigned_check_id._assignment_action()
        production, inspector = self.production_id, self.inspector_id
        if (not (self.reason or '').strip() or not inspector.active or inspector.share
                or not inspector.has_group('quality.group_quality_user')
                or production.company_id not in inspector.company_ids):
            raise UserError(_('Вкажіть причину та активного інспектора ВТК цієї компанії.'))
        check_assignment_units(production, self.unit_ids)
        points = production.quality_quarantine_point_ids
        checks = self.env['quality.check'].with_context(assignment_context(self.env)).create([
            {'production_id': production.id, 'product_id': production.product_id.id,
             'company_id': production.company_id.id, 'lot_id': self.unit_ids.lot_id.id,
             'point_id': point.id, 'team_id': point.team_id.id, 'test_type_id': point.test_type_id.id,
             'workorder_id': False, 'quality_state': 'none'} for point in points.sorted('id')])
        root = checks[:1]
        scope = {'production_id': production.id, 'company_id': production.company_id.id,
                 'product_id': production.product_id.id, 'lot_id': self.unit_ids.lot_id.id,
                 'unit_ids': sorted(self.unit_ids.ids), 'point_ids': sorted(points.ids),
                 'check_ids': sorted(checks.ids), 'inspector_id': inspector.id,
                 'requested_by_id': self.env.uid, 'reason': self.reason.strip()}
        root.write({'quality_assignment_scope': scope, 'quality_assignment_unit_ids': [Command.set(self.unit_ids.ids)],
                    'quality_assignment_inspector_id': inspector.id, 'quality_assignment_reason': self.reason.strip(),
                    'quality_assignment_requested_by_id': self.env.uid, 'quality_assignment_state': 'requested'})
        checks.write({'quality_assignment_root_id': root.id})
        # The coordinator may have more active companies than the inspector.
        # Validate the assignee in the already verified source company only.
        for check in checks.with_user(inspector).with_context(allowed_company_ids=production.company_id.ids):
            check.check_access_rights('read')
            check.check_access_rights('write')
            check.check_access_rule('read')
            check.check_access_rule('write')
        self.assigned_check_id = root
        root.message_post(body=_('Окремий контроль призначено: %(reason)s. Рухів запасу ще немає.', reason=self.reason.strip()))
        return root._assignment_action()


class AssignedQualityCheck(models.Model):
    _inherit = 'quality.check'

    quality_assignment_root_id = fields.Many2one('quality.check', readonly=True, copy=False,
                                               check_company=True, ondelete='restrict', string='Окремий контроль')
    quality_assignment_scope = fields.Json(readonly=True, copy=False)
    quality_assignment_unit_ids = fields.Many2many('quality.production.unit', 'quality_assignment_unit_rel',
        'check_id', 'unit_id', readonly=True, copy=False, string='Призначені фізичні вироби')
    quality_assignment_inspector_id = fields.Many2one('res.users', readonly=True, copy=False, string='Призначений інспектор')
    quality_assignment_requested_by_id = fields.Many2one('res.users', readonly=True, copy=False, string='Призначив')
    quality_assignment_reason = fields.Text(readonly=True, copy=False, string='Підстава окремої перевірки')
    quality_assignment_state = fields.Selection([('requested', 'Очікує ізоляції'), ('held', 'Контроль у карантині'),
        ('processed', 'Розподіл зафіксовано')], readonly=True, copy=False, string='Обробка призначення')
    quality_assignment_hold_id = fields.Many2one('stock.picking', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Ізоляція для контролю')
    quality_assignment_disposition_id = fields.Many2one('quality.production.disposition', readonly=True,
        copy=False, check_company=True, ondelete='restrict', string='Результат окремого контролю')
    quality_assignment_alert_id = fields.Many2one('quality.alert', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Сповіщення окремого контролю')

    @api.model_create_multi
    def create(self, vals_list):
        if not assignment_internal(self.env):
            if any(any(vals.get(name) for name in ASSIGNMENT_FIELDS) for vals in vals_list):
                raise AccessError(_('Окремий контроль створює лише явне призначення.'))
            vals_list = [dict(vals, **{name: [Command.clear()] if name == 'quality_assignment_unit_ids' else False
                                     for name in ASSIGNMENT_FIELDS}) for vals in vals_list]
        return super().create(vals_list)

    def _assignment_action(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.check', 'res_id': self.id, 'view_mode': 'form'}

    def _assignment_checks(self):
        self.ensure_one()
        return self.search([('quality_assignment_root_id', '=', self.id)], order='id')

    def _assignment_lock(self):
        self.ensure_one()
        production = self.sudo().production_id
        production.write({'write_date': fields.Datetime.now()})
        production.flush_recordset(['write_date'])
        self.sudo().with_context(assignment_context(self.env)).write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        self.invalidate_recordset()

    def _assignment_validate(self):
        self.ensure_one()
        scope, production = self.quality_assignment_scope or {}, self.production_id
        checks = self._assignment_checks()
        if (self.quality_assignment_root_id != self or not self.quality_assignment_state
                or production.state != 'done' or (not production.quality_unit_identity_enabled
                    and not (self.quality_c_repair_id.quality_native_alert_id and not self.quality_c_repair_id.quality_c_unit_id
                        and scope.get('quantity') == self.quality_c_repair_id.product_qty == 1))
                or production.company_id not in self.env.companies
                or scope.get('production_id') != production.id or scope.get('company_id') != self.company_id.id
                or scope.get('product_id') != self.product_id.id or scope.get('lot_id') != self.lot_id.id
                or scope.get('unit_ids') != sorted(self.quality_assignment_unit_ids.ids)
                or scope.get('check_ids') != sorted(checks.ids) or scope.get('point_ids') != sorted(checks.point_id.ids)
                or len(checks) != len(checks.point_id)
                or scope.get('inspector_id') != self.quality_assignment_inspector_id.id
                or scope.get('requested_by_id') != self.quality_assignment_requested_by_id.id
                or scope.get('reason') != self.quality_assignment_reason
                or any(check.production_id != production or check.company_id != self.company_id
                       or check.product_id != self.product_id or check.lot_id != self.lot_id
                       or check.workorder_id or check.picking_id or check.component_id or check.move_line_id
                       or check.x_control_stage != 'in_process' or not check.measurement_matrix_required for check in checks)):
            raise UserError(_('Призначення або його незмінний обсяг не підтверджено.'))
        return checks

    def _assignment_inspector(self):
        root = self.quality_assignment_root_id
        root.sudo()._assignment_validate()
        if (root.quality_assignment_state != 'held' or root.quality_assignment_inspector_id != self.env.user
                or not self.env.user.has_group('quality.group_quality_user')):
            raise AccessError(_('Контроль ізольованих виробів виконує лише призначений інспектор ВТК.'))

    def action_isolate_assigned_units(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        root = self.quality_assignment_root_id
        if not root or not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Ізолювати призначені вироби може працівник складу.'))
        root._assignment_lock()
        root.sudo()._assignment_validate()
        if root.quality_assignment_hold_id:
            return {'type': 'ir.actions.act_window', 'res_model': 'stock.picking',
                    'res_id': root.quality_assignment_hold_id.id, 'view_mode': 'form'}
        if root.quality_assignment_state != 'requested':
            raise UserError(_('Це призначення вже обробляється.'))
        units, production = root.sudo().quality_assignment_unit_ids, root.production_id
        units._lock_stock_identity()
        check_assignment_units(production, units)
        warehouse = production.picking_type_id.warehouse_id
        context = assignment_context(self.env)
        picking = self.env['stock.picking'].with_context(context).create({
            'picking_type_id': warehouse.int_type_id.id, 'company_id': production.company_id.id,
            'location_id': warehouse.lot_stock_id.id, 'location_dest_id': production._quality_quarantine_location().id,
            'origin': '%s — %s' % (production.name, root.name)})
        for unit in units.sorted('id'):
            move = self.env['stock.move'].with_context(context).create({
                'name': picking.origin, 'origin': picking.origin, 'picking_id': picking.id,
                'picking_type_id': warehouse.int_type_id.id, 'company_id': production.company_id.id,
                'product_id': production.product_id.id, 'product_uom': self.env.ref('uom.product_uom_unit').id,
                'product_uom_qty': 1, 'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id, 'quality_assignment_check_id': root.id})
            move._action_confirm(merge=False)
            move.select_physical_unit(unit.code)
        picking.with_context(cancel_backorder=True)._action_done()
        root.sudo().with_context(context).write({'quality_assignment_hold_id': picking.id,
                                                'quality_assignment_state': 'held'})
        root.sudo()._assignment_sources()
        self.env['mail.activity'].sudo().create({
            'res_model_id': self.env['ir.model']._get_id('quality.check'), 'res_id': root.id,
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
            'user_id': root.quality_assignment_inspector_id.id,
            'summary': _('Окремий поштучний контроль'), 'note': root.quality_assignment_reason})
        root.message_post(body=_('Вироби ізольовано стандартним переміщенням %s. Первинні QC збережено.', picking.name))
        return {'type': 'ir.actions.act_window', 'res_model': 'stock.picking', 'res_id': picking.id, 'view_mode': 'form'}

    def _assignment_sources(self):
        self.ensure_one()
        self._assignment_validate()
        picking, units = self.quality_assignment_hold_id, self.quality_assignment_unit_ids
        moves = picking.move_ids
        lines = moves.move_line_ids.filtered(lambda line: line.quantity > 0)
        if (not picking or picking.state != 'done' or len(moves) != len(units) or len(lines) != len(units)
                or moves.quality_assignment_check_id != self or lines.quality_unit_ids != units
                or any(move.state != 'done' or move.product_id != self.product_id for move in moves)
                or any(line.state != 'done' or len(line.quality_unit_ids) != 1 or line.lot_id != self.lot_id
                       or line.company_id != self.company_id or line.product_id != self.product_id
                       or line.owner_id or line.result_package_id or line.package_id
                       or line.location_dest_id != self.production_id._quality_quarantine_location()
                       or not isclose(line.product_uom_id._compute_quantity(line.quantity,
                           self.env.ref('uom.product_uom_unit'), round=False), 1, abs_tol=1e-9) for line in lines)):
            raise UserError(_('Немає повного нативного доказу ізоляції призначених ID.'))
        sources = []
        for line in lines.sorted('id'):
            sources.append(dict(id=line.id, move_id=line.move_id.id, company_id=line.company_id.id,
                product_id=line.product_id.id, lot_id=line.lot_id.id, package_id=False, owner_id=False,
                quantity=1, exclusive=False, partial_representable=True, **prove_unit_quarantine(self.env, line)))
        return moves, lines, sources

    def _assignment_finalize(self):
        self.ensure_one()
        self._assignment_lock()
        checks = self._assignment_validate()
        if self.quality_assignment_disposition_id:
            return
        moves, lines, sources = self._assignment_sources()
        facts = []
        for check in checks:
            structure = True
            try:
                check._validate_measurement_sample_structure()
            except ValidationError:
                structure = False
            facts.append({'id': check.id, 'point_id': check.point_id.id, 'lot_id': check.lot_id.id,
                'state': check.quality_state, 'automatic_count': check.automatic_sample_count,
                'structure_valid': structure, 'equipment_complete': check.equipment_selection_complete,
                'samples': [{'id': row.id, 'unit_id': row.unit_id.id, 'result': row.sample_result,
                             'complete': row.is_complete} for row in check.sample_ids]})
        unit_sources = [{'id': unit.id, 'lot_id': unit.lot_id.id, 'source_id': line.id,
                         'state': 'quarantine' if unit.state == 'active' and unit._current_stock_line() == line else unit.state}
                        for line in lines for unit in line.quality_unit_ids]
        plan = plan_production_release(sources, facts, self.quality_assignment_scope['point_ids'],
            self.product_id.tracking, unit_sources=(unit_sources if self.production_id.quality_unit_identity_enabled else None),
            require_unit_identity=self.production_id.quality_unit_identity_enabled,
            require_stock_unit_proof=self.production_id.quality_unit_identity_enabled)
        if not plan['ready']:
            self._assignment_ensure_alert()
            if all(check.quality_state in ('pass', 'fail') for check in checks):
                self.message_post(body=_('Окремий контроль завершено, але випуск утримано: %s',
                    '\n'.join(REASONS[reason] for reason in plan['reasons'])))
            return
        context = assignment_context(self.env)
        releases = self.env['stock.move'].with_context(context).create([{
            'name': self.name, 'origin': '%s — %s' % (self.production_id.name, self.name),
            'company_id': self.company_id.id, 'product_id': self.product_id.id,
            'product_uom': self.env.ref('uom.product_uom_unit').id, 'product_uom_qty': 1,
            'picking_type_id': self.production_id.picking_type_id.warehouse_id.int_type_id.id,
            'location_id': move.location_dest_id.id,
            'location_dest_id': self.production_id.picking_type_id.warehouse_id.lot_stock_id.id,
            'quality_held_move_id': move.id} for move in moves])
        if plan['allocations']:
            complete_partial_production_release(releases, plan['allocations'])
        for source_id, identifiers in plan.get('unit_allocations', {}).items():
            if not identifiers:
                continue
            source = lines.browse(source_id)
            released = releases.filtered(lambda move: move.quality_held_move_id == source.move_id
                                         and move.state == 'done').move_line_ids.filtered(lambda line: line.quantity > 0)
            units = self.quality_assignment_unit_ids.filtered(lambda unit: unit.id in identifiers)
            if len(released) != 1 or len(units) != 1 or units._current_stock_line() != source:
                raise UserError(_('Випуск не відповідає конкретному призначеному ID.'))
            released.with_context(unit_allocation_context(self.env, quarantine=True)).write({'quality_unit_ids': [Command.set(units.ids)]})
            units.with_context(identity_context(self.env)).write({'current_line_id': released.id})
        context.update({PRODUCTION_DISPOSITION_CONTEXT: PRODUCTION_DISPOSITION_OPERATION})
        disposition = self.env['quality.production.disposition'].with_context(context).create({
            'inspection_check_id': self.id, 'check_ids': [Command.set(checks.ids)],
            'source_move_ids': [Command.set(moves.ids)], 'release_move_ids': [Command.set(releases.ids)],
            'produced_qty': plan['produced'], 'good_qty': plan['good'], 'bad_qty': plan['bad'],
            'unidentified_qty': plan['unidentified'], 'decided_by_id': self.env.uid,
            'snapshot': {'sources': sources, 'checks': facts, 'unit_sources': unit_sources, 'plan': plan}})
        self.with_context(context).write({'quality_assignment_disposition_id': disposition.id,
                                         'quality_assignment_state': 'processed'})
        self._assignment_ensure_alert()
        self.message_post(body=_('Окремий контроль: перевірено %(total)s, випущено %(good)s, утримано %(bad)s. Первинний розподіл MO збережено.',
                                total=plan['produced'], good=plan['good'], bad=plan['bad']))

    def action_retry_native_repair_distribution(self):
        """Retry existing stock allocation without rewriting completed QC facts."""
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if self.quality_assignment_root_id != self or not self.quality_c_repair_id.quality_native_alert_id:
            raise UserError(_('Повторний розподіл доступний у головній перевірці звичайного ремонту.'))
        if (self.quality_assignment_inspector_id != self.env.user
                or not self.env.user.has_group('quality.group_quality_user')):
            raise AccessError(_('Повторний розподіл виконує лише призначений інспектор ВТК.'))
        self._assignment_lock()
        if self.quality_assignment_disposition_id:
            return True
        self._assignment_inspector()
        if any(check.quality_state not in ('pass', 'fail') for check in self._assignment_validate()):
            raise UserError(_('Спочатку завершіть усі обов’язкові контрольні точки ремонту.'))
        # Same automatic B-release authority as write(quality_state) below,
        # after the exact assigned inspector and immutable scope were checked.
        self.sudo()._assignment_finalize()
        return True

    def _get_in_process_sample_quantity(self):
        self.ensure_one()
        root = self.quality_assignment_root_id
        if not root:
            return super()._get_in_process_sample_quantity()
        root.sudo()._assignment_validate()
        if root.quality_assignment_state == 'requested':
            return 0, _('Спочатку ізолюйте призначені вироби стандартним переміщенням.')
        root.sudo()._assignment_sources()
        return root._assignment_quantity(), False

    def _assignment_quantity(self):
        self.ensure_one()
        repair = self.quality_c_repair_id
        if repair.quality_native_alert_id and not repair.quality_c_unit_id:
            if repair.product_qty != 1:
                raise UserError(_('Повторний контроль має відповідати одному фактично відремонтованому виробу.'))
            return 1  # Native Repair stores Float; matrix row counts are integers.
        return len(self.quality_assignment_unit_ids)

    @api.depends('quality_assignment_root_id.quality_assignment_unit_ids')
    def _compute_operation_product_quantity(self):
        return super()._compute_operation_product_quantity()

    def _get_operation_product_quantity_source(self):
        self.ensure_one()
        root = self.quality_assignment_root_id
        if not root:
            return super()._get_operation_product_quantity_source()
        root.sudo()._assignment_validate()
        piece = self.env.ref('uom.product_uom_unit')
        # This existing display helper must describe the inspection scope,
        # not the whole closed MO. Native qty_line/Stock are unchanged.
        return root._assignment_quantity(), piece, piece

    def _unit_source_disposition_frozen(self):
        return not self.quality_assignment_root_id and super()._unit_source_disposition_frozen()

    def _quality_result_used_in_initial_release(self):
        return not self.quality_assignment_root_id and super()._quality_result_used_in_initial_release()

    def _ensure_measurement_editable(self, *args, **kwargs):
        for check in self.filtered('quality_assignment_root_id'):
            check._assignment_inspector()
        return super()._ensure_measurement_editable(*args, **kwargs)

    def write(self, vals):
        if ASSIGNMENT_FIELDS & vals.keys() and not assignment_internal(self.env):
            raise AccessError(_('Обсяг, учасники та документи призначеного контролю незмінні.'))
        assigned = self.filtered('quality_assignment_root_id')
        roots = assigned.quality_assignment_root_id
        binding = {'production_id', 'workorder_id', 'product_id', 'company_id', 'point_id', 'lot_id',
                   'picking_id', 'component_id', 'move_line_id', 'test_type_id', 'measure_on'}
        if assigned and (binding & vals.keys()):
            for check in assigned:
                for name in binding & vals.keys():
                    field = check._fields[name]
                    current = check[name].id if field.type == 'many2one' else check[name]
                    if current != (vals[name] or False):
                        raise UserError(_('Не можна підмінити призначену перевірку або її план.'))
        if 'quality_state' in vals and assigned:
            for root in roots.sorted('id'):
                root._assignment_lock()
            for check in assigned:
                check._assignment_inspector()
                if check.quality_state != 'none' and vals['quality_state'] != check.quality_state:
                    raise UserError(_('Результат завершеної призначеної QC зберігається.'))
        result = super().write(vals)
        if vals.get('quality_state') in ('pass', 'fail'):
            # This is the existing automatic B release authority of a completed
            # QC, after the assigned inspector and exact scope were checked.
            for root in roots.sudo().sorted('id'):
                root._assignment_finalize()
        return result


class AssignedInspectionUnits(models.Model):
    _inherit = 'quality.production.unit'

    @api.model
    def _for_check(self, check, create=False):
        root = check.quality_assignment_root_id
        if not root:
            return super()._for_check(check, create=create)
        root.sudo()._assignment_validate()
        units = root.sudo().quality_assignment_unit_ids
        if (root.quality_assignment_state != 'held' or check not in root.sudo()._assignment_checks()
                or len(units) != check.automatic_sample_count or len(check.sample_ids) != len(units)
                or check.automatic_sample_lot_id != units.lot_id or any(unit.state != 'active' for unit in units)):
            raise UserError(_('Немає повного набору ізольованих ID для цієї призначеної QC.'))
        root.sudo()._assignment_sources()
        return units


class AssignedInspectionMove(models.Model):
    _inherit = 'stock.move'

    quality_assignment_check_id = fields.Many2one('quality.check', readonly=True, copy=False,
        ondelete='restrict', check_company=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not assignment_internal(self.env):
            if (any(vals.get('quality_assignment_check_id') for vals in vals_list)
                    or self.default_get(['quality_assignment_check_id']).get('quality_assignment_check_id')):
                raise AccessError(_('Рух ізоляції створюється лише призначеним контролем.'))
            vals_list = [dict(vals, quality_assignment_check_id=False) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_assignment_check_id' in vals and any(
                move.quality_assignment_check_id.id != (vals['quality_assignment_check_id'] or False) for move in self):
            raise AccessError(_('Складське джерело призначеного контролю незмінне.'))
        return super().write(vals)

    def _quality_verify_residual_source(self, source, scope):
        self.ensure_one()
        if self.quality_assignment_check_id:
            return self.quality_assignment_check_id._assignment_verify_residual(source, scope)
        return super()._quality_verify_residual_source(source, scope)


class AssignedInspectionLine(models.Model):
    _inherit = 'stock.move.line'

    def _check_unit_allocation(self):
        result = super()._check_unit_allocation()
        for line in self.filtered(lambda item: item.move_id.quality_assignment_check_id and item.quantity > 0):
            root = line.move_id.quality_assignment_check_id
            if not line.quality_unit_ids or line.quality_unit_ids - root.quality_assignment_unit_ids:
                raise UserError(_('Ізоляція не може підмінити призначений фізичний ID.'))
        return result
