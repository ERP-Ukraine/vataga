"""Managed partial D orders on standard mrp.unbuild and existing C authority."""
from copy import deepcopy

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_disassembly_plan import explicit_unit_ids, plan_component_recovery, plan_defect_claim
from .production_disassembly_stock import (
    complete_exact_unbuild, disassembly_context, disassembly_internal)
from .production_unit_stock import prove_unit_quarantine


DERIVED = {'quality_disposition_id', 'quality_source_line_ids', 'quality_disassembly_snapshot',
           'quality_recovery_plan'}
SELECTION = {'quality_unit_ids', 'product_qty', 'lot_id'}
BINDING = {'quality_alert_id', 'mo_id', 'bom_id', 'product_id', 'product_uom_id', 'location_id',
           'location_dest_id', 'company_id'}


class DisassemblyWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    quality_disassembly_inspection_location_id = fields.Many2one('stock.location',
        string='Перевірка компонентів після розбирання', readonly=True, copy=False,
        check_company=True, ondelete='restrict')
    quality_disassembly_defect_location_id = fields.Many2one('stock.location',
        string='Ізолятор компонентів після розбирання', readonly=True, copy=False,
        check_company=True, ondelete='restrict')

    def action_configure_quality_disassembly(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if (not self.env.user.has_group('quality.group_quality_manager')
                or not self.env.user.has_group('stock.group_stock_manager')
                or self.code != 'CAB' or self.company_id not in self.env.companies):
            raise AccessError(_('Зони D налаштовує Quality Manager з правами керівника складу CAB.'))
        self.write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        context = disassembly_context(self.env)
        for name, label in [('quality_disassembly_inspection_location_id', 'Перевірка компонентів після розбирання'),
                            ('quality_disassembly_defect_location_id', 'Ізолятор компонентів після розбирання')]:
            if not self[name]:
                location = self.env['stock.location'].with_context(context).create({
                    'name': label, 'usage': 'internal', 'company_id': self.company_id.id,
                    'location_id': self.view_location_id.id, 'quality_quarantine': True})
                self.with_context(context).write({name: location.id})
        self._quality_check_disassembly_locations()
        return True

    def _quality_check_disassembly_locations(self):
        for warehouse in self:
            locations = (warehouse.quality_disassembly_inspection_location_id
                         | warehouse.quality_disassembly_defect_location_id)
            if locations and (len(locations) != 2 or any(
                    not location.active or location.usage != 'internal' or not location.quality_quarantine
                    or location.company_id != warehouse.company_id
                    or location.location_id != warehouse.view_location_id
                    or location == warehouse.quality_incoming_location_id
                    or location in warehouse.manu_type_id.quality_quarantine_location_id for location in locations)):
                raise UserError(_('Зони компонентів D мають бути окремими захищеними локаціями цього CAB.'))

    @api.model_create_multi
    def create(self, vals_list):
        protected = {'quality_disassembly_inspection_location_id', 'quality_disassembly_defect_location_id'}
        if any(protected & vals.keys() for vals in vals_list) and not disassembly_internal(self.env):
            raise AccessError(_('Зони D створюються лише перевіреною дією налаштування.'))
        return super().create(vals_list)

    def write(self, vals):
        protected = {'quality_disassembly_inspection_location_id', 'quality_disassembly_defect_location_id'}
        if protected & vals.keys() and not disassembly_internal(self.env):
            raise AccessError(_('Не можна підмінити захищені зони D.'))
        return super().write(vals)


class DisassemblyAlert(models.Model):
    _inherit = 'quality.alert'

    quality_unbuild_ids = fields.One2many('mrp.unbuild', 'quality_alert_id',
        string='Керовані розбирання', readonly=True, groups='mrp.group_mrp_user')
    production_case_disassembled_qty = fields.Float(string='Розібрано, шт.',
        compute='_compute_case_status', compute_sudo=True)
    quality_disassembly_can_prepare = fields.Boolean(compute='_compute_quality_disassembly_can_prepare')

    @api.depends_context('uid')
    @api.depends('production_d_requested_at', 'production_route', 'production_executor_id',
                 'production_master_id', 'approval_user_id', 'production_case_held_qty',
                 'quality_unbuild_ids.state', 'quality_unbuild_ids.quality_unit_ids')
    def _compute_quality_disassembly_can_prepare(self):
        for alert in self:
            alert.quality_disassembly_can_prepare = bool(alert.sudo().production_case_held_qty > 0
                and alert._quality_disassembly_actor_available() and alert._quality_disassembly_available_units())

    def _quality_disassembly_available_units(self, excluding=False):
        self.ensure_one()
        case = self.sudo()
        occupied = case.quality_unbuild_ids.filtered(
            lambda order: order.state != 'cancelled' and order.id != excluding).quality_unit_ids
        return self.env['quality.production.unit'].sudo().browse([
            key for scope in case.production_residual_approval or []
            for key in scope.get('held_unit_ids', [])]).filtered(lambda unit: unit.state == 'active') - occupied

    def _quality_disassembly_actor_available(self):
        self.ensure_one()
        case = self.sudo()
        user = self.env.user
        actor = ((case.production_route == 'ordinary' and case.production_executor_id == user
                      and case.production_master_id != user
                      and user.has_group('quality_vataga.group_quality_production_executor'))
                     or (case.production_route == 'board' and case.approval_user_id == user
                         and user.has_group('quality_vataga.group_quality_board_approval')))
        return bool(case.production_d_requested_at and actor and user.active and not user.share
                    and case.company_id in self.env.companies and user.has_group('stock.group_stock_user')
                    and user.has_group('mrp.group_mrp_user'))

    @api.depends('quality_unbuild_ids.state', 'quality_unbuild_ids.product_qty',
                 'production_case_mo_id.quality_disposition_ids.remaining_qty')
    def _compute_case_status(self):
        super()._compute_case_status()
        for case in self:
            completed = case.sudo().quality_unbuild_ids.filtered(lambda order: order.state == 'done')
            case.production_case_disassembled_qty = sum(completed.mapped('product_qty'))
            if completed:
                case.production_case_status = 'waiting_d'
                case.production_case_ready = False
                case.production_case_reason = _('Розібрані вироби погашено. Відновлені компоненти утримуються до завершення перевірки та сортування.')

    def _quality_disassembly_authority(self):
        self.ensure_one()
        case = self.sudo()
        kind = 'executor' if case.production_route == 'ordinary' else 'board'
        self._authority_lock(kind)
        case = self.sudo()
        decision = case.production_current_decision_id
        if (not case.production_d_requested_at or not decision or decision.event != 'confirmed'
                or decision.decision_type != 'unbuild' or case.decision_type != 'unbuild'
                or decision.scope != case.production_residual_approval
                or decision.executor_id != self.env.user
                or case.production_d_requested_by_id != self.env.user
                or case.production_residual_operation_ids):
            raise UserError(_('Для D потрібна виконана заявка на розбирання точного рішення цього випадку.'))
        if case.production_route == 'ordinary':
            self._authority_assignments(require_executor=True)
            if (decision.route != 'ordinary' or decision.master_id != case.production_master_id
                    or decision.executor_id != case.production_executor_id
                    or decision.master_id == self.env.user):
                raise AccessError(_('Зберігається окреме підтвердження майстра та виконання призначеним складом.'))
        else:
            if (case.production_route != 'board' or decision.route != 'board' or not case.is_approved
                    or case.approval_user_id != self.env.user or case.approved_by_id != self.env.user
                    or not self.env.user.has_group('stock.group_stock_user')):
                raise AccessError(_('Критичне розбирання виконує призначений затверджувач техради з правами складу.'))
            if case.quality_mrb_required:
                request = case.quality_mrb_request_id
                snapshot = request.quality_mrb_snapshot or {}
                policy = self._quality_mrb_policy()
                if (not request or request.quality_mrb_alert_id != case or request.company_id != case.company_id
                        or request.quality_mrb_invalidated_at or request.request_status != 'approved'
                        or snapshot.get('policy') != policy or snapshot.get('decision_type') != 'unbuild'
                        or snapshot.get('executor_id') != self.env.uid
                        or snapshot.get('reason_id') != case.reason_id.id
                        or snapshot.get('decision_reason') != (case.decision_reason or '')
                        or snapshot.get('stock', {}).get('production_residual_approval') != decision.scope
                        or sorted(request.approver_ids.user_id.ids) != policy['users']
                        or any(row.status != 'approved' or not row.required for row in request.approver_ids)):
                    raise UserError(_('Заявка D не має незмінного колективного погодження техради.'))
        return case

    def action_prepare_quality_disassembly(self):
        case = self._quality_disassembly_authority()
        warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
        warehouse._quality_check_disassembly_locations()
        if not warehouse.quality_disassembly_inspection_location_id:
            raise UserError(_('Спочатку налаштуйте захищені зони розбирання CAB.'))
        available = case._quality_disassembly_available_units()
        if not available:
            raise UserError(_('Не залишилося вільних підтверджених фізичних виробів для розбирання.'))
        lot = available.sorted('id')[:1].lot_id
        source_scope = next(scope for scope in case.production_residual_approval if scope['lot_id'] == lot.id)
        source = self.env['stock.move.line'].browse(source_scope['id'])
        return {'type': 'ir.actions.act_window', 'name': _('Розбирання утриманих виробів'),
                'res_model': 'mrp.unbuild', 'view_mode': 'form', 'target': 'current',
                'context': {'default_quality_alert_id': self.id, 'default_mo_id': case.production_case_mo_id.id,
                    'default_product_id': case.product_id.id, 'default_product_qty': 1,
                    'default_product_uom_id': self.env.ref('uom.product_uom_unit').id,
                    'default_bom_id': case.production_case_mo_id.bom_id.id, 'default_lot_id': lot.id,
                    'default_location_id': source.location_dest_id.id,
                    'default_location_dest_id': warehouse.quality_disassembly_inspection_location_id.id,
                    'default_company_id': case.company_id.id}}


class ManagedDisassembly(models.Model):
    _inherit = 'mrp.unbuild'

    state = fields.Selection(selection_add=[('cancelled', 'Скасовано')], ondelete={'cancelled': 'set default'})
    quality_alert_id = fields.Many2one('quality.alert', string='Сповіщення про якість',
        readonly=True, copy=False, check_company=True, ondelete='restrict', index=True)
    quality_disposition_id = fields.Many2one('quality.production.disposition',
        string='Розподіл ВТК', readonly=True, copy=False, check_company=True, ondelete='restrict')
    quality_source_line_ids = fields.Many2many('stock.move.line', 'quality_disassembly_source_rel',
        'unbuild_id', 'source_id', readonly=True, copy=False, check_company=True)
    quality_unit_ids = fields.Many2many('quality.production.unit', 'quality_disassembly_unit_rel',
        'unbuild_id', 'unit_id', string='Вироби для розбирання', copy=False)
    quality_allowed_unit_ids = fields.Many2many('quality.production.unit', compute='_compute_quality_allowed_units')
    quality_disassembly_snapshot = fields.Json(readonly=True, copy=False)
    quality_recovery_plan = fields.Json(readonly=True, copy=False)
    quality_cancel_reason = fields.Text(string='Причина скасування', copy=False)

    @api.depends('quality_alert_id', 'lot_id', 'quality_alert_id.quality_unbuild_ids.state',
                 'quality_alert_id.quality_unbuild_ids.quality_unit_ids')
    def _compute_quality_allowed_units(self):
        for order in self:
            if order.quality_alert_id:
                order.quality_alert_id.check_access_rights('read')
                order.quality_alert_id.check_access_rule('read')
            available = (order.quality_alert_id._quality_disassembly_available_units(excluding=order._origin.id)
                         if order.quality_alert_id else self.env['quality.production.unit'])
            order.quality_allowed_unit_ids = available.filtered(lambda unit: unit.lot_id == order.lot_id)

    def _quality_disassembly_selection(self, *, unit_ids=None, quantity=None, lot_id=None):
        self.ensure_one()
        case = self.quality_alert_id._quality_disassembly_authority()
        scopes = deepcopy(case.production_residual_approval)
        lot_id = self.lot_id.id if lot_id is None else lot_id
        matches = [scope for scope in scopes if scope['lot_id'] == lot_id]
        if not matches or any(not scope.get('unit_stock_proven') for scope in matches):
            raise UserError(_('Ця партія не має однозначного фізичного залишку підтвердженої заявки D.'))
        ids = self.quality_unit_ids.ids if unit_ids is None else unit_ids
        quantity = self.product_qty if quantity is None else quantity
        def selection_for(selected):
            return [dict(source_line_id=scope['id'], quantity=len(set(selected) & set(scope.get('held_unit_ids', []))),
                         unit_ids=sorted(set(selected) & set(scope.get('held_unit_ids', []))))
                    for scope in scopes if set(selected) & set(scope.get('held_unit_ids', []))]
        pool = {key for scope in matches for key in scope.get('held_unit_ids', [])}
        if not ids or set(ids) - pool or len(ids) != quantity or isinstance(quantity, bool):
            raise UserError(_('Кількість має відповідати вибраним поганим фізичним виробам цієї партії.'))
        selection = selection_for(ids)
        source = self.env['stock.move.line'].browse([row['source_line_id'] for row in selection])
        if len(source.location_dest_id) != 1:
            raise UserError(_('Одне розбирання має фізично брати вироби з одного карантину.'))
        others = self.env['mrp.unbuild'].sudo().search([
            ('quality_alert_id', '=', case.id), ('id', '!=', self._origin.id or False)])
        previous = [dict(id=order.id, state=order.state, stock_document_id=order.id if order.state == 'done' else False,
            selections=selection_for(order.quality_unit_ids.ids)) for order in others]
        try:
            plan_defect_claim(scopes, selection, previous)
        except (ValueError, KeyError, TypeError) as error:
            raise UserError(_('Кількість або фізичний ID уже зайнято іншою обробкою: %s', str(error))) from error
        return case, source, ids

    @api.onchange('mo_id')
    def _onchange_mo_id(self):
        result = super()._onchange_mo_id()
        if self.quality_alert_id:
            self.product_qty = 1
            self.product_uom_id = self.env.ref('uom.product_uom_unit')
        return result

    @api.onchange('quality_alert_id', 'lot_id')
    def _onchange_quality_disassembly_source(self):
        if self.quality_alert_id:
            self.quality_alert_id.check_access_rights('read')
            self.quality_alert_id.check_access_rule('read')
            scopes = self.quality_alert_id.sudo().production_residual_approval or []
            matched = [scope for scope in scopes if scope['lot_id'] == self.lot_id.id]
            if matched:
                source = self.env['stock.move.line'].browse([row['id'] for row in matched])
                if len(source.location_dest_id) == 1:
                    self.location_id = source.location_dest_id
                self.location_dest_id = self.quality_alert_id.production_case_mo_id.picking_type_id.warehouse_id.quality_disassembly_inspection_location_id

    def _quality_disassembly_current_snapshot(self, case):
        return {'decision_id': case.production_current_decision_id.id,
                'disposition_id': case.production_disposition_id.id,
                'mrb_request_id': case.quality_mrb_request_id.id,
                'scope': deepcopy(case.production_residual_approval)}

    def _quality_disassembly_prove_live(self, case, source):
        completed = self.env['mrp.unbuild'].sudo().search([
            ('quality_alert_id', '=', case.id), ('state', '=', 'done')])
        scopes = [scope for scope in case.production_residual_approval if scope['lot_id'] == source.lot_id.id]
        original = {key for scope in scopes for key in scope.get('held_unit_ids', [])}
        remaining = original - set(completed.quality_unit_ids.ids)
        all_sources = self.env['stock.move.line'].browse([scope['id'] for scope in scopes])
        proofs = [prove_unit_quarantine(self.env, line) for line in all_sources]
        proven = {key for proof in proofs for key in proof.get('held_unit_ids', [])}
        if not remaining or not all(proof['unit_stock_proven'] for proof in proofs) or proven != remaining:
            raise UserError(_('Фактичний карантин більше не відповідає необробленим фізичним виробам заявки D.'))

    def _quality_disassembly_components(self, case, selected):
        production = case.production_case_mo_id
        if production.move_finished_ids.filtered(lambda move: move.state == 'done'
                and move.quantity > 0 and move.product_id != production.product_id):
            raise UserError(_('Для MO з побічними продуктами потрібен окремий доказ фізичного складу та розподілу; пропорційне розбирання заборонено.'))
        lines = production.move_raw_ids.move_line_ids.filtered(lambda line: line.state == 'done' and line.quantity > 0)
        unit = self.env.ref('uom.product_uom_unit')
        raw = [dict(id=line.id, production_id=production.id, company_id=line.company_id.id,
                    product_id=line.product_id.id, uom_id=line.product_id.uom_id.id,
                    quantity=line.quantity_product_uom, state=line.state, tracking=line.product_id.tracking,
                    lot_id=line.lot_id.id, unit_ids=line.quality_unit_ids.ids,
                    unit_quantity=unit._compute_quantity(1, line.product_id.uom_id, round=False)) for line in lines]
        children = production._quality_scope_units()
        compositions = [dict(id=child.id, production_id=production.id, company_id=child.company_id.id,
            components=[dict(raw_line_id=line.id,
                quantity=unit._compute_quantity(len(child.parent_ids & line.quality_unit_ids),
                                               line.product_id.uom_id, round=False),
                unit_ids=(child.parent_ids & line.quality_unit_ids).ids)
                for line in lines if child.parent_ids & line.quality_unit_ids]) for child in children]
        completed = self.env['mrp.unbuild'].sudo().search([
            ('quality_alert_id', '=', case.id), ('state', '=', 'done')], order='id')
        try:
            return plan_component_recovery(raw, compositions, selected, completed.mapped('quality_recovery_plan'))
        except (ValueError, KeyError, TypeError) as error:
            raise UserError(_('Немає точного фізичного складу для безпечної часткової розбірки: %s', str(error))) from error

    @api.model_create_multi
    def create(self, vals_list):
        if disassembly_internal(self.env):
            return super().create(vals_list)
        defaults = self.default_get(list(DERIVED | BINDING | SELECTION))
        stock_defaults = self.default_get(['produce_line_ids', 'consume_line_ids', 'state'])
        orders = self.browse()
        for vals in vals_list:
            values = dict(defaults, **vals)
            alert = self.env['quality.alert'].browse(values.get('quality_alert_id')).exists()
            if not alert:
                if any(values.get(key) for key in DERIVED | {'quality_unit_ids'}):
                    raise AccessError(_('Метадані D не можна створити у звичайному документі розбирання.'))
                orders |= super().create([vals])
                continue
            if (any(values.get(key) for key in DERIVED)
                    or {'produce_line_ids', 'consume_line_ids'} & vals.keys()
                    or stock_defaults.get('produce_line_ids') or stock_defaults.get('consume_line_ids')
                    or vals.get('state', stock_defaults.get('state', 'draft')) != 'draft'):
                raise AccessError(_('Чернетка D не приймає складських команд, станів проведення або готових доказів клієнта.'))
            case = alert._quality_disassembly_authority()
            warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
            warehouse._quality_check_disassembly_locations()
            if not warehouse.quality_disassembly_inspection_location_id:
                raise UserError(_('Налаштуйте захищену зону перевірки компонентів CAB.'))
            try:
                ids = explicit_unit_ids(values.get('quality_unit_ids', []))
            except ValueError as error:
                raise UserError(_('Оберіть існуючі фізичні вироби без створення або зміни ідентифікаторів.')) from error
            clean = self.with_context(disassembly_context(self.env))
            candidate = clean.new({'quality_alert_id': case.id, 'lot_id': values.get('lot_id'),
                                  'product_qty': values.get('product_qty', 1)})
            case, source, ids = candidate._quality_disassembly_selection(unit_ids=ids)
            candidate._quality_disassembly_prove_live(case, source)
            plan = candidate._quality_disassembly_components(case, ids)
            canonical = dict(quality_alert_id=case.id, quality_source_line_ids=[Command.set(source.ids)],
                quality_disposition_id=case.production_disposition_id.id,
                quality_disassembly_snapshot=candidate._quality_disassembly_current_snapshot(case),
                quality_recovery_plan=plan, quality_unit_ids=[Command.set(ids)],
                company_id=case.company_id.id, product_id=case.product_id.id,
                product_qty=values.get('product_qty', 1), product_uom_id=self.env.ref('uom.product_uom_unit').id,
                mo_id=case.production_case_mo_id.id, bom_id=case.production_case_mo_id.bom_id.id,
                lot_id=source.lot_id.id, location_id=source.location_dest_id.id,
                location_dest_id=warehouse.quality_disassembly_inspection_location_id.id, state='draft')
            target = self.with_company(case.company_id)
            orders |= super(ManagedDisassembly, target.with_context(disassembly_context(target.env))).create([canonical])
        return orders

    def write(self, vals):
        if disassembly_internal(self.env):
            return super().write(vals)
        managed = self.filtered('quality_alert_id')
        ordinary = self - managed
        if ordinary and any(vals.get(key) for key in DERIVED | {'quality_alert_id', 'quality_unit_ids'}):
            raise AccessError(_('Звичайний документ не можна перетворити на обробку випадку D.'))
        if managed and (DERIVED & vals.keys() or {'state', 'produce_line_ids', 'consume_line_ids'} & vals.keys()):
            raise AccessError(_('Стан, джерело та докази D змінюються лише перевіреним виконанням.'))
        if managed and vals.keys() - (SELECTION | BINDING | {'quality_cancel_reason', 'message_main_attachment_id'}):
            raise AccessError(_('Документ D приймає лише явний вибір виробів та дозволені поля стандартної форми.'))
        for order in managed:
            order.quality_alert_id._quality_disassembly_authority()
            if BINDING & vals.keys() and any(order[key].id != (vals[key] or False) for key in BINDING & vals.keys()):
                raise UserError(_('Не можна підмінити випадок, MO або розташування розбирання D.'))
            if SELECTION & vals.keys():
                if order.state != 'draft':
                    raise UserError(_('Вибір проведеної або скасованої розбірки зберігається в історії.'))
                try:
                    ids = explicit_unit_ids(vals['quality_unit_ids'], order.quality_unit_ids.ids)
                except KeyError:
                    ids = order.quality_unit_ids.ids
                except ValueError as error:
                    raise UserError(_('Вибирайте наявні фізичні ID, не змінюючи самі ідентифікатори.')) from error
                case, source, ids = order._quality_disassembly_selection(unit_ids=ids,
                    quantity=vals.get('product_qty', order.product_qty), lot_id=vals.get('lot_id', order.lot_id.id))
                if order.quality_disassembly_snapshot != order._quality_disassembly_current_snapshot(case):
                    raise UserError(_('Підтверджена версія заявки D змінилася.'))
                order._quality_disassembly_prove_live(case, source)
                plan = order._quality_disassembly_components(case, ids)
                derived = dict(vals, quality_unit_ids=[Command.set(ids)], quality_source_line_ids=[Command.set(source.ids)],
                               location_id=source.location_dest_id.id, quality_recovery_plan=plan)
                super(ManagedDisassembly, order.with_context(disassembly_context(order.env))).write(derived)
            else:
                if order.state != 'draft' and {'quality_cancel_reason', 'name'} & vals.keys():
                    raise UserError(_('Аудит проведеної або скасованої розбірки незмінний.'))
                super(ManagedDisassembly, order.with_context(disassembly_context(order.env))).write(vals)
        return super(ManagedDisassembly, ordinary).write(vals) if ordinary else True

    def _quality_execute_disassembly(self):
        with self.env.cr.savepoint():
            return self._quality_execute_disassembly_locked()

    def _quality_execute_disassembly_locked(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        case = self.quality_alert_id._quality_disassembly_authority()
        if self.quality_disassembly_snapshot != self._quality_disassembly_current_snapshot(case):
            raise UserError(_('Виконання не відповідає підтвердженій версії рішення D.'))
        if self.state == 'done':
            return True
        if self.state != 'draft':
            raise UserError(_('Скасовану розбірку не можна виконати.'))
        case, source, ids = self._quality_disassembly_selection()
        self._quality_disassembly_prove_live(case, source)
        plan = self._quality_disassembly_components(case, ids)
        if set(source.ids) != set(self.quality_source_line_ids.ids) or plan != self.quality_recovery_plan:
            raise UserError(_('Фізичний склад виробів змінився після підготовки документа D.'))
        target = self.with_company(case.company_id)
        complete_exact_unbuild(target.with_context(disassembly_context(target.env)), source, plan)
        self.with_context(disassembly_context(self.env)).message_post(author_id=self.env.user.partner_id.id,
                                body=_('Розібрано %(quantity)s шт. з карантину. Відновлені компоненти утримуються до перевірки. Рішення %(decision)s; початкова QC збережена.',
                                quantity=self.product_qty, decision=case.production_current_decision_id.id))
        return True

    def action_validate(self):
        if self.quality_alert_id:
            return self._quality_execute_disassembly()
        return super().action_validate()

    def action_unbuild(self):
        if self.quality_alert_id:
            return self._quality_execute_disassembly()
        return super().action_unbuild()

    def action_cancel_quality_disassembly(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.quality_alert_id._quality_disassembly_authority()
        if self.state != 'draft' or self.produce_line_ids or self.consume_line_ids:
            raise UserError(_('Скасувати можна лише непроведену розбірку без складських рухів.'))
        if not (self.quality_cancel_reason or '').strip():
            raise UserError(_('Вкажіть причину скасування документа D.'))
        self.with_context(disassembly_context(self.env)).write({'state': 'cancelled'})
        self.with_context(disassembly_context(self.env)).message_post(author_id=self.env.user.partner_id.id,
            body=_('Розбірку скасовано без складських рухів: %s', self.quality_cancel_reason))
        return True

    @api.ondelete(at_uninstall=False)
    def _quality_keep_disassembly_audit(self):
        if self.filtered('quality_alert_id'):
            raise UserError(_('Історія заявки D зберігається. Скасуйте непроведений документ із причиною.'))


class DisassemblyDisposition(models.Model):
    _inherit = 'quality.production.disposition'

    quality_unbuild_ids = fields.One2many('mrp.unbuild', 'quality_disposition_id', readonly=True,
                                         groups='mrp.group_mrp_user')
    disassembled_qty = fields.Float(string='Розібрано, шт.', compute='_compute_processing')

    @api.depends('quality_unbuild_ids.state', 'quality_unbuild_ids.product_qty')
    def _compute_processing(self):
        super()._compute_processing()
        for disposition in self:
            completed = disposition.sudo().quality_unbuild_ids.filtered(lambda order: order.state == 'done')
            disposition.disassembled_qty = sum(completed.mapped('product_qty'))
            disposition.remaining_qty -= disposition.disassembled_qty
