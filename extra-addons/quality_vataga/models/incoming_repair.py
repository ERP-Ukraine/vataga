"""Native Repair in incoming quarantine; claimed scope, fresh QC, native release."""
from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.float_utils import float_compare

from .incoming_hold import incoming_context, internal
from .incoming_disposition import CLAIM_CONTEXT, CLAIM_OPERATION, executing_claim
from .quality_check_sample import AUTOMATIC_SAMPLE_INITIALIZATION


REPAIR_CONTEXT = 'quality_vataga_incoming_repair'
REPAIR_OPERATION = object()
LINK = 'quality_incoming_disposition_id'


def repair_internal(env):
    return env.context.get(REPAIR_CONTEXT) is REPAIR_OPERATION


def repair_context(env):
    return dict(incoming_context(env), **{REPAIR_CONTEXT: REPAIR_OPERATION})


class IncomingRepairHold(models.Model):
    _inherit = 'quality.incoming.hold'

    def _execute(self, kind, bucket, quantity, reason, request_key):
        if isinstance(request_key, str) and request_key.startswith('repair:'):
            claim = self.env['quality.incoming.disposition'].sudo().browse(executing_claim(self.env))
            if (not claim or claim.hold_id != self or claim.kind != 'repair' or claim.state != 'confirmed'
                    or request_key != 'repair:%s' % claim.id or kind != 'release' or bucket != 'bad'):
                raise AccessError(_('Ключ ремонту зарезервований для підтвердженого повторного контролю.'))
        return super()._execute(kind, bucket, quantity, reason, request_key)

    def _claim_incoming_quantity(self, kind, bucket, quantity, reason, request_key):
        if kind != 'repair':
            return super()._claim_incoming_quantity(kind, bucket, quantity, reason, request_key)
        self.ensure_one()
        self._require_group('quality.group_quality_user')
        self._lock()
        self._check_quantity(quantity)
        if bucket != 'bad' or not self._has_failure() or not (reason or '').strip():
            raise UserError(_('Ремонт доступний для підтвердженого браку з обов’язковою підставою.'))
        if not isinstance(request_key, str) or not request_key or len(request_key) > 100:
            raise ValidationError(_('Некоректний ключ рішення.'))
        previous = self.sudo().disposition_ids.filtered(lambda row: row.request_key == request_key)
        if previous:
            if (previous.kind, previous.bucket, previous.quantity, previous.reason) != (kind, bucket, quantity, reason.strip()):
                raise ValidationError(_('Ключ вже використано для іншого рішення.'))
            return self.env['quality.incoming.disposition'].browse(previous.id)
        if float_compare(quantity, self._available_incoming_quantity('bad'), precision_rounding=self.uom_id.rounding) > 0:
            raise UserError(_('Ця кількість вже оброблена або зайнята іншим рішенням.'))
        self.sudo()._check_stock(quantity)
        if self.owner_id or self.package_id:
            raise UserError(_('Штатний ремонт цього етапу не підтримує зміну власника або пакування.'))
        points = self._incoming_repair_points()
        unit = self.env.ref('uom.product_uom_unit')
        if self.uom_id.category_id != unit.category_id:
            raise UserError(_('Для поштучного повторного контролю потрібна одиниця вимірювання виробів.'))
        self._check_quantity(unit._compute_quantity(1, self.uom_id, round=False))
        claim = self.env['quality.incoming.disposition'].sudo().with_context(incoming_context(self.env)).create({
            'hold_id': self.id, 'kind': kind, 'bucket': bucket, 'quantity': quantity, 'reason': reason.strip(),
            'request_key': request_key, 'decided_by_id': self.env.uid, 'state': 'confirmed',
            'repair_point_ids': [Command.set(points.ids)]})
        self.message_post(body=_('Призначено ремонт %(qty)s: %(reason)s', qty=quantity, reason=reason.strip()))
        return self.env['quality.incoming.disposition'].browse(claim.id)

    def _incoming_repair_points(self):
        self.ensure_one()
        points = self.sudo().required_point_ids or self._applicable_incoming_points()
        if not points or any(point.incoming_acceptance_policy != 'all_pass'
                or point.incoming_sample_size <= 0 or point.test_type_id.technical_name not in ('passfail', 'measure')
                or not (point.visual_sample_control_required or point.control_parameter_line_ids) for point in points):
            raise UserError(_('Налаштуйте обов’язкові критерії вхідного повторного контролю в QCP.'))
        return points

    def _incoming_deviation_authorized(self, quantity, request_key):
        claim = self.env['quality.incoming.disposition'].browse(executing_claim(self.env))
        if claim and claim.kind == 'repair' and claim.hold_id == self:
            good, _bad = claim._repair_result()
            return bool(claim.state == 'confirmed' and quantity == good and good > 0
                        and request_key == 'repair:%s' % claim.id)
        return super()._incoming_deviation_authorized(quantity, request_key)


