"""Actual consumption allocation for D; the existing C decision approves it.

The JSON is evidence, not stock. Quantities remain on native move lines. The
transient table exists only to resolve an otherwise ambiguous physical makeup.
"""
from copy import deepcopy
from math import isclose, isfinite
from markupsafe import Markup

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_disassembly_plan import plan_component_recovery
from .production_disassembly_stock import disassembly_context, disassembly_internal
from .production_residual_stock import case_context


def requires_finished_ids(production):
    """Never downgrade an identity-enabled MO because its IDs are missing."""
    production = production.sudo()
    return bool(production.quality_unit_identity_enabled or production._quality_scope_units())


def composition_sources(production):
    """Follow posted SAME-unit continuation, never names, ordinals or a BoM."""
    stages, pending = production, production
    while pending:
        previous = production.browse()
        for stage in pending:
            if stage.state != 'done' or stage.company_id != production.company_id:
                raise UserError(_('Склад D потребує завершених MO цієї компанії.'))
            if stage.move_finished_ids.filtered(lambda move: move.state == 'done'
                    and move.quantity > 0 and move.product_id != stage.product_id):
                raise UserError(_('Розподіл фактичного складу побічних продуктів не підтверджено.'))
            if not stage.quality_unit_continuation:
                continue
            children = stage._quality_scope_units()
            inputs = stage.move_raw_ids.move_line_ids.filtered(lambda line: line.state == 'done'
                and line.quantity > 0 and line.product_id == stage.product_id)
            if not children or set(inputs.quality_unit_ids.ids) != set(children.ids):
                raise UserError(_('Немає фактичної передачі тих самих ID між операціями.'))
            for child in children:
                receipts = (child.movement_line_ids | child.source_line_id).filtered(lambda line:
                    line.state == 'done' and line.move_id.production_id
                    and line.move_id.production_id != stage and line.product_id == child.product_id
                    and line.lot_id == child.lot_id and child in line.quality_unit_ids
                    and line.id < child._receipt_line_for(stage).id)
                if not receipts:
                    raise UserError(_('Немає попереднього фактичного випуску ID continuation.'))
                prior = receipts.sorted('id')[-1].move_id.production_id
                if prior in stages:
                    continue
                previous |= prior
        pending = previous - stages
        stages |= pending
    lines = stages.move_raw_ids.move_line_ids.filtered(lambda line: line.state == 'done'
        and line.quantity > 0 and not (line.move_id.raw_material_production_id.quality_unit_continuation
        and line.product_id == line.move_id.raw_material_production_id.product_id))
    if not lines or any(line.owner_id or line.package_id or line.result_package_id
            or line.company_id != production.company_id
            or line.location_dest_id != line.move_id.raw_material_production_id.production_location_id
            or line.move_id.raw_material_production_id.picking_type_id.warehouse_id != production.picking_type_id.warehouse_id
            for line in lines):
        raise UserError(_('Не доведено фактичне споживання компонентів у межах складу CAB.'))
    children = production.env['quality.production.unit']
    for stage in stages:
        children |= stage._quality_scope_units()
    repairs = production.env['repair.order'].sudo().search([
        ('quality_c_unit_id', 'in', children.ids), ('state', '=', 'done')])
    lines |= repairs.move_ids.filtered(lambda move: move.repair_line_type == 'add' and move.state == 'done').move_line_ids
    return stages, lines.sorted('id'), children.sorted('id')


