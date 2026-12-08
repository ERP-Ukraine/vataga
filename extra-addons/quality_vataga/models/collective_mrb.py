"""Versioned unanimous MRB on native Approvals; Stock executors are unchanged."""
from markupsafe import Markup

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .quality_alert import APPROVAL_GROUP, BOARD_STAGE_XMLIDS, QualityAlert as BoardAlert
from .production_residual_stock import case_context


MRB_CONTEXT = 'quality_vataga_mrb'
MRB_OPERATION = object()
ALERT_META = {'quality_mrb_required', 'quality_mrb_request_id', 'quality_mrb_request_ids'}
REQUEST_META = {'quality_mrb_alert_id', 'quality_mrb_revision', 'quality_mrb_snapshot',
                'quality_mrb_invalidated_at', 'quality_mrb_invalidation_reason'}
DECISION_FIELDS = {'team_id', 'decision_type', 'decision_reason', 'reason_id', 'approval_user_id',
                   'company_id', 'product_id', 'product_tmpl_id', 'lot_id', 'check_id', 'picking_id',
                   'full_control_line_ids'}
CATEGORY_POLICY = {'approver_ids', 'approval_minimum', 'manager_approval', 'approver_sequence',
                   'approval_type', 'company_id', 'active'}


def mrb_internal(env):
    return env.context.get(MRB_CONTEXT) is MRB_OPERATION


def mrb_context(env):
    return dict(env.context, **{MRB_CONTEXT: MRB_OPERATION})


def requests_for_categories(env, categories):
    return env['approval.request'].sudo().search([
        ('category_id', 'in', categories.ids),
        '|', ('quality_mrb_alert_id', '!=', False), ('quality_incoming_disposition_id', '!=', False),
        ('quality_mrb_invalidated_at', '=', False)])


class QualityTeamMRB(models.Model):
    _inherit = 'quality.alert.team'

    quality_mrb_category_id = fields.Many2one(
        'approval.category', string='Колективний MRB', ondelete='restrict',
        groups='quality.group_quality_manager',
        domain="[('approval_type', '=', False)]",
        help='Окрема незакупочна категорія: всі явно налаштовані погоджувачі обов’язкові. '
             'Права користувачам не призначаються. Історичні рішення не переносяться.')

    def write(self, vals):
        requests = self.env['approval.request']
        if 'quality_mrb_category_id' in vals:
            if not self.env.user.has_group('quality.group_quality_manager'):
                raise AccessError(_('Команду MRB налаштовує Quality Manager.'))
            self.check_access_rights('write')
            self.check_access_rule('write')
            requests = self.env['approval.request'].sudo().search([
                ('quality_mrb_alert_id.team_id', 'in', self.ids),
                ('quality_mrb_invalidated_at', '=', False)])
            requests._quality_mrb_lock_metadata()
        result = super().write(vals)
        requests._quality_mrb_invalidate(_('Змінено категорію колективного MRB команди.'))
        return result

    @api.ondelete(at_uninstall=False)
    def _quality_mrb_keep_team(self):
        if self.env['quality.alert'].sudo().search_count([
                ('team_id', 'in', self.ids), ('quality_mrb_required', '=', True)], limit=1):
            raise UserError(_('Команда з історією MRB не видаляється.'))


class ApprovalCategoryMRB(models.Model):
    _inherit = 'approval.category'

    def write(self, vals):
        requests = self.env['approval.request']
        if CATEGORY_POLICY & vals.keys():
            self.check_access_rights('write')
            self.check_access_rule('write')
            requests = requests_for_categories(self.env, self)
            requests._quality_mrb_lock_metadata()
        result = super().write(vals)
        requests._quality_mrb_invalidate(_('Змінено політику або склад колективного MRB.'))
        return result

    @api.ondelete(at_uninstall=False)
    def _quality_mrb_keep_category(self):
        if self.env['approval.request'].sudo().search_count([
                ('category_id', 'in', self.ids), '|', ('quality_mrb_alert_id', '!=', False),
                ('quality_incoming_disposition_id', '!=', False)], limit=1):
            raise UserError(_('Категорія з історією MRB не видаляється.'))


