"""Native case presentation and coordinator-configured responsibility profiles.

Profiles are authorized by a coordinator. All assignments retain the existing
company, role and immutable decision checks; this module posts no stock.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .production_case_authority import MASTER, EXECUTOR, COORDINATOR
from .production_residual_stock import case_context, case_internal


def unique_production_center(operations):
    """Never choose a shared inspection center or the first of several areas."""
    centers = {center for center, inspection, cancelled in operations if center and not inspection and not cancelled}
    return next(iter(centers)) if len(centers) == 1 else False


class WorkcenterResponsibilityProfile(models.Model):
    _inherit = 'mrp.workcenter'

    quality_profile_master_id = fields.Many2one('res.users', string='Майстер виробничої ділянки', copy=False,
        help='Повний однозначний профіль автоматично застосовується до нового виробничого випадку. Зміна чинного призначення потребує координатора та причини.')
    quality_profile_executor_id = fields.Many2one('res.users', string='Виконавець виробничої ділянки', copy=False)
    quality_inspection_center = fields.Boolean(string='Центр лише для контролю якості',
        help='Виключає цей центр із визначення виробничої ділянки. Установлюйте лише для окремого центру контролю, який не виконує виробництво.')

    def _check_quality_profile_values(self):
        for center in self:
            if center.quality_inspection_center and (center.quality_profile_master_id or center.quality_profile_executor_id):
                raise ValidationError(_('Окремий центр контролю не може підміняти профіль відповідальних виробничої ділянки.'))
            for user, role in ((center.quality_profile_master_id, MASTER), (center.quality_profile_executor_id, EXECUTOR)):
                if user and (not user.active or user.share or not user.has_group(role)
                        or not center.company_id or center.company_id not in user.company_ids):
                    raise ValidationError(_('У профілі потрібен активний внутрішній учасник з відповідною роллю та компанією ділянки.'))
            executor = center.quality_profile_executor_id
            if executor and (executor == center.quality_profile_master_id or not executor.has_group('stock.group_stock_user')):
                raise ValidationError(_('Майстер і виконавець мають бути різними. Виконавцю потрібні чинні права користувача складу.'))

    @api.constrains('quality_profile_master_id', 'quality_profile_executor_id', 'company_id', 'quality_inspection_center')
    def _validate_quality_profile(self):
        self._check_quality_profile_values()

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('quality_profile_master_id') or vals.get('quality_profile_executor_id') or vals.get('quality_inspection_center') for vals in vals_list):
            if not self.env.user.has_group(COORDINATOR):
                raise AccessError(_('Профіль відповідальних налаштовує координатор якості з правами зміни робочого центру.'))
        return super().create(vals_list)

    def write(self, vals):
        if {'quality_profile_master_id', 'quality_profile_executor_id', 'quality_inspection_center'} & vals.keys() and not self.env.user.has_group(COORDINATOR):
            raise AccessError(_('Профіль відповідальних налаштовує координатор якості з правами зміни робочого центру.'))
        return super().write(vals)


class ProductionCasePresentation(models.Model):
    _inherit = 'quality.alert'

    production_nonconformity = fields.Html(string='Виявлена невідповідність',
        compute='_compute_nonconformity', compute_sudo=True)

    @api.depends('production_case_evidence')
    def _compute_nonconformity(self):
        # Display the preserved evidence, not the historical quarantine instruction.
        for case in self:
            case.production_nonconformity = Markup('').join(
                Markup(row.get('description') or '') for row in (case.production_case_evidence or {}).values())

    production_assignments_missing = fields.Boolean(compute='_compute_case_presentation')
    production_profile_available = fields.Boolean(compute='_compute_case_presentation')
    production_assignment_help = fields.Text(compute='_compute_case_presentation')
    production_next_action = fields.Text(string='Наступна дія', compute='_compute_case_presentation')
    production_confirm_ready = fields.Boolean(compute='_compute_case_presentation')
    production_analysis_reason = fields.Text(string='Причина передачі на аналіз техраді', copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        cases = super().create(vals_list)
        for case in cases.filtered(lambda row: row.production_case_mo_id and not row.production_native_operations and not row.production_master_id
                                    and not row.production_executor_id and row.production_route != 'board'):
            center, available = case._production_profile_proposal()
            if available and case.company_id in self.env.companies:
                # A coordinator already authorized this exact profile on the
                # workcenter. Automatic metadata assignment grants no user role.
                reason = _('Початкове призначення за профілем ділянки «%s».', center.display_name)
                case.sudo().with_context(case_context(self.env)).write({
                    'production_master_id': center.quality_profile_master_id.id,
                    'production_executor_id': center.quality_profile_executor_id.id,
                    'production_assignment_reason': reason})
                case._authority_assignments(require_executor=True)
                case._authority_event('assigned', reason)
        return cases

    def write(self, vals):
        if (not case_internal(self.env) and {'production_master_id', 'production_executor_id'} & vals.keys()
                and not (vals.get('production_assignment_reason') or '').strip()):
            initial = self.filtered(lambda case: case.production_case_mo_id
                and not case.production_current_decision_id
                and all(not case[key] or case[key].id == vals[key]
                        for key in {'production_master_id', 'production_executor_id'} & vals.keys()))
            remaining = self - initial
            if initial:
                result = super(ProductionCasePresentation, initial).write(dict(vals,
                    production_assignment_reason=_('Початкове призначення відповідальних координатором.')))
                return super(ProductionCasePresentation, remaining).write(vals) if remaining else result
        return super().write(vals)

    @api.onchange('production_case_proposal')
    def _onchange_production_case_proposal(self):
        # The existing inverse persists through guarded write(). Synchronize
        # its native backing field in the draft too, so modifiers/preflight
        # respond immediately instead of requiring an extra manual Save.
        if self.production_case_mo_id:
            self.decision_type = self.production_case_proposal or False

    def _production_responsibility_center(self):
        self.ensure_one()
        production = self.sudo().production_case_mo_id
        center_id = unique_production_center([
            # An operation with a QCP is not necessarily inspection-only.
            # Use explicit center configuration, never names or QC presence.
            (wo.workcenter_id.id, wo.workcenter_id.quality_inspection_center, wo.state == 'cancel')
            for wo in production.workorder_ids
        ])
        return self.env['mrp.workcenter'].browse(center_id or [])

    def _production_profile_proposal(self):
        center = self._production_responsibility_center().sudo()
        if not center or center.company_id != self.company_id:
            return center, False
        try:
            center._check_quality_profile_values()
        except ValidationError:
            return center, False
        return center, bool(center.quality_profile_master_id and center.quality_profile_executor_id)

    def action_apply_production_profile(self):
        self._authority_lock('coordinator')
        case = self.sudo()
        if case.production_master_id or case.production_executor_id:
            raise UserError(_('Профіль застосовується лише для початкового призначення. Для зміни вкажіть відповідальних і нову причину вручну.'))
        center, available = self._production_profile_proposal()
        if not available:
            raise UserError(_('Виробнича ділянка неоднозначна або її профіль неповний. Призначте відповідальних вручну.'))
        # Deliberately do not sudo the write: existing coordinator authority,
        # assignment freeze, separation and immutable history remain canonical.
        self.write({'production_master_id': center.quality_profile_master_id.id,
                    'production_executor_id': center.quality_profile_executor_id.id,
                    'production_assignment_reason': _('Початкове призначення координатором за профілем ділянки «%s».', center.display_name)})
        return True

    @api.onchange('production_master_id', 'production_executor_id')
    def _onchange_manual_production_assignments(self):
        if self._origin and (self.production_master_id != self._origin.production_master_id
                or self.production_executor_id != self._origin.production_executor_id):
            self.production_assignment_reason = False

    def _production_candidate_help(self):
        self.ensure_one()
        base = [('active', '=', True), ('share', '=', False), ('company_ids', 'in', self.company_id.ids)]
        try:
            masters = self.env['res.users'].search_count(base + [('groups_id', 'in', self.env.ref(MASTER).ids)])
            executors = self.env['res.users'].search_count(base + [
                ('groups_id', 'in', self.env.ref(EXECUTOR).ids), ('groups_id', 'in', self.env.ref('stock.group_stock_user').ids),
                ('id', 'not in', self.production_master_id.ids)])
        except AccessError:
            return _('Список кандидатів обмежений вашими правами. Координатор має перевірити активність, ролі та компанію користувачів.')
        messages = []
        if not masters:
            messages.append(_('Немає доступного майстра: потрібен активний внутрішній користувач з роллю майстра цієї компанії.'))
        if not executors:
            messages.append(_('Немає доступного виконавця: потрібні роль виконавця, права користувача складу та ця компанія; майстер не може бути виконавцем.'))
        return '\n'.join(messages)

    @api.depends_context('uid', 'allowed_company_ids')
    @api.depends('production_master_id', 'production_executor_id', 'production_route', 'production_current_decision_id',
                 'decision_type', 'decision_reason', 'reason_id', 'production_case_ready', 'production_case_reason',
                 'production_case_status', 'is_approved', 'approval_user_id', 'user_id', 'stage_id',
                 'production_residual_operation_ids', 'production_d_requested_at', 'production_case_held_qty',
                 'quality_native_can_scrap', 'quality_native_can_unbuild', 'quality_native_can_repair')
    def _compute_case_presentation(self):
        for case in self:
            case.production_assignments_missing = case.production_route != 'board' and not (case.production_master_id and case.production_executor_id)
            case.production_profile_available = False
            case.production_assignment_help = False
            case.production_next_action = False
            case.production_confirm_ready = False
            if not case.production_case_mo_id:
                continue
            if case._native_operations():
                case.production_assignments_missing = False
                if case.production_case_mo_id.state != 'done':
                    case.production_next_action = _('Завершіть обов’язковий контроль якості та закрийте виробництво. Брак залишиться у карантині.')
                    continue
                if not case._native_has_available_defect():
                    case.production_next_action = (_('Завершіть пов’язані документи та повторний контроль. Вільного браку для нових операцій немає.')
                        if case.production_case_held_qty > 0 else _('Обробку браку завершено. Пов’язані документи та початкові результати контролю збережено нижче.'))
                    continue
                case.production_next_action = _('Відкрийте «Брак», «Розбирання» або «Ремонт» без погодження. '
                    'Операцію виконує користувач зі стандартними правами Odoo. '
                    'Після ремонту потрібен новий контроль якості; документи та їхні стани наведено нижче.')
                continue
            _center, available = case._production_profile_proposal()
            case.production_profile_available = bool(available and not case.production_master_id and not case.production_executor_id
                and case.production_case_can_assign and case.production_route != 'board')
            case.production_assignment_help = case._production_candidate_help() if case.production_case_can_assign else False
            if case.production_case_can_assign and not available:
                case.production_assignment_help = '\n'.join(filter(None, [case.production_assignment_help,
                    _('Немає однозначного повного профілю виробничої ділянки. Координатор призначає відповідальних вручну. Центр контролю може обслуговувати різні ділянки.')]))
            if case.production_residual_operation_ids or case.production_d_requested_at or case.production_case_status in ('done', 'repair'):
                case.production_next_action = _('Рішення передано на виконання. Перевірте пов’язані складські документи, розбирання або ремонт і повторний контроль.')
                continue
            if case.production_route == 'board':
                case.production_next_action = (_('Техрада аналізує випадок. Відповідальні учасники готують рішення та проходять колективне погодження; виконання доступне лише після погодження.')
                    if not case.is_approved else _('Рішення техради погоджено. Наступний крок виконує призначений затверджувач: %s.', case.approval_user_id.display_name or _('не призначено')))
                continue
            if case.production_current_decision_id:
                case.production_next_action = _('Майстер підтвердив рішення. Виконати його має %(executor)s. Майстер %(master)s не може виконувати власне рішення.',
                    executor=case.production_executor_id.display_name, master=case.production_master_id.display_name)
                continue
            missing = []
            try:
                case._authority_assignments(require_executor=True)
            except UserError:
                missing.append(_('координатор має призначити різних активних майстра та виконавця з потрібними ролями'))
            if not case.production_case_ready:
                missing.append(case.production_case_reason or _('потрібен підтверджений залишок у карантині'))
            if case.decision_type not in ('scrap', 'unbuild', 'repair'):
                missing.append(_('майстер має обрати списання, розбирання або ремонт / доопрацювання'))
            if not (case.decision_reason or '').strip():
                missing.append(_('потрібне обґрунтування рішення'))
            if not case.reason_id or ('active' in case.reason_id._fields and not case.reason_id.active):
                missing.append(_('інспектор має визначити першопричину'))
            if case.decision_type == 'repair' and case.production_case_ready:
                # Reuse the actual repair preflight without Stock row locks.
                # Execution keeps lock=True and revalidates the same proof.
                try:
                    case._c_repair_plan(lock=False)
                except (UserError, AccessError) as error:
                    missing.append(str(error))
            case.production_confirm_ready = bool(not missing and case.production_case_can_confirm)
            if missing:
                case.production_next_action = _('Для підтвердження: %s.', '; '.join(missing))
            else:
                case.production_next_action = _('Рішення має підтвердити призначений майстер: %s. Підтвердження не проводить складських рухів.', case.production_master_id.display_name)