def recovery_evidence(production, manual=()):
    stages, lines, children = composition_sources(production)
    from .production_component_replacement import removed_sources, current_component_ids, line_children
    removed, removed_ids = removed_sources(lines)
    piece = production.env.ref('uom.product_uom_unit')
    raw = [dict(id=line.id, production_id=production.id, company_id=line.company_id.id,
        product_id=line.product_id.id, uom_id=line.product_id.uom_id.id,
        quantity=line.quantity_product_uom - removed[line.id], state=line.state, tracking=line.product_id.tracking,
        lot_id=line.lot_id.id, unit_ids=(line.quality_unit_ids - removed_ids).ids,
        unit_quantity=(piece._compute_quantity(1, line.product_id.uom_id, round=False)
            if line.quality_unit_ids or line.product_id.tracking == 'serial' else 1)) for line in lines
        if line.quantity_product_uom - removed[line.id] > 1e-9]
    explicit = {}
    for row in manual:
        key = (row['unit_id'], row['raw_line_id'])
        if key in explicit or row['unit_id'] not in children.ids or row['raw_line_id'] not in lines.ids:
            raise UserError(_('Повторний або сторонній рядок фактичного складу.'))
        explicit[key] = row['quantity']
    compositions = []
    for child in children:
        components = []
        for line in lines:
            parents = current_component_ids(child) & line.quality_unit_ids
            if line.quality_unit_ids:
                quantity = piece._compute_quantity(len(parents), line.product_id.uom_id, round=False)
                if (child.id, line.id) in explicit:
                    raise UserError(_('Підтверджені фізичні компоненти не можна замінити ручною кількістю.'))
            else:
                quantity = explicit.pop((child.id, line.id), 0)
                # A single actual output, without byproducts, has no allocation ambiguity.
                stage_children = line_children(line)
                if not quantity and stage_children == child:
                    quantity = line.quantity_product_uom - removed[line.id]
                if quantity and child not in stage_children:
                    raise UserError(_('Матеріал не споживався операцією цього фізичного виробу.'))
            if quantity and line.quantity_product_uom - removed[line.id] > 1e-9:
                if (not isinstance(quantity, (int, float)) or isinstance(quantity, bool) or not isfinite(quantity) or quantity <= 0
                        or not isclose(quantity / line.product_id.uom_id.rounding,
                            round(quantity / line.product_id.uom_id.rounding), abs_tol=1e-9)):
                    raise UserError(_('Кількість складу має бути додатною та відповідати одиниці матеріалу.'))
                components.append(dict(raw_line_id=line.id, quantity=quantity, unit_ids=parents.ids))
        compositions.append(dict(id=child.id, production_id=production.id,
            company_id=child.company_id.id, components=components))
    if explicit:
        raise UserError(_('Непідтверджені рядки фактичного складу.'))
    return raw, compositions


