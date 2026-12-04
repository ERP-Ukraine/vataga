"""Hand proven recall defects to the existing A decisions, never to a receipt.

Stock is authoritative; a hold is an immutable decision scope over a real
isolation line. Successful recall/assigned inspection keeps its original engine.
"""
from math import isclose
from uuid import uuid4

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .component_recall import recall_context, recall_internal
from .incoming_hold import incoming_context, internal
from .incoming_repair import repair_internal
from .production_release_stock import complete_partial_production_release
from .production_unit_stock import unit_allocation_context


class RecallDispositionCheck(models.Model):
    _inherit = 'quality.check'

    component_outcome = fields.Json(readonly=True, copy=False)
    component_bad_hold_ids = fields.One2many('quality.incoming.hold', 'component_root_id',
        string='Подальша обробка браку компонентів', readonly=True)
    component_can_process = fields.Boolean(compute='_compute_component_can_process')

    @api.depends_context('uid')
    @api.depends('quality_state', 'quality_component_alert_id.quality_component_check_ids.quality_state',
                 'component_outcome', 'quality_component_hold_id', 'quality_assignment_disposition_id')
    def _compute_component_can_process(self):
        for check in self:
            root = check.quality_component_root_id or check.quality_assignment_root_id
            checks = (root._assignment_checks() if root.quality_assignment_root_id else root._component_checks()) if root else self.browse()
            check.component_can_process = bool(root == check and check.quality_component_alert_id
                and not check.component_outcome and checks and all(row.quality_state in ('pass', 'fail') for row in checks)
                and any(row.quality_state == 'fail' for row in checks)
                and self.env.user.has_group('quality.group_quality_user')
                and self.env.user.has_group('stock.group_stock_user'))

    @api.model_create_multi
    def create(self, vals_list):
        if internal(self.env):
            # Native EE may generate stock QC while confirming a managed A
            # release. Its authoritative fresh repair/recall QC already exists.
            vals_list = [vals for vals in vals_list if vals.get('incoming_repair_disposition_id')
                or vals.get('quality_component_alert_id') or not (vals.get('picking_id')
                and self.env['stock.picking'].browse(vals['picking_id']).move_ids.quality_incoming_hold_id.component_root_id)]
        if not recall_internal(self.env):
            if any(vals.get('component_outcome') or vals.get('component_bad_hold_ids') for vals in vals_list):
                raise AccessError(_('Результат розподілу компонентів визначає лише підтверджена дія.'))
            vals_list = [dict(vals, component_outcome=False, component_bad_hold_ids=[Command.clear()]) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if {'component_outcome', 'component_bad_hold_ids'} & vals.keys() and not recall_internal(self.env):
            raise AccessError(_('Розподіл і джерела браку компонентів незмінні.'))
        return super().write(vals)

    def _component_bad_action(self):
        return {'type': 'ir.actions.act_window', 'name': _('Брак компонентів після MRB'),
                'res_model': 'quality.incoming.hold', 'view_mode': 'tree,form',
                'domain': [('component_root_id', '=', self.id)]}

    def action_process_component_results(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not (self.env.user.has_group('quality.group_quality_user') and self.env.user.has_group('stock.group_stock_user')):
            raise AccessError(_('Розподіл компонентів потребує чинних прав ВТК та складу.'))
        root = self.quality_component_root_id or self.quality_assignment_root_id
        if root != self or not self.quality_component_alert_id:
            raise UserError(_('Відкрийте основну перевірку компонентного розслідування MRB.'))
        if self.quality_assignment_root_id:
            self._assignment_lock()
            checks = self._assignment_validate()
        else:
            self.sudo().with_context(recall_context(self.env)).write({'write_date': fields.Datetime.now()})
            self.flush_recordset(['write_date'])
            self.invalidate_recordset()
            checks = self._component_checks()
        if self.component_outcome:
            return self._component_bad_action()
        if not checks or any(row.quality_state not in ('pass', 'fail') or not row.measurement_matrix_required
                or any(not sample.is_complete for sample in row.sample_ids) for row in checks):
            raise UserError(_('Завершіть усі обов’язкові поштучні перевірки компонентів.'))
        checks._validate_measurement_sample_structure()
        with self.env.cr.savepoint():
            if self.quality_assignment_root_id:
                disposition = self.quality_assignment_disposition_id
                if not disposition or self.quality_assignment_state != 'processed':
                    raise UserError(_('Спочатку завершіть існуючий ідентифікований розподіл ВТК.'))
                case = self.quality_assignment_alert_id
                if case.production_current_decision_id or case.production_residual_operation_ids or case.is_approved:
                    raise UserError(_('Утриманий брак уже має виробниче рішення. Не можна вести два маршрути одночасно.'))
                _moves, lines, _sources = self._assignment_sources()
                bad_units = self.env['quality.production.unit'].browse()
                for unit in self.quality_assignment_unit_ids:
                    samples = checks.sample_ids.filtered(lambda row: row.unit_id == unit)
                    if len(samples) != len(checks) or set(samples.quality_check_id.ids) != set(checks.ids):
                        raise UserError(_('Немає явної ідентифікації деталі в усіх обов’язкових QC.'))
                    if any(row.sample_result == 'fail' for row in samples):
                        bad_units |= unit
                bad = {line.id: 1 for line in lines if line.quality_unit_ids & bad_units}
                if len(bad) != len(bad_units) or not isclose(len(bad), disposition.bad_qty, abs_tol=1e-9):
                    raise UserError(_('Брак не відповідає підтвердженому розподілу фізичних ID.'))
                receipt = self.env['stock.move.line']
                good = disposition.good_qty
            else:
                _moves, lines = self._component_prove_isolation()
                scope = self.quality_component_scope
                if sorted(checks.point_id.ids) != scope['point_ids'] or len(checks) != len(scope['point_ids']) or any(
                        len(row.sample_ids) != scope['quantity'] for row in checks):
                    raise UserError(_('Неповний обсяг обов’язкового контролю компонентів.'))
                if all(row.quality_state == 'pass' for row in checks):
                    return self.action_release_component_control()  # unchanged all-PASS route
                # One all-FAIL mandatory QCP proves every physical unit bad,
                # independent of any row numbering in other QCPs.
                all_bad = any(all(sample.sample_result == 'fail' for sample in row.sample_ids) for row in checks)
                if not all_bad and (len(checks) != 1 or len(lines) != 1):
                    raise UserError(_('Змішаний результат кількох QCP або джерел потребує спільної фізичної '
                                      'ідентифікації. Порядкові номери зразків не зіставляються; партія утримується.'))
                good = 0 if all_bad else sum(sample.sample_result == 'pass' for sample in checks.sample_ids)
                if good and lines.result_package_id:
                    raise UserError(_('Часткова придатність запакованої партії потребує окремого керованого '
                                      'розпакування. Упаковка не розділяється автоматично.'))
                bad = {line.id: line.quantity_product_uom - good for line in lines}
                receipt = self._component_proven_return_line(lines)
                if good:
                    source = lines
                    release = self.env['stock.move'].with_context(recall_context(self.env)).create({
                        'name': self.name, 'origin': self.quality_component_alert_id.display_name,
                        'company_id': self.company_id.id, 'product_id': self.product_id.id,
                        'product_uom': self.product_id.uom_id.id, 'product_uom_qty': good,
                        'picking_type_id': self.env['stock.warehouse'].browse(scope['warehouse_id']).int_type_id.id,
                        'location_id': source.location_dest_id.id,
                        'location_dest_id': self.env['stock.warehouse'].browse(scope['warehouse_id']).lot_stock_id.id,
                        'quality_held_move_id': source.move_id.id})
                    pickings = complete_partial_production_release(release, {source.id: good})
                    released = release.move_line_ids.filtered(lambda line: line.quantity > 0)
                    if (len(released) != 1 or released.lot_id != source.lot_id
                            or released.product_id != source.product_id or released.company_id != source.company_id
                            or released.owner_id != source.owner_id or released.package_id != source.result_package_id
                            or released.result_package_id != source.result_package_id
                            or released.location_id != source.location_dest_id
                            or released.location_dest_id != self.env['stock.warehouse'].browse(scope['warehouse_id']).lot_stock_id
                            or not isclose(released.quantity_product_uom, good, abs_tol=1e-9)):
                        raise UserError(_('Нативний випуск підмінив доведений обсяг компонентів.'))
                    self.sudo().with_context(recall_context(self.env)).write({
                        'quality_component_release_ids': [Command.set(pickings.ids)]})
            if not bad:
                return self._component_action()
            self.sudo().with_context(recall_context(self.env)).write({'component_outcome': {
                'bad': {str(key): value for key, value in bad.items()}, 'good': good,
                'checks': sorted(checks.ids), 'actor': self.env.uid,
                'at': fields.Datetime.to_string(fields.Datetime.now())}})
            holds = self.env['quality.incoming.hold'].sudo().browse()
            for line in lines.filtered(lambda row: row.id in bad and bad[row.id] > 0):
                values = {'component_root_id': self.id, 'component_source_line_id': line.id,
                    'component_receipt_line_id': receipt.id, 'supplier_id': receipt.picking_id.partner_id.id,
                    'company_id': self.company_id.id,
                    'product_id': line.product_id.id, 'lot_id': line.lot_id.id, 'owner_id': line.owner_id.id,
                    'package_id': line.result_package_id.id, 'location_id': line.location_dest_id.id,
                    'destination_id': line.location_dest_id.warehouse_id.lot_stock_id.id,
                    'received_qty': bad[line.id], 'required_point_ids': [Command.set(checks.point_id.ids)],
                    'failure_reason': _('Брак підтверджено суцільним контролем компонентів MRB.'),
                    'failure_reported_at': fields.Datetime.now(), 'failure_reported_by_id': self.env.uid}
                holds |= self.env['quality.incoming.hold'].sudo().with_context(incoming_context(self.env)).create(values)
            for hold in holds:
                hold._check_source()
                hold._inspect(0, hold.received_qty, hold.failure_reason, uuid4().hex)
            self.message_post(body=_('Годні компоненти: %(good)s; брак передано до існуючих кількісних рішень: '
                                    '%(bad)s. Нового надходження немає; початкові QC збережено.',
                                    good=good, bad=sum(bad.values())))
        return self._component_bad_action()

    def _component_proven_return_line(self, lines):
        scope = self.quality_component_scope
        candidates = scope.get('supplier_receipt_line_ids', [])
        proven = scope.get('proven_supplier_receipt_line_ids', [])
        if len(candidates) != 1 or proven != candidates or len(lines.owner_id) > 1 or len(lines.result_package_id) > 1:
            return self.env['stock.move.line']
        source = self.env['stock.move.line'].sudo().browse(proven).exists()
        if (source.state != 'done' or source.location_id.usage != 'supplier'
                or source.picking_id.picking_type_id.code != 'incoming'
                or source.product_id != self.product_id or source.lot_id != self.lot_id
                or source.company_id != self.company_id or any(line.owner_id != source.owner_id
                    or line.result_package_id != source.result_package_id for line in lines)):
            return self.env['stock.move.line']
        return source


class RecallBadHold(models.Model):
    _inherit = 'quality.incoming.hold'

    receipt_line_id = fields.Many2one(required=False)
    component_root_id = fields.Many2one('quality.check', string='Контроль компонентів MRB',
        readonly=True, copy=False, check_company=True, ondelete='restrict', index=True)
    component_source_line_id = fields.Many2one('stock.move.line', string='Фактична ізоляція',
        readonly=True, copy=False, check_company=True, ondelete='restrict')
    component_receipt_line_id = fields.Many2one('stock.move.line', string='Доведене надходження постачальника',
        readonly=True, copy=False, check_company=True, ondelete='restrict')
    component_alert_id = fields.Many2one(related='component_root_id.quality_component_alert_id', string='Виробниче сповіщення')
    component_unit_id = fields.Many2one('quality.production.unit', compute='_compute_component_unit', string='Фізичний ID')

    def _compute_display_name(self):
        super()._compute_display_name()
        for hold in self.filtered('component_root_id'):
            hold.display_name = _('Брак компонентів %(qc)s / %(lot)s%(unit)s',
                qc=hold.component_root_id.display_name, lot=hold.lot_id.display_name,
                unit=' / %s' % hold.component_unit_id.display_name if hold.component_unit_id else '')

    @api.depends('component_source_line_id.quality_unit_ids')
    def _compute_component_unit(self):
        for hold in self:
            units = hold.component_source_line_id.quality_unit_ids
            hold.component_unit_id = units if len(units) == 1 else False

    _sql_constraints = [
        ('component_source_unique', 'unique(component_source_line_id)', 'Цей ізольований брак уже передано до рішень.'),
        ('decision_source_required', 'check((receipt_line_id IS NOT NULL AND component_root_id IS NULL '
            'AND component_source_line_id IS NULL AND component_receipt_line_id IS NULL) OR '
            '(receipt_line_id IS NULL AND component_root_id IS NOT NULL AND component_source_line_id IS NOT NULL))',
            'Потрібне одне справжнє джерело: нове надходження або ізоляція компонентів.')]

    def _check_source(self):
        self.ensure_one()
        if not self.component_root_id:
            return super()._check_source()
        root, line = self.component_root_id.sudo(), self.component_source_line_id.sudo()
        bad = (root.component_outcome or {}).get('bad', {})
        expected = bad.get(str(line.id))
        if (expected != self.received_qty or line.state != 'done' or self.receipt_line_id
                or line.product_id != self.product_id or line.lot_id != self.lot_id or line.company_id != self.company_id
                or line.location_dest_id != self.location_id or not self.location_id.quality_quarantine
                or self.location_id.warehouse_id.code != 'CAB' or line.owner_id != self.owner_id
                or line.result_package_id != self.package_id
                or line.picking_id != (root.quality_assignment_hold_id or root.quality_component_hold_id)
                or not root.quality_component_request_id
                or sorted(root.component_outcome.get('checks', [])) != sorted((root._assignment_checks()
                    if root.quality_assignment_root_id else root._component_checks()).ids)):
            raise UserError(_('Джерело та доведена кількість браку компонентів не підтверджені.'))
        if self.component_receipt_line_id and self.component_receipt_line_id != root._component_proven_return_line(line):
            raise UserError(_('Походження постачальника більше не доведене.'))
        if not self.component_unit_id:
            peers = root.component_bad_hold_ids.filtered(lambda hold: hold.owner_id == self.owner_id
                and hold.package_id == self.package_id and hold.location_id == self.location_id)
            quants = self.env['stock.quant'].sudo().search([
                ('company_id', '=', self.company_id.id), ('product_id', '=', self.product_id.id),
                ('lot_id', '=', self.lot_id.id), ('location_id', '=', self.location_id.id),
                ('owner_id', '=', self.owner_id.id), ('package_id', '=', self.package_id.id)])
            if any(quants.mapped('reserved_quantity')) or not isclose(sum(quants.mapped('quantity')),
                    sum(peers.mapped('remaining_qty')), abs_tol=1e-9):
                raise UserError(_('Залишок компонентів змішано з іншим утриманням або зарезервовано. '
                                  'Без фізичних ID довільний підбір заборонено.'))

    def _decision_warehouse(self):
        return self.location_id.warehouse_id if self.component_root_id else super()._decision_warehouse()

    def _decision_origin(self):
        return self.component_alert_id.display_name if self.component_root_id else super()._decision_origin()

    def _decision_source_move(self):
        return self.component_source_line_id.move_id if self.component_root_id else super()._decision_source_move()

    def _return_source_line(self):
        if not self.component_root_id:
            return super()._return_source_line()
        self._check_source()
        if not self.component_receipt_line_id:
            raise UserError(_('Повернення постачальнику заборонено: немає однозначно доведеного вихідного надходження.'))
        return self.component_receipt_line_id

    def _prepare_return_source(self, move):
        if self.component_root_id:
            move.write({'location_id': self.location_id.id})
            return True
        return super()._prepare_return_source(move)

    def _claim_incoming_quantity(self, kind, bucket, quantity, reason, request_key):
        if self.component_root_id and kind == 'return':
            self._return_source_line()
        return super()._claim_incoming_quantity(kind, bucket, quantity, reason, request_key)

    def _incoming_repair_points(self):
        if not self.component_root_id:
            return super()._incoming_repair_points()
        # Same immutable configuration read as A's existing repair engine;
        # never elevate the caller's repair or Stock execution permissions.
        points = self.sudo().required_point_ids
        if not points or any(point.test_type_id.technical_name not in ('passfail', 'measure')
                or not (point.visual_sample_control_required or point.control_parameter_line_ids) for point in points):
            raise UserError(_('Потрібні всі обов’язкові критерії компонентного повторного контролю.'))
        return points

    def _record_failure_alert(self, check=None):
        if not self.component_root_id:
            return super()._record_failure_alert(check)
        self.component_alert_id.message_post(body=_('Повторний контроль компонентів %(check)s: FAIL; '
            'брак залишається ізольованим. Початкове виробниче рішення не змінено.',
            check=check.display_name if check else self.component_root_id.display_name))
        return self.component_alert_id

    def _compute_ui_presentation(self):
        super()._compute_ui_presentation()
        for hold in self.filtered('component_root_id'):
            hold.ui_can_check = hold.ui_can_inspect = hold.ui_can_report = False
            hold.ui_can_return = bool(hold.ui_can_return and hold.component_receipt_line_id)

    def _release_stock(self, quantity, context):
        return super()._release_stock(quantity, dict(context, **unit_allocation_context(self.env, quarantine=True))
            if self.component_unit_id else context)

    def _return_supplier(self, quantity, context):
        return super()._return_supplier(quantity, dict(context, **unit_allocation_context(self.env, quarantine=True))
            if self.component_unit_id else context)

    def _move_line_values(self, move, quantity):
        values = super()._move_line_values(move, quantity)
        if self.component_unit_id:
            values['quality_unit_ids'] = [Command.set(self.component_unit_id.ids)]
        return values


class RecallRepairCheck(models.Model):
    _inherit = 'quality.check'

    def _initialize_repair_samples(self):
        if self.incoming_repair_disposition_id.hold_id.component_root_id:
            self._prepare_automatic_measurement_samples()
            if self.automatic_sample_count != 1 or len(self.sample_ids) != 1:
                raise UserError(_('Повторна перевірка компонента потребує одного автоматичного зразка.'))
            return
        return super()._initialize_repair_samples()

    def _get_in_process_sample_quantity(self):
        claim = self.incoming_repair_disposition_id
        if claim and claim.hold_id.component_root_id:
            return 1, False
        return super()._get_in_process_sample_quantity()


class RecallDecisionName(models.Model):
    _inherit = 'quality.incoming.disposition'

    def _compute_display_name(self):
        super()._compute_display_name()
        for decision in self.filtered('hold_id.component_root_id'):
            label = dict(decision._fields['kind']._description_selection(self.env)).get(decision.kind, '')
            decision.display_name = '%s / %s / %s: %s' % (decision.hold_id.display_name, decision.id, label, decision.quantity)


class RecallAssignedCase(models.Model):
    _inherit = 'quality.alert'

    def _compute_component_presentation(self):
        super()._compute_component_presentation()
        for alert in self.filtered('quality_component_proposal'):
            scope = alert.sudo().quality_component_proposal
            quants = self.env['stock.quant'].sudo().search([
                ('company_id', '=', alert.company_id.id), ('product_id', '=', scope['product_id']),
                ('lot_id', '=', scope['lot_id']), ('location_id.usage', '=', 'internal'), ('quantity', '>', 0)])
            cab = quants.filtered(lambda row: row.location_id.warehouse_id.id == scope['warehouse_id']
                                  and not row.location_id.quality_quarantine)
            others = quants.filtered(lambda row: row.location_id.warehouse_id.id != scope['warehouse_id'])
            consumptions = self.env['stock.move.line'].sudo().search([
                ('company_id', '=', alert.company_id.id), ('product_id', '=', scope['product_id']),
                ('lot_id', '=', scope['lot_id']), ('state', '=', 'done'), ('quantity', '>', 0),
                ('move_id.raw_material_production_id', '!=', False), ('location_dest_id.usage', '=', 'production')])
            roots = alert.sudo().quality_component_check_ids.filtered(
                lambda row: row.quality_component_request_id and row.quality_component_request_id == alert.sudo().quality_mrb_request_id)
            isolated = 0
            for root in roots:
                isolated += sum((root.quality_assignment_hold_id or root.quality_component_hold_id).move_ids.filtered(
                    lambda move: move.product_id.id == scope['product_id']).move_line_ids.mapped('quantity_product_uom'))
            alert.quality_component_evidence_text += _(
                '\nПоточні стандартні залишки (не змінюють погоджений обсяг):\n'
                'CAB вільно поза карантином: %(free)s; зарезервовано: %(reserved)s.\n'
                'Інші склади: %(other)s.\nПроведене споживання цієї партії всіма MO: %(consumed)s '
                '(історичний факт, не відновлюється у запасах).\nФактично направлено на контроль: %(isolated)s.',
                free=sum(row.quantity - row.reserved_quantity for row in cab),
                reserved=sum(cab.mapped('reserved_quantity')),
                other='; '.join('%s: %s (резерв %s)' % (row.location_id.display_name, row.quantity, row.reserved_quantity)
                                for row in others) or _('0'),
                consumed=sum(consumptions.mapped('quantity_product_uom')), isolated=isolated)

    def _production_residual_scope(self, *, lock=False):
        if self.production_inspection_check_id.component_bad_hold_ids:
            raise UserError(_('Брак компонентів уже передано до кількісних рішень. Відкрийте пов’язаний контроль MRB.'))
        return super()._production_residual_scope(lock=lock)


class RecallDecisionUnit(models.Model):
    _inherit = 'quality.production.unit'

    def _check_stock_selection(self, move, line=False):
        hold = move.quality_incoming_hold_id or move.repair_id.quality_incoming_disposition_id.hold_id
        if not hold.component_root_id or not internal(self.env):
            return super()._check_stock_selection(move, line)
        self.ensure_one()
        hold._check_source()
        source = self._current_stock_line()
        owned = (source == hold.component_source_line_id or source.move_id.quality_incoming_hold_id == hold
                 or source.move_id.repair_id.quality_incoming_disposition_id.hold_id == hold)
        if (hold.component_unit_id != self or self.state != 'active' or not owned
                or source.state != 'done' or source.location_dest_id != hold.location_id
                or self not in source.quality_unit_ids or move.product_id != self.product_id
                or move.company_id != self.company_id or move.location_id != hold.location_id
                or not line or line.lot_id != self.lot_id or line.quality_unit_ids != self
                or not isclose(line.quantity_product_uom, 1, abs_tol=1e-9)):
            raise UserError(_('Рішення компонентного браку не може підмінити фізичний ID або його фактичний залишок.'))


class RecallDecisionScrap(models.Model):
    _inherit = 'stock.scrap'

    def do_scrap(self):
        if any(row.quality_incoming_disposition_id.hold_id.component_unit_id for row in self):
            return super(RecallDecisionScrap, self.with_context(unit_allocation_context(self.env, quarantine=True))).do_scrap()
        return super().do_scrap()

    def _prepare_move_values(self):
        values = super()._prepare_move_values()
        unit = self.quality_incoming_disposition_id.hold_id.component_unit_id
        if unit:
            if not internal(self.env):
                raise AccessError(_('Фізичне списання виконується лише з підтвердженого рішення.'))
            for command in values['move_line_ids']:
                command[2]['quality_unit_ids'] = [Command.set(unit.ids)]
        return values


class RecallRepairUnitMove(models.Model):
    _inherit = 'stock.move'

    @api.model_create_multi
    def create(self, vals_list):
        managed = False
        for vals in vals_list:
            repair = self.env['repair.order'].browse(vals.get('repair_id'))
            unit = repair.quality_incoming_disposition_id.hold_id.component_unit_id
            if unit:
                if not repair_internal(self.env):
                    raise AccessError(_('Фізичний рух ремонту створюється лише його фактичним завершенням.'))
                managed = True
                for command in vals.get('move_line_ids', []):
                    if command[0] != Command.CREATE:
                        raise UserError(_('Ремонт потребує нового штатного рядка руху саме цієї деталі.'))
                    command[2]['quality_unit_ids'] = [Command.set(unit.ids)]
        return super(RecallRepairUnitMove, self.with_context(unit_allocation_context(self.env, quarantine=True))
                     if managed else self).create(vals_list)
