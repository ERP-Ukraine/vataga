"""Explicit constructor/GQAR permission for one claimed bad incoming scope.

Native Approvals owns votes; native Stock owns quantities. No QC is made PASS.
"""
from markupsafe import Markup

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_compare

from .incoming_hold import incoming_context
from .incoming_disposition import executing_claim
from .collective_mrb import ApprovalRequestMRB, mrb_context, mrb_internal


LINK = 'quality_incoming_disposition_id'


class IncomingDeviationPoint(models.Model):
    _inherit = 'quality.point'

    incoming_deviation_category_id = fields.Many2one(
        'approval.category', string='Погодження відхилення: конструктор / GQAR', ondelete='restrict',
        groups='quality.group_quality_manager', domain="[('approval_type', '=', False)]")

    def write(self, vals):
        requests = self.env['approval.request']
        if 'incoming_deviation_category_id' in vals:
            if not self.env.user.has_group('quality.group_quality_manager'):
                raise AccessError(_('Маршрут відхилення налаштовує Quality Manager.'))
            self.check_access_rights('write')
            self.check_access_rule('write')
            requests = self.env['approval.request'].sudo().search([
                (LINK + '.hold_id.required_point_ids', 'in', self.ids),
                ('quality_mrb_invalidated_at', '=', False)])
            requests._quality_mrb_lock_metadata()
        result = super().write(vals)
        requests._quality_mrb_invalidate(_('Змінено маршрут погодження відхилення контрольної точки.'))
        return result

    @api.ondelete(at_uninstall=False)
    def _keep_deviation_route_history(self):
        if self.env['approval.request'].sudo().search_count([
                (LINK + '.hold_id.required_point_ids', 'in', self.ids)], limit=1):
            raise UserError(_('Контрольна точка з історією відхилень не видаляється.'))


class IncomingDeviationCategoryMember(models.Model):
    _inherit = 'approval.category.approver'

    quality_incoming_role = fields.Selection(
        [('constructor', 'Конструктор'), ('gqar', 'GQAR')], string='Роль у погодженні відхилення')
    # Existing category member create/write/unlink already locks and invalidates
    # all linked requests, including role changes. No security group is added.


class IncomingDeviationHold(models.Model):
    _inherit = 'quality.incoming.hold'

    def _incoming_deviation_authorized(self, quantity, request_key):
        self.ensure_one()
        claim = self.env['quality.incoming.disposition'].browse(executing_claim(self.env))
        if (not claim or claim.hold_id != self or claim.kind != 'deviation'
                or claim.state != 'confirmed' or claim.quantity != quantity
                or request_key != 'disposition:%s' % claim.id):
            return False
        claim.deviation_request_id._incoming_require_consensus()
        return True