class IncomingRepairDisposition(models.Model):
    _inherit = 'quality.incoming.disposition'

    kind = fields.Selection(selection_add=[('repair', 'Ремонт / доопрацювання')], ondelete={'repair': 'cascade'})
    repair_id = fields.Many2one('repair.order', string='Замовлення на ремонт', readonly=True, copy=False,
                                check_company=True, ondelete='restrict')
    repair_check_ids = fields.One2many('quality.check', 'incoming_repair_disposition_id', string='Повторний контроль', readonly=True)
    repair_point_ids = fields.Many2many('quality.point', string='Обов’язкові QCP ремонту', readonly=True, copy=False)
    repair_good_qty = fields.Float(string='Після ремонту PASS', compute='_compute_repair_quantities')
    repair_bad_qty = fields.Float(string='Після ремонту FAIL', compute='_compute_repair_quantities')
    repair_ready = fields.Boolean(compute='_compute_repair_quantities')

    @api.depends('repair_id.state', 'repair_check_ids.quality_state', 'repair_check_ids.sample_ids.sample_result',
                 'repair_check_ids.sample_ids.is_complete')
    def _compute_repair_quantities(self):
        for claim in self:
            claim.repair_good_qty = claim.repair_bad_qty = 0
            claim.repair_ready = False
            if claim.kind == 'repair' and claim.repair_id.state == 'done':
                result = claim._repair_result(strict=False)
                if result is not None:
                    claim.repair_good_qty, claim.repair_bad_qty = result
                    claim.repair_ready = True

    def _repair_pieces(self):
        return int(round(self.product_id.uom_id._compute_quantity(
            self.quantity, self.env.ref('uom.product_uom_unit'), round=False)))

    def _repair_result(self, strict=True):
        self.ensure_one()
        checks = self.sudo().repair_check_ids
        points = self.sudo().repair_point_ids
        expected = {(piece, point.id) for piece in range(1, self._repair_pieces() + 1) for point in points}
        actual = {(check.incoming_repair_piece, check.point_id.id) for check in checks}
        ready = (points and self.repair_id.state == 'done' and len(checks) == len(expected) and actual == expected
                 and all(check.quality_state in ('pass', 'fail') and len(check.sample_ids) == 1
                         and check.sample_ids.is_complete for check in checks))
        if not ready:
            if strict:
                raise UserError(_('Завершіть фактичний ремонт і всі обов’язкові поштучні перевірки.'))
            return None
        good_pieces = sum(all(check.quality_state == 'pass' and check.sample_ids.sample_result == 'pass'
                             for check in checks.filtered(lambda row: row.incoming_repair_piece == piece))
                          for piece in range(1, self._repair_pieces() + 1))
        good = self.env.ref('uom.product_uom_unit')._compute_quantity(good_pieces, self.product_id.uom_id, round=False)
        return good, self.quantity - good

    def action_execute(self):
        self.ensure_one()
        if self.kind != 'repair':
            return super().action_execute()
        self.hold_id._require_group('stock.group_stock_user')
        self._lock_claim()
        if self.state == 'executed':
            return self.action_open_stock_document() if self.operation_id else self.action_open_repair()
        if self.state != 'confirmed':
            raise UserError(_('Скасований ремонт не виконується.'))
        if not self.repair_id:
            hold = self.hold_id
            hold._check_stock(self.quantity)
            hold._incoming_repair_points()
            types = self.env['stock.picking.type'].search([
                ('code', '=', 'repair_operation'), ('warehouse_id', '=', hold._decision_warehouse().id),
                ('company_id', '=', self.company_id.id)], limit=1)
            if not types:
                raise UserError(_('Налаштуйте стандартний тип ремонту складу CAB.'))
            repair = self.env['repair.order'].with_context(repair_context(self.env)).create({
                LINK: self.id, 'product_id': self.product_id.id, 'product_qty': self.quantity,
                'product_uom': hold.uom_id.id, 'lot_id': self.lot_id.id, 'picking_id': self.receipt_id.id,
                'picking_type_id': types.id, 'location_id': hold.location_id.id,
                'company_id': self.company_id.id, 'user_id': self.env.uid,
                'internal_notes': self.reason})
            self.sudo().with_context(incoming_context(self.env)).write({'repair_id': repair.id})
            return self.action_open_repair()
        good, bad = self._repair_result()
        with self.env.cr.savepoint():
            operation = False
            if good:
                self.hold_id._require_group('quality.group_quality_user')
                hold = self.hold_id.with_context(**{CLAIM_CONTEXT: (CLAIM_OPERATION, self.id)})
                operation = hold._execute('release', 'bad', good, self.reason, 'repair:%s' % self.id)
            self.sudo().with_context(incoming_context(self.env)).write({
                'state': 'executed', 'operation_id': operation.id if operation else False})
            self.hold_id.message_post(body=_('Ремонт %(repair)s: PASS %(good)s випущено; FAIL %(bad)s залишається '
                                            'в карантині для нового рішення. Початкові QC збережено.',
                                            repair=self.repair_id.name, good=good, bad=bad))
        return self.action_open_stock_document() if operation else self.action_open_repair()

    def _cancel_claim(self, reason):
        if self.kind == 'repair' and self.repair_id:
            self.hold_id._require_group('quality.group_quality_user')
            self._lock_claim()
            if not (reason or '').strip():
                raise UserError(_('Вкажіть причину скасування.'))
            if self.repair_id.state == 'done' or self.repair_check_ids:
                raise UserError(_('Фактично завершений ремонт не скасовується; завершіть повторний контроль.'))
            self.repair_id.with_context(repair_context(self.env)).action_repair_cancel()
        return super()._cancel_claim(reason)

    def action_open_repair(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.repair_id.check_access_rights('read')
        self.repair_id.check_access_rule('read')
        if not self.repair_id:
            raise UserError(_('Замовлення на ремонт ще не створено.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'repair.order', 'res_id': self.repair_id.id, 'view_mode': 'form'}

    def _create_repair_checks(self):
        self.ensure_one()
        if self.repair_check_ids:
            return self.repair_check_ids
        if self.repair_id.state != 'done' or self.state != 'confirmed':
            raise UserError(_('Повторний контроль створюється лише після фактичного ремонту.'))
        hold = self.hold_id
        for piece in range(1, self._repair_pieces() + 1):
            for point in self.repair_point_ids:
                check = self.env['quality.check'].sudo().with_context(repair_context(self.env)).create({
                    'incoming_repair_disposition_id': self.id, 'incoming_repair_piece': piece,
                    'point_id': point.id, 'product_id': self.product_id.id, 'lot_id': self.lot_id.id,
                    'company_id': self.company_id.id, 'team_id': point.team_id.id,
                    'picking_id': self.receipt_id.id, 'test_type_id': point.test_type_id.id})
                check._initialize_repair_samples()
        self.hold_id.message_post(body=_('Після ремонту %(repair)s створено нові поштучні QC. '
                                        'Позначайте фізичні одиниці мітками замовлення; усі QCP однієї '
                                        'одиниці перевіряють саме цю деталь.', repair=self.repair_id.name))
        return self.repair_check_ids


class IncomingRepairDecision(models.TransientModel):
    _inherit = 'quality.incoming.decision'

    disposition_kind = fields.Selection(selection_add=[('repair', 'Ремонт / доопрацювання')],
                                        ondelete={'repair': 'cascade'})


class IncomingRepairOrder(models.Model):
    _inherit = 'repair.order'

    quality_incoming_disposition_id = fields.Many2one('quality.incoming.disposition', string='Рішення вхідного контролю',
        readonly=True, copy=False, ondelete='restrict', check_company=True, index=True)
    incoming_repair_check_ids = fields.One2many(related='quality_incoming_disposition_id.repair_check_ids', readonly=True)

    _sql_constraints = [('incoming_repair_unique', 'unique(quality_incoming_disposition_id)', 'Ремонт рішення вже створено.')]

    def _incoming_repair_actor(self):
        for repair in self.filtered(LINK).sorted(lambda row: (row.quality_incoming_disposition_id.hold_id.id, row.id)):
            repair.check_access_rights('write')
            repair.check_access_rule('write')
            repair.quality_incoming_disposition_id._lock_claim()
            repair.quality_incoming_disposition_id.hold_id._require_group('stock.group_stock_user')
            if repair.user_id != self.env.user:
                raise AccessError(_('Фактичний ремонт завершує лише призначений виконавець.'))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get([LINK]).get(LINK)
        if not repair_internal(self.env) and any(vals.get(LINK, default) for vals in vals_list):
            raise AccessError(_('Ремонт вхідного браку створюється лише з кількісного рішення.'))
        repairs = super().create(vals_list)
        repairs._incoming_repair_scope()
        return repairs

    def write(self, vals):
        managed = self.filtered(LINK)
        protected = {LINK, 'product_id', 'product_qty', 'product_uom', 'lot_id', 'location_id', 'company_id',
                     'picking_id', 'picking_type_id', 'move_id', 'move_ids', 'sale_order_id', 'sale_order_line_id', 'tracking'}
        if not repair_internal(self.env) and (LINK in vals or managed and (protected | {'state'}) & vals.keys()):
            raise AccessError(_('Обсяг і стан керованого ремонту змінюються лише штатними перевіреними діями.'))
        if managed and 'user_id' in vals:
            for repair in managed:
                repair.quality_incoming_disposition_id.hold_id._require_group('quality.group_quality_user')
                repair.quality_incoming_disposition_id._lock_claim()
                user = self.env['res.users'].browse(vals['user_id'])
                if (repair.state != 'draft' or not user.active or user.share
                        or not user.has_group('stock.group_stock_user') or repair.company_id not in user.company_ids):
                    raise UserError(_('Призначте активного складського виконавця цієї компанії до початку ремонту.'))
        result = super().write(vals)
        managed._incoming_repair_scope()
        return result

    def _incoming_repair_scope(self):
        for repair in self.filtered(LINK):
            claim = repair.quality_incoming_disposition_id
            hold = claim.hold_id
            if (claim.kind != 'repair' or repair.product_id != hold.product_id or repair.lot_id != hold.lot_id
                    or repair.product_qty != claim.quantity or repair.product_uom != hold.uom_id
                    or repair.company_id != hold.company_id or repair.picking_id != hold.receipt_id
                    or repair.location_id != hold.location_id or repair.move_ids or repair.sale_order_id
                    or repair.sale_order_line_id or hold.owner_id or hold.package_id):
                raise UserError(_('Ремонт має відповідати точній партії, кількості й карантину рішення; '
                                  'рухи замінюваних компонентів у цьому процесі не дозволені.'))

    def action_validate(self):
        managed = self.filtered(LINK)
        if managed and len(managed) != len(self):
            raise UserError(_('Підтверджуйте керований ремонт окремо від інших замовлень.'))
        managed._incoming_repair_actor()
        return super(IncomingRepairOrder, self.with_context(repair_context(self.env)) if managed else self).action_validate()

    def action_repair_start(self):
        managed = self.filtered(LINK)
        if managed and len(managed) != len(self):
            raise UserError(_('Починайте керований ремонт окремо від інших замовлень.'))
        managed._incoming_repair_actor()
        if any(row.state != 'confirmed' for row in managed):
            raise UserError(_('Спочатку підтвердьте новий ремонт.'))
        return super(IncomingRepairOrder, self.with_context(repair_context(self.env)) if managed else self).action_repair_start()

    def action_repair_done(self):
        if not self.filtered(LINK):
            return super().action_repair_done()
        with self.env.cr.savepoint():
            return self._finish_incoming_repair()

    def _finish_incoming_repair(self):
        managed = self.filtered(LINK)
        if len(managed) != len(self):
            raise UserError(_('Виконуйте керований ремонт окремо від інших замовлень.'))
        managed._incoming_repair_actor()
        managed._incoming_repair_scope()
        pending = managed.filtered(lambda row: row.state != 'done')
        if any(row.state != 'under_repair' or row.quality_incoming_disposition_id.state != 'confirmed' for row in pending):
            raise UserError(_('Завершити можна лише розпочатий чинний ремонт.'))
        for repair in pending:
            repair.quality_incoming_disposition_id.hold_id._check_stock(repair.product_qty)
        if pending:
            super(IncomingRepairOrder, pending.with_context(repair_context(self.env))).action_repair_done()
        for repair in pending:
            lines = repair.move_id.move_line_ids.filtered('quantity')
            if (not lines or repair.move_id.state != 'done' or any(
                    row.product_id != repair.product_id or row.lot_id != repair.lot_id
                    or row.company_id != repair.company_id or row.location_id != repair.location_id
                    or row.location_dest_id != repair.location_id or row.owner_id or row.package_id
                    or row.result_package_id for row in lines)
                    or float_compare(sum(lines.mapped('quantity_product_uom')), repair.product_qty,
                                     precision_rounding=repair.product_uom.rounding)):
                raise UserError(_('Штатний рух ремонту не відповідає точному карантинному залишку.'))
            repair.quality_incoming_disposition_id._create_repair_checks()
        return True

    def action_repair_cancel(self):
        if self.filtered(LINK) and not repair_internal(self.env):
            raise UserError(_('Скасуйте незавершений ремонт з причиною у пов’язаному рішенні вхідного контролю.'))
        return super().action_repair_cancel()

    def action_repair_cancel_draft(self):
        if self.filtered(LINK):
            raise UserError(_('Нова спроба ремонту потребує нового кількісного рішення; історія зберігається.'))
        return super().action_repair_cancel_draft()

    @api.ondelete(at_uninstall=False)
    def _keep_incoming_repair(self):
        if self.filtered(LINK):
            raise UserError(_('Історія ремонту вхідного браку не видаляється.'))


class IncomingRepairCheck(models.Model):
    _inherit = 'quality.check'

    incoming_repair_disposition_id = fields.Many2one('quality.incoming.disposition', string='Підстава повторного контролю',
        readonly=True, copy=False, check_company=True, ondelete='restrict', index=True)
    incoming_repair_piece = fields.Integer(string='Номер одиниці ремонту', readonly=True, copy=False)
    incoming_repair_label = fields.Char(string='Мітка фізичної одиниці', compute='_compute_repair_label')

    _sql_constraints = [('incoming_repair_piece_point_unique',
        'unique(incoming_repair_disposition_id, incoming_repair_piece, point_id)', 'Цю перевірку одиниці ремонту вже створено.')]

    def _initialize_repair_samples(self):
        self._create_measurement_samples(1, 1, AUTOMATIC_SAMPLE_INITIALIZATION)

    @api.depends('incoming_repair_disposition_id.repair_id.name', 'incoming_repair_piece')
    def _compute_repair_label(self):
        for check in self:
            check.incoming_repair_label = ('%s/%03d' % (check.incoming_repair_disposition_id.repair_id.name,
                check.incoming_repair_piece)) if check.incoming_repair_disposition_id else False

    def _get_operation_product_quantity_source(self):
        self.ensure_one()
        if self.incoming_repair_disposition_id:
            return 1, self.env.ref('uom.product_uom_unit'), self.product_id.uom_id
        return super()._get_operation_product_quantity_source()

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['incoming_repair_disposition_id']).get('incoming_repair_disposition_id')
        if not repair_internal(self.env) and any(vals.get('incoming_repair_disposition_id', default)
                or vals.get('incoming_repair_piece') for vals in vals_list):
            raise AccessError(_('Повторну QC створює лише фактично завершений ремонт.'))
        checks = super().create(vals_list)
        for check in checks.filtered('incoming_repair_disposition_id'):
            claim = check.incoming_repair_disposition_id
            if (claim.kind != 'repair' or claim.state != 'confirmed' or claim.repair_id.state != 'done'
                    or check.quality_state != 'none' or not check.measurement_matrix_required
                    or check.product_id != claim.product_id or check.lot_id != claim.lot_id
                    or check.company_id != claim.company_id or check.picking_id != claim.receipt_id
                    or check.point_id not in claim.repair_point_ids
                    or not 1 <= check.incoming_repair_piece <= claim._repair_pieces()):
                raise ValidationError(_('Повторна QC не відповідає фактичному ремонту та його одиниці.'))
        return checks

    def write(self, vals):
        managed = self.filtered('incoming_repair_disposition_id')
        if {'incoming_repair_disposition_id', 'incoming_repair_piece'} & vals.keys():
            raise AccessError(_('Підстава й одиниця повторного контролю незмінні.'))
        if managed:
            managed.incoming_repair_disposition_id.hold_id._lock()
            managed._lock_measurement_checks()
            if {'product_id', 'lot_id', 'point_id', 'company_id', 'picking_id', 'test_type_id', 'move_line_id',
                    'production_id', 'workorder_id', 'measure_on'} & vals.keys():
                raise UserError(_('Обсяг і критерії повторного контролю незмінні.'))
            for check in managed:
                # Native EE records checked-by while completing PASS/FAIL.
                # It is the actual actor, not a mutable source/assignment.
                if 'user_id' in vals:
                    if vals['user_id'] != self.env.uid:
                        raise AccessError(_('Перевірку фіксує лише поточний виконавець; підміна автора заборонена.'))
                    if check.quality_state != 'none' and check.user_id != self.env.user:
                        raise UserError(_('Автор завершеного повторного контролю незмінний.'))
                if check.quality_state != 'none' and vals.get('quality_state', check.quality_state) != check.quality_state:
                    raise UserError(_('Результат завершеного повторного контролю незмінний.'))
                if vals.get('quality_state') == 'pass':
                    check._validate_measurement_can_pass()
                if vals.get('quality_state') == 'fail' and not any(check.sample_ids.mapped('has_failure')):
                    raise ValidationError(_('Зафіксуйте фактичний дефект у новій матриці.'))
        result = super().write(vals)
        if vals.get('quality_state') == 'fail':
            for check in managed:
                check.incoming_repair_disposition_id.hold_id._record_failure_alert(check)
        return result

    def _ensure_manual_measurement_samples(self):
        if self.incoming_repair_disposition_id:
            raise UserError(_('Одиниця повторного контролю визначена підтвердженим ремонтом.'))
        return super()._ensure_manual_measurement_samples()

    def get_measurement_matrix_data(self):
        result = super().get_measurement_matrix_data()
        if self.incoming_repair_disposition_id:
            result['manual_samples'] = False
        return result

    def _ensure_measurement_editable(self, completed_message=None):
        claims = self.incoming_repair_disposition_id
        if claims:
            claims.hold_id._lock()
            self._lock_measurement_checks()
        return super()._ensure_measurement_editable(completed_message=completed_message)

    @api.ondelete(at_uninstall=False)
    def _keep_repair_checks(self):
        if self.filtered('incoming_repair_disposition_id'):
            raise UserError(_('Історія повторного контролю ремонту не видаляється.'))


class IncomingRepairSample(models.Model):
    _inherit = 'quality.check.sample'

    def _before_measurement_change(self):
        checks = self.quality_check_id.filtered('incoming_repair_disposition_id')
        if checks:
            checks.incoming_repair_disposition_id.hold_id._lock()
            checks._lock_measurement_checks()
        return super()._before_measurement_change()


class IncomingRepairMove(models.Model):
    _inherit = 'stock.move'

    def _check_incoming_repair(self):
        if not repair_internal(self.env) and self.sudo().repair_id.filtered(LINK):
            raise AccessError(_('Рухи керованого ремонту створює лише його перевірене завершення.'))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['repair_id']).get('repair_id')
        repairs = self.env['repair.order'].sudo().browse({vals.get('repair_id', default) for vals in vals_list} - {False, None})
        if repairs.filtered(LINK) and not repair_internal(self.env):
            raise AccessError(_('Не можна підставити керований ремонт у сторонній рух.'))
        return super().create(vals_list)

    def write(self, vals):
        self._check_incoming_repair()
        if vals.get('repair_id') and not repair_internal(self.env):
            if self.env['repair.order'].sudo().browse(vals['repair_id']).filtered(LINK):
                raise AccessError(_('Зв’язок керованого ремонту незмінний.'))
        return super().write(vals)

    @timed
    def _action_done(self, cancel_backorder=False):
        self._check_incoming_repair()
        with phase(self.env.cr, "IncomingRepairMove.super._action_done"):
            return super()._action_done(cancel_backorder=cancel_backorder)

    @api.ondelete(at_uninstall=False)
    def _keep_incoming_repair_move(self):
        self._check_incoming_repair()