class UserMRBHistory(models.Model):
    _inherit = 'res.users'

    @api.ondelete(at_uninstall=False)
    def _quality_mrb_keep_voter(self):
        if self.env['approval.approver'].sudo().search_count([
                ('user_id', 'in', self.ids), '|', ('request_id.quality_mrb_alert_id', '!=', False),
                ('request_id.quality_incoming_disposition_id', '!=', False)], limit=1):
            raise UserError(_('Учасника з історією MRB можна архівувати, але не видаляти.'))


class ApprovalCategoryApproverMRB(models.Model):
    _inherit = 'approval.category.approver'

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['category_id']).get('category_id')
        categories = self.env['approval.category'].browse(sorted({
            vals.get('category_id', default) for vals in vals_list if vals.get('category_id', default)}))
        requests = requests_for_categories(self.env, categories)
        # ORM permissions are checked before touching any protected case.
        self.check_access_rights('create')
        categories.check_access_rule('write')
        requests._quality_mrb_lock_metadata()
        result = super().create(vals_list)
        requests._quality_mrb_invalidate(_('Змінено склад обов’язкових погоджувачів MRB.'))
        return result

    def write(self, vals):
        self.check_access_rights('write')
        self.check_access_rule('write')
        categories = self.category_id | self.env['approval.category'].browse(vals.get('category_id'))
        requests = requests_for_categories(self.env, categories)
        requests._quality_mrb_lock_metadata()
        result = super().write(vals)
        requests._quality_mrb_invalidate(_('Змінено склад обов’язкових погоджувачів MRB.'))
        return result

    def unlink(self):
        self.check_access_rights('unlink')
        self.check_access_rule('unlink')
        requests = requests_for_categories(self.env, self.category_id)
        requests._quality_mrb_lock_metadata()
        result = super().unlink()
        requests._quality_mrb_invalidate(_('Змінено склад обов’язкових погоджувачів MRB.'))
        return result