class IncomingDeviationDisposition(models.Model):
    _inherit = 'quality.incoming.disposition'

    deviation_request_id = fields.Many2one('approval.request', string='Погодження відхилення',
                                          readonly=True, copy=False, ondelete='restrict')
    deviation_status = fields.Selection(related='deviation_request_id.request_status', string='Погодження')

    @api.model_create_multi
    def create(self, vals_list):
        # The verified hold action preserves caller context: never accept a
        # default_* pre-approved request even on this internally created row.
        return super().create([dict(vals, deviation_request_id=False) for vals in vals_list])

    def _deviation_policy(self):
        self.ensure_one()
        hold = self.sudo().hold_id
        points = hold.required_point_ids
        categories = points.incoming_deviation_category_id
        if (not points or any(not point.incoming_deviation_category_id for point in points)
                or len(categories) != 1):
            raise UserError(_('Усі обов’язкові контрольні точки повинні мати один явно налаштований маршрут відхилення.'))
        category = categories
        members = category.approver_ids.sorted('id')
        users = members.user_id
        roles = members.mapped('quality_incoming_role')
        if (not category.active or category.approval_type or category.company_id != hold.company_id
                or not members or len(members) > 2 or len(users) != len(members)
                or len(set(roles)) != len(members) or any(not role for role in roles)
                or any(not member.required for member in members)
                or category.approval_minimum != len(members) or category.manager_approval
                or category.approver_sequence):
            raise UserError(_('Потрібні конструктор, GQAR або обидва: різні чинні користувачі, '
                              'кожна роль один раз, усі обов’язкові, без менеджера чи послідовності.'))
        for user in users:
            if not user.active or user.share or hold.company_id not in user.company_ids:
                raise UserError(_('Погоджувач повинен бути чинним внутрішнім користувачем компанії.'))
            self.env['approval.request'].with_user(user).check_access_rights('read')
            self.env['approval.approver'].with_user(user).check_access_rights('write')
        return {'category_id': category.id, 'points': sorted(points.ids),
                'members': [{'id': row.id, 'user_id': row.user_id.id, 'role': row.quality_incoming_role}
                            for row in members]}

    def _deviation_snapshot(self):
        self.ensure_one()
        claim = self.sudo()
        hold = claim.hold_id
        hold._check_source()
        if claim.kind != 'deviation' or claim.bucket != 'bad' or not hold._has_failure():
            raise UserError(_('Відхилення стосується лише доведеного вхідного браку.'))
        return {'claim_id': claim.id, 'hold_id': hold.id, 'quantity': claim.quantity,
                'bucket': claim.bucket, 'reason': claim.reason, 'company_id': hold.company_id.id,
                'receipt_line_id': hold.receipt_line_id.id, 'product_id': hold.product_id.id,
                'lot_id': hold.lot_id.id, 'owner_id': hold.owner_id.id, 'package_id': hold.package_id.id,
                'source_id': hold.location_id.id, 'destination_id': hold.destination_id.id,
                'policy': claim._deviation_policy()}

    def action_send_deviation(self):
        self.ensure_one()
        self.hold_id._require_group('quality.group_quality_user')
        self._lock_claim()
        if self.state != 'confirmed' or self.kind != 'deviation':
            raise UserError(_('Надіслати можна лише чинне рішення про відхилення.'))
        if self.deviation_request_id:
            return self.action_open_deviation()
        # Serialize a first request with configuration changes that cannot yet
        # discover this uncommitted request. A row lock alone leaves a stale
        # REPEATABLE READ snapshot; touching the policy rows enables native retry.
        points = self.sudo().hold_id.required_point_ids.sorted('id')
        points.write({'write_date': fields.Datetime.now()})
        points.flush_recordset(['write_date'])
        categories = points.incoming_deviation_category_id.sorted('id')
        categories.write({'write_date': fields.Datetime.now()})
        categories.flush_recordset(['write_date'])
        snapshot = self._deviation_snapshot()
        policy = snapshot['policy']
        with self.env.cr.savepoint():
            request = self.env['approval.request'].with_context(mrb_context(self.env)).create({
                'name': _('Відхилення %s', self.display_name), 'category_id': policy['category_id'],
                'request_owner_id': self.env.uid, LINK: self.id,
                'quality_mrb_revision': 1, 'quality_mrb_snapshot': snapshot,
                'reason': Markup('<p>%s</p><p>%s — %s; %s: %s; %s: %s</p>') % (
                    self.reason, self.sudo().receipt_id.name, self.sudo().product_id.display_name,
                    _('Партія'), self.sudo().lot_id.display_name or '', _('Кількість'), self.quantity),
                'approver_ids': [Command.create({'user_id': row['user_id'], 'required': True})
                                 for row in policy['members']]})
            self.sudo().with_context(incoming_context(self.env)).write({'deviation_request_id': request.id})
            request.with_context(mrb_context(self.env)).action_confirm()
            for row in request.approver_ids:
                row.with_user(row.user_id).check_access_rule('write')
                request.with_user(row.user_id).check_access_rule('read')
            self.hold_id.message_post(body=_('Відхилення надіслано на всі обов’язкові погодження: %s', request.display_name))
        return self.action_open_deviation()

    def action_open_deviation(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        request = self.deviation_request_id
        if not request:
            raise UserError(_('Погодження ще не надіслано.'))
        request.check_access_rights('read')
        request.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'res_model': request._name, 'res_id': request.id, 'view_mode': 'form'}

    def action_execute(self):
        self.ensure_one()
        if self.kind != 'deviation' or self.state == 'executed':
            return super().action_execute()
        self.hold_id._require_group('quality.group_quality_user')
        self.hold_id._require_group('stock.group_stock_user')
        self._lock_claim()
        self.deviation_request_id._incoming_require_consensus()
        with self.env.cr.savepoint():
            result = super().action_execute()
            hold = self.hold_id
            operation = self.operation_id
            lines = operation.move_id.move_line_ids.filtered(lambda line: line.quantity)
            if (not lines or operation.kind != 'release' or operation.bucket != 'bad'
                    or any(line.state != 'done' or line.product_id != hold.product_id
                           or line.company_id != hold.company_id or line.lot_id != hold.lot_id
                           or line.owner_id != hold.owner_id or line.package_id != hold.package_id
                           or line.result_package_id != hold.package_id
                           or line.location_id != hold.location_id or line.location_dest_id != hold.destination_id
                           for line in lines)
                    or float_compare(sum(lines.mapped('quantity_product_uom')), self.quantity,
                                     precision_rounding=hold.uom_id.rounding)):
                raise UserError(_('Фактичне приймання не відповідає погодженому відхиленню. Рух скасовано.'))
        return result

    def _cancel_claim(self, reason):
        result = super()._cancel_claim(reason)
        self.deviation_request_id._quality_mrb_invalidate(reason)
        return result


