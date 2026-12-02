"""Pending incoming decisions claim scope; only native Stock owns quantities."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.float_utils import float_compare

from .incoming_hold import incoming_context, internal


CLAIM_CONTEXT = 'quality_vataga_incoming_claim'
CLAIM_OPERATION = object()


def executing_claim(env):
    scope = env.context.get(CLAIM_CONTEXT)
    return scope[1] if isinstance(scope, tuple) and len(scope) == 2 and scope[0] is CLAIM_OPERATION else False


class IncomingHoldDisposition(models.Model):
    _inherit = 'quality.incoming.hold'

    disposition_ids = fields.One2many('quality.incoming.disposition', 'hold_id', readonly=True)
    scrapped_qty = fields.Float(string='Списано', compute='_compute_balances', digits='Product Unit of Measure')
    ui_can_disposition = fields.Boolean(compute='_compute_ui_presentation')

    @api.depends_context('uid')
    @api.depends('remaining_qty', 'good_qty', 'bad_qty', 'unchecked_qty', 'released_qty', 'returned_qty',
                 'scrapped_qty', 'inspection_ids', 'operation_ids', 'check_ids.quality_state',
                 'check_ids.can_pass_measurement_check', 'required_point_ids', 'failure_reported_at',
                 'disposition_ids.state', 'disposition_ids.quantity', 'disposition_ids.bucket')
    def _compute_ui_presentation(self):
        super()._compute_ui_presentation()
        for hold in self:
            hold.ui_can_disposition = bool(self.env.user.has_group('quality.group_quality_user')
                and hold._has_failure() and any(hold._available_incoming_quantity(bucket) > 0
                                                for bucket in ('bad', 'unchecked', 'good')))
            if hold.scrapped_qty and hold.remaining_qty:
                hold.ui_processing_state = 'partial'

    @api.depends('received_qty', 'inspection_ids.good_qty', 'inspection_ids.bad_qty',
                 'operation_ids.quantity', 'operation_ids.kind', 'operation_ids.bucket')
    def _compute_balances(self):
        super()._compute_balances()
        for hold in self:
            hold.scrapped_qty = sum(hold.operation_ids.filtered(lambda row: row.kind == 'scrap').mapped('quantity'))
            hold.remaining_qty -= hold.scrapped_qty

    def _available_incoming_quantity(self, bucket):
        available = super()._available_incoming_quantity(bucket)
        excluded = executing_claim(self.env)
        claims = self.sudo().disposition_ids.filtered(
            lambda row: row.state == 'confirmed' and row.bucket == bucket and row.id != excluded)
        return available - sum(claims.mapped('quantity'))

    def _execute(self, kind, bucket, quantity, reason, request_key):
        if isinstance(request_key, str) and request_key.startswith('disposition:'):
            claim = self.env['quality.incoming.disposition'].sudo().browse(executing_claim(self.env))
            if (not claim or claim.hold_id != self or claim.state != 'confirmed' or claim.kind not in ('return', 'deviation')
                    or request_key != 'disposition:%s' % claim.id):
                raise AccessError(_('Ключ рішення зарезервований для його захищеного виконання.'))
        return super()._execute(kind, bucket, quantity, reason, request_key)

    def _claim_incoming_quantity(self, kind, bucket, quantity, reason, request_key):
        self.ensure_one()
        self._require_group('quality.group_quality_user')
        self._lock()
        # The caller already has scoped hold access. Inspect its immutable
        # Stock evidence without granting generic Stock ACL or executing Stock.
        self.sudo()._check_source()
        if kind not in ('return', 'scrap', 'other', 'deviation') or bucket not in ('good', 'bad', 'unchecked'):
            raise ValidationError(_('Невідомий вид рішення вхідного контролю.'))
        if not isinstance(request_key, str) or not request_key or len(request_key) > 100:
            raise ValidationError(_('Некоректний ключ рішення.'))
        reason = (reason or '').strip()
        previous = self.sudo().disposition_ids.filtered(lambda row: row.request_key == request_key)
        if previous:
            if (previous.kind, previous.bucket, previous.quantity, previous.reason) != (kind, bucket, quantity, reason):
                raise ValidationError(_('Ключ вже використано для іншого рішення.'))
            return self.env['quality.incoming.disposition'].browse(previous.id)
        self._check_quantity(quantity)
        if not reason or not self._has_failure():
            raise UserError(_('Потрібні підтверджений брак та підстава рішення.'))
        if kind in ('scrap', 'deviation') and bucket != 'bad':
            raise UserError(_('Списання та відхилення доступні лише для підтвердженого суцільним контролем браку.'))
        if float_compare(quantity, self._available_incoming_quantity(bucket),
                         precision_rounding=self.uom_id.rounding) > 0:
            raise UserError(_('Ця кількість вже оброблена або зайнята іншим невиконаним рішенням.'))
        self.sudo()._check_stock(quantity)
        claim = self.env['quality.incoming.disposition'].sudo().with_context(incoming_context(self.env)).create({
            'hold_id': self.id, 'kind': kind, 'bucket': bucket, 'quantity': quantity, 'reason': reason,
            'request_key': request_key, 'decided_by_id': self.env.uid, 'state': 'confirmed'})
        self.message_post(body=_('Призначено рішення %(decision)s для %(quantity)s: %(reason)s',
                                 decision=claim.display_name, quantity=quantity, reason=reason))
        return self.env['quality.incoming.disposition'].browse(claim.id)

    def action_incoming_disposition(self):
        self.ensure_one()
        self._require_group('quality.group_quality_user')
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self._has_failure() or not self.remaining_qty:
            raise UserError(_('Рішення доступне для утриманого залишку після FAIL.'))
        bucket = next((name for name in ('bad', 'unchecked', 'good')
                       if self._available_incoming_quantity(name) > 0), False)
        if not bucket:
            raise UserError(_('Весь залишок уже зайнятий невиконаними рішеннями. Відкрийте їх у подробицях.'))
        wizard = self.env['quality.incoming.decision'].create({
            'hold_id': self.id, 'kind': 'allocate', 'bucket': bucket,
            'quantity': self._available_incoming_quantity(bucket), 'reason': ''})
        return {'type': 'ir.actions.act_window', 'name': _('Рішення щодо вхідного браку'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}


class IncomingDisposition(models.Model):
    _name = 'quality.incoming.disposition'
    _description = 'Рішення щодо частини вхідної партії'
    _order = 'id desc'
    _check_company_auto = True

    hold_id = fields.Many2one('quality.incoming.hold', required=True, readonly=True, ondelete='restrict', check_company=True)
    company_id = fields.Many2one(related='hold_id.company_id', store=True)
    receipt_id = fields.Many2one(related='hold_id.receipt_id')
    product_id = fields.Many2one(related='hold_id.product_id')
    lot_id = fields.Many2one(related='hold_id.lot_id')
    kind = fields.Selection([('return', 'Повернути постачальнику'), ('scrap', 'Списати'),
                             ('deviation', 'Дозвіл на відхилення'),
                             ('other', 'Інше: ручне опрацювання')], required=True, readonly=True)
    bucket = fields.Selection([('good', 'Придатні'), ('bad', 'Брак'), ('unchecked', 'Неперевірені')], required=True, readonly=True)
    quantity = fields.Float(string='Кількість', required=True, readonly=True, digits='Product Unit of Measure')
    reason = fields.Text(string='Підстава / коментар', required=True, readonly=True)
    request_key = fields.Char(required=True, readonly=True)
    decided_by_id = fields.Many2one('res.users', string='Рішення зафіксував', required=True, readonly=True)
    decided_at = fields.Datetime(string='Дата рішення', default=fields.Datetime.now, required=True, readonly=True)
    state = fields.Selection(string='Стан обробки', selection=[('confirmed', 'Очікує виконання'), ('executed', 'Виконано'),
                              ('cancelled', 'Скасовано з причиною')], required=True, readonly=True)
    operation_id = fields.Many2one('quality.incoming.operation', readonly=True, ondelete='restrict', check_company=True)
    cancelled_by_id = fields.Many2one('res.users', string='Скасував', readonly=True)
    cancelled_at = fields.Datetime(string='Дата скасування', readonly=True)
    cancellation_reason = fields.Text(string='Причина скасування', readonly=True)

    _sql_constraints = [('request_unique', 'unique(hold_id, request_key)', 'Це рішення вже зафіксовано.'),
                        ('positive_quantity', 'check(quantity > 0)', 'Кількість має бути додатною.')]

    def _compute_display_name(self):
        for row in self:
            label = dict(row._fields['kind']._description_selection(self.env)).get(row.kind, '')
            row.display_name = '%s / %s / %s: %s' % (row.sudo().receipt_id.name or '', row.id or '', label, row.quantity)

    @api.model_create_multi
    def create(self, vals_list):
        if not internal(self.env):
            raise AccessError(_('Рішення створює лише підтвердження вхідного контролю.'))
        return super().create(vals_list)

    def write(self, vals):
        if not internal(self.env):
            raise AccessError(_('Зафіксоване рішення незмінне; скасуйте його з причиною та створіть нове.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _keep_history(self):
        raise UserError(_('Історія рішень не видаляється.'))

    def _lock_claim(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.hold_id._lock()
        self.invalidate_recordset()
        self.hold_id.disposition_ids.invalidate_recordset()

    def action_execute(self):
        self.ensure_one()
        self.hold_id._require_group('stock.group_stock_user')
        self._lock_claim()
        if self.state == 'executed':
            return self.action_open_stock_document()
        if self.state != 'confirmed' or self.kind == 'other':
            raise UserError(_('Це рішення не дозволяє складський рух.'))
        hold = self.hold_id.with_context(**{CLAIM_CONTEXT: (CLAIM_OPERATION, self.id)})
        hold._check_source()
        if float_compare(self.quantity, hold._available_incoming_quantity(self.bucket),
                         precision_rounding=hold.uom_id.rounding) > 0:
            raise UserError(_('Кількість рішення більше не відповідає утриманому залишку.'))
        with self.env.cr.savepoint():
            if self.kind == 'return':
                operation = hold._execute('return', self.bucket, self.quantity, self.reason, 'disposition:%s' % self.id)
            elif self.kind == 'deviation':
                operation = hold._execute('release', self.bucket, self.quantity, self.reason, 'disposition:%s' % self.id)
            else:
                hold._check_stock(self.quantity)
                context = incoming_context(self.env)
                scrap = self.env['stock.scrap'].with_context(context).create({
                    'company_id': hold.company_id.id, 'product_id': hold.product_id.id,
                    'product_uom_id': hold.uom_id.id, 'lot_id': hold.lot_id.id,
                    'location_id': hold.location_id.id, 'package_id': hold.package_id.id,
                    'owner_id': hold.owner_id.id, 'scrap_qty': self.quantity,
                    'quality_incoming_disposition_id': self.id,
                    'origin': hold.receipt_id.name, 'should_replenish': False})
                scrap.action_validate()
                if scrap.state != 'done' or len(scrap.move_ids) != 1:
                    raise UserError(_('Штатне списання не проведено.'))
                lines = scrap.move_ids.move_line_ids.filtered(lambda line: line.quantity)
                if (not lines or any(line.state != 'done' or line.product_id != hold.product_id
                        or line.lot_id != hold.lot_id or line.owner_id != hold.owner_id
                        or line.package_id != hold.package_id or line.company_id != hold.company_id
                        or line.location_id != hold.location_id or line.location_dest_id != scrap.scrap_location_id
                        or not line.location_dest_id.scrap_location or line.location_dest_id.usage != 'inventory'
                        for line in lines)
                        or float_compare(sum(lines.mapped('quantity_product_uom')), self.quantity,
                                         precision_rounding=hold.uom_id.rounding)):
                    raise UserError(_('Проведені рядки списання не відповідають точному джерелу рішення.'))
                operation = self.env['quality.incoming.operation'].sudo().with_context(context).create({
                    'hold_id': hold.id, 'kind': 'scrap', 'bucket': self.bucket, 'quantity': self.quantity,
                    'reason': self.reason, 'request_key': 'disposition:%s' % self.id,
                    'executor_id': self.env.uid, 'move_id': scrap.move_ids.id, 'scrap_id': scrap.id})
            self.sudo().with_context(incoming_context(self.env)).write({'state': 'executed', 'operation_id': operation.id})
            self.hold_id.message_post(body=_('Виконано рішення %(decision)s: %(quantity)s.',
                                            decision=self.display_name, quantity=self.quantity))
        return self.action_open_stock_document()

    def _cancel_claim(self, reason):
        self.ensure_one()
        self.hold_id._require_group('quality.group_quality_user')
        self._lock_claim()
        if not (reason or '').strip():
            raise UserError(_('Вкажіть причину скасування.'))
        if self.state == 'cancelled':
            return True
        if self.state != 'confirmed':
            raise UserError(_('Виконане рішення не скасовується.'))
        self.sudo().with_context(incoming_context(self.env)).write({
            'state': 'cancelled', 'cancellation_reason': reason.strip(),
            'cancelled_by_id': self.env.uid, 'cancelled_at': fields.Datetime.now()})
        self.hold_id.message_post(body=_('Рішення %(decision)s скасовано: %(reason)s',
                                        decision=self.display_name, reason=reason.strip()))
        return True

    def action_cancel_reason(self):
        self.ensure_one()
        self.hold_id._require_group('quality.group_quality_user')
        wizard = self.env['quality.incoming.decision'].create({
            'hold_id': self.hold_id.id, 'disposition_id': self.id, 'kind': 'cancel_claim', 'reason': ''})
        return {'type': 'ir.actions.act_window', 'name': _('Скасування невиконаного рішення'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}

    def action_open_stock_document(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        operation = self.operation_id
        if not operation:
            raise UserError(_('Складський документ ще не створено.'))
        document = operation.scrap_id or operation.picking_id
        document.check_access_rights('read')
        document.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'res_model': document._name, 'res_id': document.id, 'view_mode': 'form'}


class IncomingOperationDisposition(models.Model):
    _inherit = 'quality.incoming.operation'

    picking_id = fields.Many2one(required=False)
    scrap_id = fields.Many2one('stock.scrap', readonly=True, ondelete='restrict', check_company=True)

    _sql_constraints = [('document_required', "check((kind = 'scrap' AND scrap_id IS NOT NULL AND picking_id IS NULL) OR (kind != 'scrap' AND picking_id IS NOT NULL AND scrap_id IS NULL))", 'Складський документ не відповідає виду операції.'),
                        ('scrap_unique', 'unique(scrap_id)', 'Це списання вже враховане.')]


class IncomingDecisionDisposition(models.TransientModel):
    _inherit = 'quality.incoming.decision'

    kind = fields.Selection(selection_add=[('allocate', 'Призначити рішення'), ('cancel_claim', 'Скасувати рішення')],
                            ondelete={'allocate': 'cascade', 'cancel_claim': 'cascade'})
    disposition_kind = fields.Selection([('return', 'Повернути постачальнику'), ('scrap', 'Списати'),
                                         ('other', 'Інше: ручне опрацювання')], string='Дія щодо браку', default='return')
    disposition_id = fields.Many2one('quality.incoming.disposition', string='Рішення щодо браку', readonly=True)

    def action_confirm(self):
        self.ensure_one()
        if self.kind == 'allocate':
            claim = self.hold_id._claim_incoming_quantity(
                self.disposition_kind, self.bucket, self.quantity, self.reason, self.request_key)
            return {'type': 'ir.actions.act_window', 'res_model': claim._name, 'res_id': claim.id, 'view_mode': 'form'}
        if self.kind == 'cancel_claim':
            if not self.disposition_id or self.disposition_id.hold_id != self.hold_id:
                raise UserError(_('Рішення не належить вибраній вхідній партії.'))
            self.disposition_id._cancel_claim(self.reason)
            return {'type': 'ir.actions.act_window_close'}
        return super().action_confirm()


class IncomingPickingDisposition(models.Model):
    _inherit = 'stock.picking'

    ui_incoming_can_disposition = fields.Boolean(related='ui_incoming_hold_id.ui_can_disposition', compute_sudo=False)

    def action_ui_incoming_disposition(self):
        return self._ui_incoming_hold().action_incoming_disposition()


class IncomingAlertDisposition(models.Model):
    _inherit = 'quality.alert'

    ui_incoming_can_disposition = fields.Boolean(related='incoming_hold_id.ui_can_disposition', compute_sudo=False)

    def action_incoming_disposition(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self.incoming_hold_id:
            raise UserError(_('Це не сповіщення вхідного контролю.'))
        return self.incoming_hold_id.action_incoming_disposition()


class IncomingScrapDisposition(models.Model):
    _inherit = 'stock.scrap'

    quality_incoming_disposition_id = fields.Many2one(
        'quality.incoming.disposition', readonly=True, copy=False, ondelete='restrict', check_company=True)

    def _check_incoming_disposition(self):
        if self.sudo().filtered('quality_incoming_disposition_id') and not internal(self.env):
            raise AccessError(_('Списання вхідного рішення виконується лише один раз з його картки.'))

    @api.model_create_multi
    def create(self, vals_list):
        if not internal(self.env):
            if any(vals.get('quality_incoming_disposition_id') for vals in vals_list):
                raise AccessError(_('Зв’язок зі списанням встановлює процес вхідного контролю.'))
            vals_list = [dict(vals, quality_incoming_disposition_id=False) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if not internal(self.env) and 'quality_incoming_disposition_id' in vals:
            raise AccessError(_('Джерело списання незмінне.'))
        if set(vals) - {'message_follower_ids', 'message_partner_ids', 'message_main_attachment_id'}:
            self._check_incoming_disposition()
        return super().write(vals)

    def action_validate(self):
        self._check_incoming_disposition()
        return super().action_validate()

    def do_scrap(self):
        self._check_incoming_disposition()
        return super().do_scrap()

    def _prepare_move_values(self):
        self._check_incoming_disposition()
        values = super()._prepare_move_values()
        if self.quality_incoming_disposition_id:
            values['quality_incoming_hold_id'] = self.quality_incoming_disposition_id.hold_id.id
        return values

    @api.ondelete(at_uninstall=False)
    def _keep_incoming_disposition(self):
        self._check_incoming_disposition()


class IncomingScrapMoveDisposition(models.Model):
    _inherit = 'stock.move'

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['scrap_id']).get('scrap_id')
        scraps = self.env['stock.scrap'].browse(sorted({
            vals.get('scrap_id', default) for vals in vals_list if vals.get('scrap_id', default)}))
        scraps._check_incoming_disposition()
        return super().create(vals_list)

    def write(self, vals):
        if not internal(self.env) and 'scrap_id' in vals:
            (self.sudo().scrap_id | self.env['stock.scrap'].sudo().browse(vals.get('scrap_id')))._check_incoming_disposition()
        return super().write(vals)