class DisassemblyComposition(models.Model):
    _inherit = 'quality.alert'

    quality_disassembly_plan = fields.Json(readonly=True, copy=False)
    quality_disassembly_plan_text = fields.Text(string='План списання та розбирання',
        compute='_compute_disassembly_plan_text')

    @api.depends('quality_disassembly_plan')
    def _compute_disassembly_plan_text(self):
        for case in self:
            plan = case.quality_disassembly_plan or {}
            ids = plan.get('scrap_unit_ids', [])
            units = self.env['quality.production.unit'].sudo().browse(ids)
            case.quality_disassembly_plan_text = (_('Списати готовими: %s. Решту підтверджених ID — розібрати. Підтверджений фактичний склад: %s рядків.',
                ', '.join(units.mapped('name')) or '0', len(plan.get('composition', []))) if plan else False)
            if plan:
                details = [plan.get('reason', '')]
                for row in plan.get('composition', []):
                    child = self.env['quality.production.unit'].sudo().browse(row['unit_id'])
                    line = self.env['stock.move.line'].sudo().browse(row['raw_line_id'])
                    details.append('%s ← %s / %s: %s %s' % (child.name, line.product_id.display_name,
                        line.lot_id.name or '—', row['quantity'], line.product_id.uom_id.display_name))
                case.quality_disassembly_plan_text += '\n' + '\n'.join(details)

    def _quality_mrb_request_reason(self, snapshot):
        result = super()._quality_mrb_request_reason(snapshot)
        rows = snapshot.get('stock', {}).get('production_residual_approval', [])
        plan = next((row['d_plan'] for row in rows if row.get('d_plan')), False)
        if plan:
            scrap = set(plan['scrap_unit_ids'])
            held = {key for row in rows for key in row.get('held_unit_ids', [])}
            units = self.env['quality.production.unit'].sudo()
            result += Markup('<p><strong>%s:</strong> %s<br/><strong>%s:</strong> %s</p><p>%s</p>') % (
                _('Списати готовими'), ', '.join(units.browse(sorted(scrap)).mapped('name')) or '0',
                _('Розібрати'), ', '.join(units.browse(sorted(held - scrap)).mapped('name')),
                self.sudo().quality_disassembly_plan_text)
        return result

    def _quality_disassembly_plan_editor(self):
        self.ensure_one()
        kind = 'master' if self.sudo().production_master_id == self.env.user else 'coordinator'
        self._authority_lock(kind)
        case = self.sudo()
        if (case.production_current_decision_id or case.is_approved or case.board_executed_at or case.production_d_requested_at
                or case.production_residual_operation_ids or case.quality_unbuild_ids.filtered(lambda order: order.state != 'cancelled')
                or case.quality_mrb_request_id and not case.quality_mrb_request_id.quality_mrb_invalidated_at):
            raise UserError(_('План змінюється лише до погодження; спершу поверніть невиконане рішення на доопрацювання.'))
        if case.decision_type != 'unbuild':
            raise UserError(_('Оберіть рішення «Розбирання» для підготовки плану.'))
        return case

    def action_prepare_disassembly_plan(self):
        case = self._quality_disassembly_plan_editor()
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.disassembly.plan',
            'name': _('План списання та фактичний склад'), 'view_mode': 'form', 'target': 'new',
            'context': {'default_alert_id': case.id}}

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env) and (any(vals.get('quality_disassembly_plan') for vals in vals_list)
                or self.default_get(['quality_disassembly_plan']).get('quality_disassembly_plan')):
            raise AccessError(_('План D підтверджується через перевірену таблицю фактичного складу.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_disassembly_plan' in vals and not disassembly_internal(self.env):
            raise AccessError(_('План D не приймає довільний JSON або вкладені складські команди.'))
        reset = self.browse()
        if not disassembly_internal(self.env) and {'decision_type', 'production_case_proposal'} & vals.keys():
            value = vals.get('decision_type', vals.get('production_case_proposal'))
            if value != 'unbuild':
                reset = self.filtered('quality_disassembly_plan')
        # Normal C/MRB edit guards run BEFORE clearing an unused draft plan.
        result = super().write(vals)
        if reset:
            reset.with_context(disassembly_context(self.env)).write({'quality_disassembly_plan': False})
        return result

    def _production_residual_scope(self, *, lock=False):
        scopes = super()._production_residual_scope(lock=lock)
        if self.decision_type == 'unbuild' and self.quality_disassembly_plan:
            plan = self.quality_disassembly_plan
            pool = {key for scope in scopes for key in scope.get('held_unit_ids', [])}
            selected = set(plan.get('scrap_unit_ids', []))
            if selected - pool or selected == pool:
                raise UserError(_('План має залишати підтверджені вироби для розбирання та не містити сторонніх ID.'))
            raw, compositions = recovery_evidence(self.sudo().production_case_mo_id, plan['composition'])
            try:
                plan_component_recovery(raw, compositions, sorted(pool - selected))
            except (ValueError, TypeError, KeyError) as error:
                raise UserError(_('Фактичний склад не покриває реальне споживання. Перевірте кількість, партії та відповідність компонентів кожному фізичному виробу у плані.')) from error
            for scope in scopes:
                scope['d_plan'] = deepcopy(plan)
                scope['d_scrap_unit_ids'] = sorted(selected & set(scope.get('held_unit_ids', [])))
        return scopes

    def _execute_production_residual(self):
        with self.env.cr.savepoint():
            return self._execute_disassembly_partition()

    def _execute_disassembly_partition(self):
        result = super()._execute_production_residual()
        case = self.sudo()
        if case.decision_type != 'unbuild' or not case.quality_disassembly_plan:
            return result
        if case.production_residual_operation_ids:
            return result
        # The parent checked the entire approved live residual under the C lock.
        # Split only its exact preapproved IDs, never a caller-supplied amount.
        for scope in case.production_residual_approval:
            ids = scope.get('d_scrap_unit_ids', [])
            if not ids:
                continue
            source = self.env['stock.move.line'].browse(scope['id'])
            quantity = self.env.ref('uom.product_uom_unit')._compute_quantity(
                len(ids), source.product_id.uom_id, round=False)
            context = case_context(self.env)
            scrap = self.env['stock.scrap'].with_context(context).create({
                'quality_production_case_id': case.id, 'company_id': case.company_id.id,
                'product_id': source.product_id.id, 'product_uom_id': source.product_id.uom_id.id,
                'scrap_qty': quantity, 'lot_id': source.lot_id.id,
                'location_id': source.location_dest_id.id, 'origin': case.display_name,
                'should_replenish': False})
            if (not scrap.scrap_location_id.active or not scrap.scrap_location_id.scrap_location
                    or scrap.scrap_location_id.usage != 'inventory'
                    or scrap.scrap_location_id.company_id not in (self.env['res.company'], case.company_id)):
                raise UserError(_('Не налаштована стандартна локація остаточного списання.'))
            scrap.action_validate()
            snapshot = deepcopy(scope)
            snapshot.update(quantity=len(ids), held_unit_ids=ids)
            self.env['quality.production.residual.operation'].sudo().with_context(context).create({
                'alert_id': case.id, 'disposition_id': case.production_disposition_id.id,
                'source_line_id': source.id, 'quantity': len(ids), 'scrap_id': scrap.id,
                'snapshot': snapshot, 'executed_by_id': self.env.uid, 'executed_at': fields.Datetime.now()})
            posted = scrap.move_ids.move_line_ids.filtered(lambda line: line.quantity > 0)
            if (scrap.state != 'done' or len(posted) != 1 or posted.state != 'done'
                    or set(posted.quality_unit_ids.ids) != set(ids)
                    or posted.product_id != source.product_id or posted.lot_id != source.lot_id
                    or posted.location_id != source.location_dest_id
                    or posted.location_dest_id != scrap.scrap_location_id
                    or not isclose(posted.quantity_product_uom, quantity, abs_tol=1e-9)):
                raise UserError(_('Післяконтроль не підтвердив точне списання частини плану D.'))
        case.message_post(author_id=self.env.user.partner_id.id,
            body=_('Виконано частину списання погодженого плану D; інші фізичні ID залишаються для розбирання.'))
        return result


class DisassemblyPlan(models.TransientModel):
    _name = 'quality.disassembly.plan'
    _description = 'Підтвердження фактичного складу та розподілу браку'

    alert_id = fields.Many2one('quality.alert', required=True, readonly=True)
    scrap_unit_ids = fields.Many2many('quality.production.unit', string='Списати готовими')
    available_unit_ids = fields.Many2many('quality.production.unit', compute='_compute_available_units')
    line_ids = fields.One2many('quality.disassembly.plan.line', 'wizard_id', string='Фактично використані матеріали без ID')
    reason = fields.Text(string='Підстава підтвердження фактичного складу', required=True)

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['alert_id']).get('alert_id')
        for vals in vals_list:
            self.env['quality.alert'].browse(vals.get('alert_id', default))._quality_disassembly_plan_editor()
        return super().create(vals_list)

    def write(self, vals):
        for wizard in self:
            wizard.alert_id._quality_disassembly_plan_editor()
            if 'alert_id' in vals and vals['alert_id'] != wizard.alert_id.id:
                raise AccessError(_('Не можна підмінити випадок у плані D.'))
        return super().write(vals)

    @api.depends('alert_id')
    def _compute_available_units(self):
        for wizard in self:
            scopes = wizard.alert_id.sudo()._production_residual_scope()
            wizard.available_unit_ids = self.env['quality.production.unit'].browse([
                key for scope in scopes for key in scope.get('held_unit_ids', [])])

    @api.model
    def default_get(self, names):
        values = super().default_get(names)
        case = self.env['quality.alert'].browse(values.get('alert_id')).exists()
        if not case:
            return values
        case = case._quality_disassembly_plan_editor()
        plan = case.quality_disassembly_plan or {}
        values.update(scrap_unit_ids=[Command.set(plan.get('scrap_unit_ids', []))], reason=plan.get('reason', ''))
        if 'line_ids' in names:
            _stages, lines, _children = composition_sources(case.production_case_mo_id)
            old = {(row['unit_id'], row['raw_line_id']): row['quantity'] for row in plan.get('composition', [])}
            from .production_component_replacement import line_children
            values['line_ids'] = [Command.create({'unit_id': child.id, 'raw_line_id': line.id,
                'quantity': old.get((child.id, line.id), 0)}) for line in lines if not line.quality_unit_ids
                for child in line_children(line)]
        return values

    def action_confirm(self):
        self.ensure_one()
        case = self.alert_id._quality_disassembly_plan_editor()
        if not (self.reason or '').strip():
            raise UserError(_('Вкажіть фактичну підставу підтвердження складу.'))
        composition = [{'unit_id': row.unit_id.id, 'raw_line_id': row.raw_line_id.id,
            'quantity': row.quantity} for row in self.line_ids if row.quantity]
        plan = {'scrap_unit_ids': sorted(self.scrap_unit_ids.ids), 'composition': composition,
            'reason': self.reason.strip(), 'prepared_by_id': self.env.uid,
            'prepared_at': str(fields.Datetime.now())}
        with self.env.cr.savepoint():
            case.with_context(disassembly_context(self.env)).write({'quality_disassembly_plan': plan})
            case._production_residual_scope()
            case.message_post(author_id=self.env.user.partner_id.id,
                body=_('Підготовлено план D перед погодженням C: %s', self.reason.strip()))
        return {'type': 'ir.actions.act_window_close'}


class DisassemblyPlanLine(models.TransientModel):
    _name = 'quality.disassembly.plan.line'
    _description = 'Фактичне споживання матеріалу фізичним виробом'

    wizard_id = fields.Many2one('quality.disassembly.plan', required=True, ondelete='cascade')
    unit_id = fields.Many2one('quality.production.unit', string='Фізичний виріб', required=True, readonly=True)
    raw_line_id = fields.Many2one('stock.move.line', string='Фактичне споживання', required=True, readonly=True)
    product_id = fields.Many2one(related='raw_line_id.product_id', string='Матеріал')
    lot_id = fields.Many2one(related='raw_line_id.lot_id', string='Партія / SN')
    uom_id = fields.Many2one(related='raw_line_id.product_id.uom_id', string='Одиниця')
    quantity = fields.Float(string='Фактично використано', digits='Product Unit of Measure')

    @api.model
    def _check_plan_source(self, values, current=False):
        wizard = self.env['quality.disassembly.plan'].browse(values.get('wizard_id') or (current and current.wizard_id.id))
        wizard.check_access_rights('read')
        wizard.check_access_rule('read')
        case = wizard.alert_id._quality_disassembly_plan_editor()
        _stages, lines, _children = composition_sources(case.production_case_mo_id)
        raw = self.env['stock.move.line'].sudo().browse(values.get('raw_line_id') or (current and current.raw_line_id.id))
        unit = self.env['quality.production.unit'].sudo().browse(values.get('unit_id') or (current and current.unit_id.id))
        from .production_component_replacement import line_children
        if (len(raw) != 1 or raw not in lines or raw.quality_unit_ids or unit not in line_children(raw)):
            raise AccessError(_('Рядок плану має належати фактичному споживанню цього випадку та його фізичному виробу.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_plan_source(vals)
        return super().create(vals_list)

    def write(self, vals):
        for row in self:
            self._check_plan_source(vals, row)
        return super().write(vals)