class QualityAlertMRB(models.Model):
    _inherit = 'quality.alert'

    quality_mrb_required = fields.Boolean(string='Колективний MRB', readonly=True, copy=False)
    quality_mrb_request_id = fields.Many2one('approval.request', string='Поточне погодження MRB',
                                            readonly=True, copy=False, ondelete='restrict')
    quality_mrb_request_ids = fields.One2many('approval.request', 'quality_mrb_alert_id',
                                             string='Історія версій MRB', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        if not mrb_internal(self.env) and any(any(vals.get(key) for key in ALERT_META) for vals in vals_list):
            raise AccessError(_('Зв’язок колективного MRB встановлює лише перевірений процес.'))
        prepared = [dict(vals, quality_mrb_required=False, quality_mrb_request_id=False,
                         quality_mrb_request_ids=[]) for vals in vals_list]
        records = super().create(prepared)
        for alert in records:
            if alert._quality_mrb_configured():
                alert._quality_mrb_write_metadata({'quality_mrb_required': True})
        return records

    def _quality_mrb_configured(self):
        self.ensure_one()
        case = self.sudo()
        return bool(not case.incoming_hold_id and not case.check_id.incoming_hold_id
                    and case.picking_id.picking_type_id.code != 'incoming'
                    and case.check_id.picking_id.picking_type_id.code != 'incoming'
                    and case.team_id.quality_mrb_category_id)

    def write(self, vals):
        if not mrb_internal(self.env):
            if ALERT_META & vals.keys():
                raise AccessError(_('Обсяг та історія колективного MRB змінюються лише перевіреними діями.'))
            if DECISION_FIELDS & vals.keys():
                for alert in self.filtered('quality_mrb_request_id'):
                    request = alert.sudo().quality_mrb_request_id
                    if not request.quality_mrb_invalidated_at:
                        raise UserError(_('Спершу поверніть невиконане рішення MRB на доопрацювання.'))
        return super().write(vals)

    def _quality_mrb_write_metadata(self, values):
        """Only verified callers; never grants Stock rights or impersonates voters."""
        return super(BoardAlert, self.sudo().with_context(mrb_context(self.env))).write(values)

    def _quality_mrb_policy(self):
        self.ensure_one()
        case = self.sudo()
        category = case.team_id.quality_mrb_category_id
        if not category or not category.active or category.approval_type:
            raise UserError(_('Налаштуйте окрему незакупочну категорію MRB вибраної команди.'))
        members = category.approver_ids
        users = members.user_id
        if (not members or len(users) != len(members) or any(not row.required for row in members)
                or category.approval_minimum != len(members) or category.manager_approval
                or category.approver_sequence or category.company_id != case.company_id):
            raise UserError(_('MRB потребує всіх явно призначених обов’язкових погоджувачів цієї компанії; '
                              'мінімум дорівнює їх кількості, без менеджера або послідовності.'))
        for user in users:
            if (not user.active or user.share or case.company_id not in user.company_ids
                    or not user.has_group(APPROVAL_GROUP)):
                raise UserError(_('Кожному погоджувачу потрібні чинні права техради та доступ до компанії.'))
            self.env['approval.request'].with_user(user).check_access_rights('read')
            self.env['approval.approver'].with_user(user).check_access_rights('write')
        if not case.approval_user_id or case.approval_user_id not in users:
            raise UserError(_('Призначений виконавець техради має бути одним з обов’язкових погоджувачів.'))
        return {'category_id': category.id, 'users': sorted(users.ids),
                'minimum': category.approval_minimum, 'team_id': case.team_id.id}

    def _quality_mrb_snapshot(self):
        self.ensure_one()
        case = self.sudo()
        result = {'alert_id': case.id, 'company_id': case.company_id.id,
                'product_id': case.product_id.id, 'lot_id': case.lot_id.id,
                'check_id': case.check_id.id, 'production_id': case.check_id.production_id.id,
                'decision_type': case.decision_type, 'decision_reason': case.decision_reason or '',
                'reason_id': case.reason_id.id, 'executor_id': case.approval_user_id.id,
                'full_control': [{'id': row.id, 'date': str(row.date), 'checked': row.checked_qty,
                                  'good': row.good_qty, 'bad': row.bad_qty, 'inspector_id': row.inspector_id.id}
                                 for row in case.full_control_line_ids.sorted('id')],
                'policy': self._quality_mrb_policy(), 'stock': self._prepare_board_quarantine_approval()}
        request = case.quality_mrb_request_id
        # Preserve pre-existing versions with a known cause. Every new C
        # revision binds the native analysis text as well as the decision.
        if case.production_case_mo_id and (not request or request.quality_mrb_invalidated_at
                or 'action_corrective' in (request.quality_mrb_snapshot or {})):
            result['action_corrective'] = case.action_corrective or ''
        return result

    def _quality_mrb_requires_root_cause(self):
        """Final C decisions retain their gate; investigations specialize it."""
        return bool(self.production_case_mo_id)

    def _quality_mrb_record_consensus(self):
        if self.production_case_mo_id:
            event = self._authority_event('confirmed', self.decision_reason,
                                          scope=self.production_residual_approval)
            self.sudo().with_context(case_context(self.env)).write({'production_current_decision_id': event.id})

    def _quality_mrb_request_reason(self, snapshot):
        self.ensure_one()
        # The existing master has scoped case access, not generic stock.lot
        # access. Render already-authorized case metadata without granting it.
        case = self.sudo()
        rows = snapshot['stock'].get('production_residual_approval', [])
        quantity = sum(row['quantity'] for row in rows) if rows else snapshot['stock'].get('board_quantity')
        unit_ids = sorted({uid for row in rows for uid in row.get('held_unit_ids', [])})
        units = self.env['quality.production.unit'].sudo().browse(unit_ids)
        proposal = 'production_case_proposal' if case.production_case_mo_id else 'decision_type'
        decision = dict(self._fields[proposal]._description_selection(self.env)).get(case.decision_type)
        result = Markup('<p><strong>%s</strong></p><p>%s</p>') % (decision or '', case.decision_reason or '')
        result += Markup('<p>%s: %s<br/>MO: %s<br/>QC: %s<br/>%s: %s</p>') % (
            _('Товар'), case.product_id.display_name or '', case.check_id.production_id.display_name or '',
            case.check_id.display_name or '', _('Партія / серія'), case.lot_id.display_name or '')
        if quantity is not None:
            result += Markup('<p>%s: <strong>%s</strong></p>') % (_('Лише підтверджений залишок карантину, шт.'), quantity)
        if units:
            result += Markup('<p>%s: %s</p>') % (_('Фізичні вироби'), ', '.join(units.mapped('name')))
        if snapshot.get('action_corrective'):
            result += Markup('<p><strong>%s</strong></p>%s') % (
                _('Результати аналізу / виправні дії'), Markup(snapshot['action_corrective']))
        return result

    def action_send_for_board_approval(self):
        self.ensure_one()
        self._check_incoming_board_action()
        collective = self._quality_mrb_collective()
        if not collective:
            return super().action_send_for_board_approval()
        self._lock_board_records()
        if self.quality_mrb_request_id and not self.quality_mrb_request_id.quality_mrb_invalidated_at:
            return self.action_open_quality_mrb()
        policy = self._quality_mrb_policy()
        # Existing C master, root-cause, snapshot and stage guards stay authoritative.
        with self.env.cr.savepoint():
            super().action_send_for_board_approval()
            snapshot = self._quality_mrb_snapshot()
            previous = self.sudo().quality_mrb_request_ids
            revision = max(previous.mapped('quality_mrb_revision') or [0]) + 1
            request = self.env['approval.request'].with_context(mrb_context(self.env)).create({
                'name': _('MRB %(alert)s / v%(revision)s', alert=self.display_name, revision=revision),
                'category_id': policy['category_id'], 'request_owner_id': self.env.uid,
                'reason': self._quality_mrb_request_reason(snapshot),
                'quality_mrb_alert_id': self.id, 'quality_mrb_revision': revision,
                'quality_mrb_snapshot': snapshot,
                'approver_ids': [Command.create({'user_id': uid, 'required': True}) for uid in policy['users']]})
            self._quality_mrb_write_metadata({'quality_mrb_required': True, 'quality_mrb_request_id': request.id})
            request.with_context(mrb_context(self.env)).action_confirm()
            self.message_post(body=_('Колективний MRB: надіслано версію %s; потрібні всі обов’язкові погодження.', revision))
        return self.action_open_quality_mrb()

    def action_approve_technical_board(self):
        self.ensure_one()
        if self._quality_mrb_collective():
            self._check_incoming_board_action()
            self._quality_mrb_policy()
            if not self.quality_mrb_request_id:
                raise UserError(_('Передайте точну версію рішення на колективний MRB.'))
            # Direct old RPC cannot turn a single approval into consensus.
            return self.action_open_quality_mrb()
        return super().action_approve_technical_board()

    def action_execute_board_quarantine(self):
        for alert in self.filtered(lambda case: case._quality_mrb_collective()):
            if alert.sudo().production_case_mo_id:
                alert._authority_actor('board')
            alert._lock_board_records()
            # Stock execution creates child audit rows without necessarily
            # updating Alert itself. Touch the same version as voting/rework:
            # FOR UPDATE alone cannot refresh an old REPEATABLE READ snapshot.
            alert._quality_mrb_write_metadata({'write_date': fields.Datetime.now()})
            if not alert._quality_mrb_executed():
                alert._quality_mrb_policy()
                if not alert.quality_mrb_request_id:
                    raise UserError(_('Немає підтвердженої версії колективного MRB.'))
                alert.quality_mrb_request_id._quality_mrb_require_consensus()
        return super().action_execute_board_quarantine()

    def _quality_mrb_collective(self):
        self.ensure_one()
        # An unconfigured C team is a configuration error, never permission
        # to substitute a single vote. Executed legacy decisions stay intact.
        case = self.sudo()
        return bool(case.quality_mrb_required or case._quality_mrb_configured()
                    or (case.production_case_mo_id and not case._quality_mrb_executed()))

    def _quality_mrb_executed(self):
        self.ensure_one()
        case = self.sudo()
        return bool(case.board_executed_at or case.production_residual_operation_ids or case.production_d_requested_at)

    def action_open_quality_mrb(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        request = self.quality_mrb_request_id
        request.check_access_rights('read')
        request.check_access_rule('read')
        if not request:
            raise UserError(_('Колективний MRB ще не надіслано.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'approval.request',
                'view_mode': 'form', 'res_id': request.id}

    def action_rework_quality_mrb(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.env.user.has_group('quality.group_quality_manager'):
            raise AccessError(_('На доопрацювання повертає Quality Manager.'))
        return self.quality_mrb_request_id._quality_mrb_reason_action('revise')


class ApprovalRequestMRB(models.Model):
    _inherit = 'approval.request'

    def _quality_managed_requests(self):
        return self.sudo().filtered(lambda row: row.quality_mrb_alert_id or row.quality_incoming_disposition_id)

    quality_mrb_alert_id = fields.Many2one('quality.alert', string='Сповіщення MRB', readonly=True,
                                          copy=False, ondelete='restrict', index=True)
    quality_mrb_revision = fields.Integer(string='Версія рішення MRB', readonly=True, copy=False)
    quality_mrb_snapshot = fields.Json(readonly=True, copy=False)
    quality_mrb_invalidated_at = fields.Datetime(string='Повернено на доопрацювання', readonly=True, copy=False)
    quality_mrb_invalidation_reason = fields.Text(string='Причина повернення', readonly=True, copy=False)

    _sql_constraints = [('quality_mrb_revision_unique', 'unique(quality_mrb_alert_id, quality_mrb_revision)',
                         'Версія MRB для цього сповіщення вже існує.')]

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == 'form' and arch.xpath(".//field[@name='quality_mrb_alert_id']"):
            # ERP-UA adds contract fields even to ordinary categories. Keep the
            # native form; hide only those irrelevant fields for linked MRB.
            unrelated = {'contract_type', 'incoterm_id', 'payment_term_id', 'currency_id', 'date_start', 'date_end'}
            frozen = {'name', 'request_owner_id', 'category_id', 'reason', 'approver_ids'}
            for node in arch.iter('field'):
                name = node.get('name')
                if name in unrelated:
                    node.set('invisible', 'quality_mrb_alert_id or (%s)' % (node.get('invisible') or 'False'))
                if name in frozen:
                    node.set('readonly', 'quality_mrb_alert_id or (%s)' % (node.get('readonly') or 'False'))
            for node in arch.iter('button'):
                if node.get('name') in ('action_confirm', 'action_cancel', 'action_draft', 'action_withdraw'):
                    node.set('invisible', 'quality_mrb_alert_id or (%s)' % (node.get('invisible') or 'False'))
                elif node.get('name') in ('action_approve', 'action_refuse'):
                    node.set('invisible', 'quality_mrb_invalidated_at or (%s)' % (node.get('invisible') or 'False'))
        return arch, view

    @api.model_create_multi
    def create(self, vals_list):
        if not mrb_internal(self.env):
            if any(any(vals.get(key) for key in REQUEST_META) for vals in vals_list):
                raise AccessError(_('Заявку MRB створює лише підтверджена передача зі сповіщення.'))
            vals_list = [dict(vals, **dict.fromkeys(REQUEST_META, False)) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if not mrb_internal(self.env):
            if REQUEST_META & vals.keys():
                raise AccessError(_('Джерело, версія та аудит MRB незмінні.'))
            if self._quality_managed_requests() and set(vals) - {
                    'write_date', 'message_follower_ids', 'message_partner_ids', 'activity_ids',
                    'message_main_attachment_id'}:
                raise UserError(_('Версія MRB незмінна. Використовуйте погодження або повернення на доопрацювання.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _quality_mrb_keep_history(self):
        if self._quality_managed_requests():
            raise UserError(_('Історія версій і голосів MRB не видаляється.'))

    def _quality_mrb_lock_metadata(self):
        """Private configuration callback; native caller already checked its ACL."""
        managed = self.sudo().filtered('quality_mrb_alert_id').sorted('id')
        alerts = managed.quality_mrb_alert_id.sorted('id')
        for alert in alerts:
            alert._lock_board_records()
            alert._quality_mrb_write_metadata({'write_date': fields.Datetime.now()})
        for request in managed:
            request.with_context(mrb_context(self.env)).write({'write_date': fields.Datetime.now()})
        managed.invalidate_recordset()

    def _quality_mrb_lock(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self._quality_mrb_lock_metadata()
        self.invalidate_recordset()
        alert = self.quality_mrb_alert_id
        alert.check_access_rights('read')
        alert.check_access_rule('read')
        return alert

    def _quality_mrb_validate(self):
        self.ensure_one()
        request = self.sudo()
        alert = request.quality_mrb_alert_id
        if (not alert or not alert.quality_mrb_required or alert.quality_mrb_request_id != request
                or request.quality_mrb_invalidated_at or alert._quality_mrb_executed()
                or alert.company_id not in self.env.companies or request.company_id != alert.company_id
                or request.approval_type
                or request.quality_mrb_snapshot != alert._quality_mrb_snapshot()):
            raise UserError(_('Ця версія MRB не відповідає чинному рішенню, складу або фактичному залишку.'))
        if alert._quality_mrb_requires_root_cause():
            alert._require_production_decision_basis()
            if not alert.reason_id and 'action_corrective' not in request.quality_mrb_snapshot:
                raise UserError(_('Для невстановленої першопричини надішліть нову версію MRB з результатами аналізу.'))
        expected = request.quality_mrb_snapshot['policy']['users']
        rows = request.approver_ids
        if (len(rows) != len(expected) or sorted(rows.user_id.ids) != expected
                or any(not row.required for row in rows)):
            raise UserError(_('Склад native погоджувачів не відповідає зафіксованому MRB.'))
        return alert

    def _quality_mrb_actor(self):
        self.ensure_one()
        if not self.env.user.has_group(APPROVAL_GROUP) or not self.env.user.active or self.env.user.share:
            raise AccessError(_('Голосує лише чинний обов’язковий учасник техради.'))
        self.check_access_rights('read')
        self.check_access_rule('read')
        row = self.approver_ids.filtered(lambda item: item.user_id == self.env.user)
        if len(row) != 1:
            raise AccessError(_('Голосувати за іншого погоджувача не можна.'))
        row.check_access_rights('write')
        row.check_access_rule('write')
        return row

    def action_confirm(self):
        if self.sudo().filtered('quality_mrb_alert_id') and not mrb_internal(self.env):
            raise UserError(_('Версію MRB надсилає лише дія сповіщення.'))
        return super().action_confirm()

    def action_approve(self, *args, **kwargs):
        if not self.sudo().filtered('quality_mrb_alert_id'):
            return super().action_approve(*args, **kwargs)
        self.ensure_one()
        if args or kwargs:
            raise AccessError(_('MRB приймає лише власний голос поточного користувача.'))
        self._quality_mrb_actor()
        self._quality_mrb_lock()
        alert = self._quality_mrb_validate()
        row = self._quality_mrb_actor()
        if row.status == 'approved':
            return True
        if row.status != 'pending' or self.request_status != 'pending':
            raise UserError(_('Ця версія MRB не очікує вашого голосу.'))
        with self.env.cr.savepoint():
            super(ApprovalRequestMRB, self.with_context(mrb_context(self.env))).action_approve()
            if self.approver_ids.filtered(lambda item: item.user_id == self.env.user).status != 'approved':
                raise UserError(_('Штатне погодження не зафіксувало власний голос.'))
            if all(item.status == 'approved' for item in self.approver_ids):
                self._quality_mrb_require_consensus()
                # The appointed executor has actually voted in this revision.
                # This is audit metadata, never with_user(executor) or Stock sudo.
                values = dict(self.quality_mrb_snapshot['stock'], is_approved=True,
                              approved_by_id=alert.approval_user_id.id, approved_at=fields.Datetime.now(),
                              stage_id=self.env.ref(BOARD_STAGE_XMLIDS[2]).id)
                alert._quality_mrb_write_metadata(values)
                alert._quality_mrb_record_consensus()
                alert.message_post(body=_('Усі обов’язкові учасники погодили версію MRB %s. Складське виконання дозволено призначеному виконавцю.',
                                          self.quality_mrb_revision))
            return True

    def _quality_mrb_require_consensus(self):
        self.ensure_one()
        self._quality_mrb_validate()
        if self.request_status != 'approved' or any(row.status != 'approved' for row in self.approver_ids):
            raise UserError(_('Потрібні всі обов’язкові погодження тієї самої версії MRB.'))
        return True

    def _quality_mrb_reason_action(self, mode):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        return {'type': 'ir.actions.act_window', 'name': _('Причина повернення рішення'), 'res_model': 'quality.mrb.return', 'view_mode': 'form',
                'target': 'new', 'context': {'default_request_id': self.id, 'default_mode': mode}}

    def action_refuse(self, *args, **kwargs):
        if not self.sudo().filtered('quality_mrb_alert_id'):
            return super().action_refuse(*args, **kwargs)
        self.ensure_one()
        if args or kwargs:
            raise AccessError(_('Відмова MRB стосується лише власного голосу.'))
        self._quality_mrb_actor()
        if mrb_internal(self.env):
            return super().action_refuse()
        return self._quality_mrb_reason_action('refuse')

    def _quality_mrb_invalidate(self, reason):
        if not (reason or '').strip():
            raise UserError(_('Вкажіть причину повернення MRB.'))
        for request in self.sudo().filtered('quality_mrb_alert_id'):
            alert = request.quality_mrb_alert_id
            if request.quality_mrb_invalidated_at or alert._quality_mrb_executed():
                continue
            request.with_context(mrb_context(self.env)).write({
                'quality_mrb_invalidated_at': fields.Datetime.now(), 'quality_mrb_invalidation_reason': reason})
            request.message_post(body=_('Версію MRB відкликано: %s', reason), author_id=self.env.user.partner_id.id)
            if alert.quality_mrb_request_id != request:
                continue
            if alert.production_current_decision_id:
                alert._authority_event('revoked', reason, scope=alert.production_current_decision_id.scope,
                                       supersedes=alert.production_current_decision_id.id)
            values = dict(is_approved=False, approved_by_id=False, approved_at=False,
                          stage_id=self.env.ref(BOARD_STAGE_XMLIDS[0]).id, board_receipt_id=False,
                          board_lot_id=False, board_quantity=0)
            if alert.production_case_mo_id:
                values.update(production_current_decision_id=False, production_residual_approval=False)
            alert._quality_mrb_write_metadata(values)
            alert.message_post(body=_('MRB повернено на доопрацювання: %s', reason), author_id=self.env.user.partner_id.id)

    def _quality_mrb_no_history_reset(self):
        if self._quality_managed_requests():
            raise UserError(_('Голоси попередньої версії MRB зберігаються. Поверніть рішення на доопрацювання зі сповіщення.'))

    def action_cancel(self, *args, **kwargs):
        self._quality_mrb_no_history_reset()
        return super().action_cancel(*args, **kwargs)

    def action_draft(self, *args, **kwargs):
        self._quality_mrb_no_history_reset()
        return super().action_draft(*args, **kwargs)

    def action_withdraw(self, *args, **kwargs):
        self._quality_mrb_no_history_reset()
        return super().action_withdraw(*args, **kwargs)


class ApprovalApproverMRB(models.Model):
    _inherit = 'approval.approver'

    def _quality_mrb_guard(self, requests):
        if requests._quality_managed_requests() and not mrb_internal(self.env):
            raise AccessError(_('Склад та голоси MRB змінюють лише перевірені штатні дії поточного погоджувача.'))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['request_id']).get('request_id')
        requests = self.env['approval.request'].browse(sorted({
            vals.get('request_id', default) for vals in vals_list if vals.get('request_id', default)}))
        self._quality_mrb_guard(requests)
        return super().create(vals_list)

    def write(self, vals):
        requests = self.request_id | self.env['approval.request'].browse(vals.get('request_id'))
        self._quality_mrb_guard(requests)
        return super().write(vals)

    def unlink(self):
        self._quality_mrb_guard(self.request_id)
        return super().unlink()


class QualityMRBReturn(models.TransientModel):
    _name = 'quality.mrb.return'
    _description = 'Причина повернення колективного MRB'

    request_id = fields.Many2one('approval.request', string='Погодження', required=True, readonly=True)
    mode = fields.Selection([('refuse', 'Відмова погоджувача'), ('revise', 'Доопрацювання рішення')],
                            required=True, readonly=True)
    reason = fields.Text(string='Причина', required=True)

    def action_confirm(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not (self.reason or '').strip():
            raise UserError(_('Причина відмови або доопрацювання обов’язкова.'))
        request = self.request_id
        if self.mode == 'refuse':
            request._quality_mrb_actor()
        elif not self.env.user.has_group('quality.group_quality_manager'):
            raise AccessError(_('На доопрацювання повертає Quality Manager.'))
        alert = request._quality_mrb_lock()
        if (not alert or alert._quality_mrb_executed() or request.quality_mrb_invalidated_at
                or alert.quality_mrb_request_id != request):
            raise UserError(_('Цю версію MRB вже виконано або повернено.'))
        if self.mode == 'refuse':
            request._quality_mrb_validate()
            row = request._quality_mrb_actor()
            if row.status not in ('pending', 'approved'):
                raise UserError(_('Ця версія не очікує вашого рішення.'))
            request.with_context(mrb_context(self.env)).action_refuse()
        request._quality_mrb_invalidate(self.reason.strip())
        return {'type': 'ir.actions.act_window_close'}


class FullControlMRB(models.Model):
    _inherit = 'quality.alert.full.control.line'

    def _quality_mrb_guard_parent(self, alerts):
        alerts = alerts.filtered('quality_mrb_request_id')
        if not alerts:
            return
        alerts.check_access_rights('write')
        alerts.check_access_rule('write')
        alerts._lock_board_records()
        if any(alert.quality_mrb_request_id and not alert.quality_mrb_request_id.quality_mrb_invalidated_at
               for alert in alerts):
            raise UserError(_('Результати версії MRB зафіксовано. Спершу поверніть рішення на доопрацювання.'))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['alert_id']).get('alert_id')
        alerts = self.env['quality.alert'].browse(sorted({
            vals.get('alert_id', default) for vals in vals_list if vals.get('alert_id', default)}))
        self._quality_mrb_guard_parent(alerts)
        return super().create(vals_list)

    def write(self, vals):
        self._quality_mrb_guard_parent(self.alert_id | self.env['quality.alert'].browse(vals.get('alert_id')))
        return super().write(vals)

    def unlink(self):
        self._quality_mrb_guard_parent(self.alert_id)
        return super().unlink()