class IncomingDeviationDecision(models.TransientModel):
    _inherit = 'quality.incoming.decision'

    disposition_kind = fields.Selection(selection_add=[('deviation', 'Дозвіл на відхилення')])


class IncomingDeviationRequest(models.Model):
    _inherit = 'approval.request'

    quality_incoming_disposition_id = fields.Many2one('quality.incoming.disposition', string='Вхідне відхилення',
                                                     readonly=True, copy=False, ondelete='restrict', index=True)
    _sql_constraints = [('incoming_claim_unique', 'unique(quality_incoming_disposition_id)', 'Погодження цього рішення вже існує.')]

    @api.model_create_multi
    def create(self, vals_list):
        if not mrb_internal(self.env):
            if any(vals.get(LINK) for vals in vals_list):
                raise AccessError(_('Заявку створює лише передача рішення вхідного контролю.'))
            vals_list = [dict(vals, **{LINK: False}) for vals in vals_list]
        if any(vals.get(LINK) and vals.get('quality_mrb_alert_id') for vals in vals_list):
            raise UserError(_('Вхідне відхилення не є рішенням виробничого MRB.'))
        return super().create(vals_list)

    def write(self, vals):
        if LINK in vals and not mrb_internal(self.env):
            raise AccessError(_('Джерело відхилення незмінне.'))
        return super().write(vals)

    def _quality_mrb_lock_metadata(self):
        incoming = self.sudo().filtered(LINK).sorted('id')
        for hold in incoming.quality_incoming_disposition_id.hold_id.sorted('id'):
            hold._lock()
        for request in incoming:
            request.with_context(mrb_context(self.env)).write({'write_date': fields.Datetime.now()})
        incoming.invalidate_recordset()
        return super()._quality_mrb_lock_metadata()

    def _incoming_validate(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        request = self.sudo()
        claim = request.quality_incoming_disposition_id
        if (not claim or claim.state != 'confirmed' or claim.deviation_request_id != request
                or claim.company_id not in self.env.companies or self.quality_mrb_invalidated_at
                or self.company_id != claim.company_id or self.approval_type
                or self.quality_mrb_snapshot != claim._deviation_snapshot()):
            raise UserError(_('Погодження не відповідає чинному рішенню або маршруту відхилення.'))
        expected = sorted(row['user_id'] for row in self.quality_mrb_snapshot['policy']['members'])
        if (len(self.approver_ids) != len(expected) or sorted(self.approver_ids.user_id.ids) != expected
                or any(not row.required for row in self.approver_ids)):
            raise UserError(_('Потрібні всі налаштовані погоджувачі цієї версії.'))
        return claim

    def _incoming_actor(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self.env.user.active or self.env.user.share:
            raise AccessError(_('Потрібен чинний внутрішній погоджувач.'))
        row = self.approver_ids.filtered(lambda item: item.user_id == self.env.user)
        if len(row) != 1:
            raise AccessError(_('Дозволений лише власний голос призначеного погоджувача.'))
        row.check_access_rights('write')
        row.check_access_rule('write')
        return row

    def action_confirm(self):
        if self.sudo().filtered(LINK) and not mrb_internal(self.env):
            raise UserError(_('Відхилення надсилає лише рішення вхідного контролю.'))
        return super().action_confirm()

    def action_approve(self, *args, **kwargs):
        if not self.sudo().filtered(LINK):
            return super().action_approve(*args, **kwargs)
        self.ensure_one()
        if args or kwargs:
            raise AccessError(_('Передавати чужий голос заборонено.'))
        self._incoming_actor()
        self._quality_mrb_lock_metadata()
        self._incoming_validate()
        row = self._incoming_actor()
        if row.status == 'approved':
            return True
        if row.status != 'pending' or self.request_status != 'pending':
            raise UserError(_('Це погодження не очікує вашого голосу.'))
        super(ApprovalRequestMRB, self.with_context(mrb_context(self.env))).action_approve()
        if self.approver_ids.filtered(lambda item: item.user_id == self.env.user).status != 'approved':
            raise UserError(_('Штатне погодження не зафіксувало власний голос.'))
        return True

    def _incoming_require_consensus(self):
        if not self:
            raise UserError(_('Спершу отримайте всі погодження відхилення.'))
        self.ensure_one()
        self._incoming_validate()
        if self.request_status != 'approved' or any(row.status != 'approved' for row in self.approver_ids):
            raise UserError(_('Потрібні всі обов’язкові погодження відхилення.'))
        return True

    def action_refuse(self, *args, **kwargs):
        if not self.sudo().filtered(LINK):
            return super().action_refuse(*args, **kwargs)
        self.ensure_one()
        if args or kwargs:
            raise AccessError(_('Відмова стосується лише власного голосу.'))
        self._incoming_actor()
        return self._quality_mrb_reason_action('refuse')

    def _quality_mrb_invalidate(self, reason):
        if not (reason or '').strip():
            raise UserError(_('Вкажіть причину відкликання.'))
        for request in self.sudo().filtered(LINK):
            claim = request.quality_incoming_disposition_id
            if request.quality_mrb_invalidated_at or claim.state == 'executed':
                continue
            request.with_context(mrb_context(self.env)).write({
                'quality_mrb_invalidated_at': fields.Datetime.now(), 'quality_mrb_invalidation_reason': reason})
            if claim.state == 'confirmed':
                claim.with_context(incoming_context(self.env)).write({
                    'state': 'cancelled', 'cancellation_reason': reason, 'cancelled_by_id': self.env.uid,
                    'cancelled_at': fields.Datetime.now()})
            claim.hold_id.message_post(body=_('Відхилення відкликано, кількість знову доступна для вибору дії: %s', reason),
                                       author_id=self.env.user.partner_id.id)
        return super()._quality_mrb_invalidate(reason)

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == 'form' and arch.xpath(".//field[@name='quality_incoming_disposition_id']"):
            for node in arch.iter('field'):
                if node.get('name') in {'name', 'request_owner_id', 'category_id', 'reason', 'approver_ids'}:
                    node.set('readonly', '%s or (%s)' % (LINK, node.get('readonly') or 'False'))
                if node.get('name') in {'contract_type', 'incoterm_id', 'payment_term_id', 'currency_id', 'date_start', 'date_end'}:
                    node.set('invisible', '%s or (%s)' % (LINK, node.get('invisible') or 'False'))
            for node in arch.iter('button'):
                if node.get('name') in {'action_confirm', 'action_cancel', 'action_draft', 'action_withdraw'}:
                    node.set('invisible', '%s or (%s)' % (LINK, node.get('invisible') or 'False'))
        return arch, view


class IncomingDeviationReturn(models.TransientModel):
    _inherit = 'quality.mrb.return'

    def action_confirm(self):
        self.ensure_one()
        request = self.request_id
        if not request.sudo().quality_incoming_disposition_id:
            return super().action_confirm()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if self.mode != 'refuse' or not (self.reason or '').strip():
            raise UserError(_('Потрібна причина відмови погоджувача.'))
        request._incoming_actor()
        request._quality_mrb_lock_metadata()
        request._incoming_validate()
        row = request._incoming_actor()
        if row.status not in ('pending', 'approved'):
            raise UserError(_('Це погодження не очікує вашого рішення.'))
        super(ApprovalRequestMRB, request.with_context(mrb_context(self.env))).action_refuse()
        request._quality_mrb_invalidate(self.reason.strip())
        return {'type': 'ir.actions.act_window_close'}
