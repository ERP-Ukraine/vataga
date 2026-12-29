"""A C-approved native Repair Add/Remove plan, not another stock ledger."""
from collections import defaultdict
from copy import deepcopy
from math import isclose, isfinite
from markupsafe import Markup

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_case_repair import repair_context, repair_internal
from .production_unit_stock import unit_allocation_context, unit_posting_context


def _positive(value, uom):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
        and isfinite(value) and value > 0 and isclose(value / uom.rounding,
            round(value / uom.rounding), abs_tol=1e-9))


def replacement_rows(repair):
    plan = next((scope.get('replacement_plan') for scope in repair.quality_c_decision_id.scope or []
                 if scope.get('replacement_plan')), {})
    return [(index, row) for index, row in enumerate(plan.get('rows', []))
            if row['unit_id'] == repair.quality_c_unit_id.id]


def removed_sources(lines):
    """Exact original SML attribution is frozen in C; native moves are the facts."""
    result = defaultdict(float)
    removed = lines.env['quality.production.unit']
    if not lines:
        return result, removed
    repairs = lines.env['repair.order'].sudo().search([
        ('quality_c_alert_id', '!=', False), ('state', '=', 'done'),
        ('move_ids.origin_returned_move_id', 'in', lines.move_id.ids)])
    for repair in repairs:
        if repair.quality_native_parts:
            for move in repair.move_ids.filtered(lambda part: part.repair_line_type in ('remove', 'recycle') and part.state == 'done'):
                for actual in move.move_line_ids.filtered('quantity'):
                    source = actual.quality_native_removed_source_id
                    if source not in lines or source.move_id != move.origin_returned_move_id:
                        raise UserError(_('Немає незмінного фактичного джерела знятої деталі ремонту.'))
                    result[source.id] += actual.quantity_product_uom
                    removed |= actual.quality_unit_ids
            continue
        for index, row in replacement_rows(repair):
            if row['old_line_id'] not in lines.ids:
                continue
            if source_signature(lines.browse(row['old_line_id'])) != row['old_signature']:
                raise UserError(_('Історичне джерело компонента змінилося після погодженої заміни.'))
            move = repair.move_ids.filtered(lambda part: part.sequence == 1000 + index * 2)
            if len(move) != 1 or move.state != 'done' or move.repair_line_type != 'remove':
                raise UserError(_('Немає незмінного фактичного Repair Remove.'))
            result[row['old_line_id']] += sum(move.move_line_ids.mapped('quantity_product_uom'))
            removed |= move.move_line_ids.quality_unit_ids
    return result, removed


def current_component_ids(children):
    """Preserve original parent_ids; replay only posted, approved Repair events."""
    result = children.env['quality.production.unit']
    for child in children:
        current = child.parent_ids
        repairs = children.env['repair.order'].sudo().search([
            ('quality_c_unit_id', '=', child.id), ('state', '=', 'done')], order='id')
        for repair in repairs:
            current -= repair.move_ids.filtered(lambda part: part.repair_line_type in ('remove', 'recycle')).move_line_ids.quality_unit_ids
            current |= repair.move_ids.filtered(lambda part: part.repair_line_type == 'add').move_line_ids.quality_unit_ids
        result |= current
    return result


def line_children(line):
    return (line.move_id.repair_id.quality_c_unit_id if line.move_id.repair_line_type == 'add'
            else line.move_id.raw_material_production_id._quality_scope_units())


def line_production(line):
    return line.move_id.raw_material_production_id or line.move_id.repair_id.quality_c_alert_id.production_case_mo_id


def source_signature(line):
    return [line.move_id.id, line.product_id.id, line.lot_id.id, line.quantity_product_uom,
            line.location_dest_id.id, line.company_id.id, sorted(line.quality_unit_ids.ids)]


def check_return_budget(old, amount):
    consumed = old.move_id.move_line_ids.filtered(lambda line: line.state == 'done'
        and line.product_id == old.product_id and line.lot_id == old.lot_id and line.quantity > 0)
    returned = old.env['stock.move.line'].sudo().search([
        ('state', '=', 'done'), ('quantity', '>', 0),
        ('move_id.origin_returned_move_id', '=', old.move_id.id),
        ('product_id', '=', old.product_id.id), ('lot_id', '=', old.lot_id.id)])
    if sum(returned.mapped('quantity_product_uom')) + amount > sum(consumed.mapped('quantity_product_uom')) + 1e-9:
        raise UserError(_('Компонент уже повернуто: зняття перевищує фактичне споживання.'))


class ReplacementCase(models.Model):
    _inherit = 'quality.alert'

    quality_replacement_plan = fields.Json(readonly=True, copy=False)
    quality_replacement_text = fields.Text(string='Погоджуваний план заміни компонентів',
        compute='_compute_replacement_text')

    @api.depends('quality_replacement_plan')
    def _compute_replacement_text(self):
        for case in self:
            plan = case.quality_replacement_plan or {}
            text = [plan.get('reason', '')]
            for row in plan.get('rows', []):
                unit = self.env['quality.production.unit'].sudo().browse(row['unit_id'])
                old = self.env['stock.move.line'].sudo().browse(row['old_line_id'])
                new = self.env['product.product'].sudo().browse(row['new_product_id'])
                lot = self.env['stock.lot'].sudo().browse(row['new_lot_id'])
                text.append('%s: %s / %s, %s %s → %s / %s, %s %s. %s' % (
                    unit.name, old.product_id.display_name, old.lot_id.name or '—', row['old_quantity'],
                    old.product_id.uom_id.display_name, new.display_name, lot.name or '—',
                    row['new_quantity'], new.uom_id.display_name, row.get('analog_reason') or ''))
            case.quality_replacement_text = '\n'.join(text) if plan else False

    def _replacement_editor(self):
        self.ensure_one()
        self._authority_lock('master' if self.production_master_id == self.env.user else 'coordinator')
        case = self.sudo()
        if (case.decision_type != 'repair' or case.production_current_decision_id or case.is_approved
                or case.board_executed_at or case.production_residual_operation_ids
                or case.production_c_repair_ids.filtered(lambda order: order.state != 'cancel')
                or case.quality_mrb_request_id and not case.quality_mrb_request_id.quality_mrb_invalidated_at):
            raise UserError(_('План заміни готується до погодження рішення «Ремонт». Спочатку поверніть невиконане рішення на доопрацювання.'))
        return case

    def action_prepare_component_replacement(self):
        case = self._replacement_editor()
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.component.replacement',
                'view_mode': 'form', 'target': 'new', 'name': _('Заміна конкретних компонентів'),
                'context': {'default_alert_id': case.id}}

    def _validate_replacement_plan(self, scopes):
        plan = self.quality_replacement_plan or {}
        pool = {key for scope in scopes for key in scope.get('held_unit_ids', [])}
        from .production_disassembly_composition import composition_sources
        _stages, sources, _children = composition_sources(self.production_case_mo_id)
        previously_removed, removed_ids = removed_sources(sources)
        amounts, old_units, new_units = defaultdict(float), set(), set()
        if not plan.get('reason') or not plan.get('rows'):
            raise UserError(_('Потрібні точний план і причина заміни.'))
        for row in plan['rows']:
            child = self.env['quality.production.unit'].sudo().browse(row['unit_id'])
            old = sources.filtered(lambda source: source.id == row['old_line_id'])
            quant = self.env['stock.quant'].sudo().browse(row['new_quant_id']).exists()
            parent = self.env['quality.production.unit'].sudo().browse(row['old_unit_id'])
            new_unit = self.env['quality.production.unit'].sudo().browse(row['new_unit_id'])
            if (child.id not in pool or len(old) != 1 or child not in line_children(old)
                    or source_signature(old) != row['old_signature']
                    or old.product_id == child.product_id or old.company_id != self.company_id
                    or not _positive(row['old_quantity'], old.product_id.uom_id)
                    or not quant or quant.company_id != self.company_id or quant.owner_id or quant.package_id
                    or quant.location_id.usage != 'internal' or quant.location_id.quality_quarantine
                    or quant.location_id.warehouse_id != self.production_case_mo_id.picking_type_id.warehouse_id
                    or quant.product_id.type != 'product' or quant.product_id == child.product_id
                    or [quant.product_id.id, quant.lot_id.id, quant.location_id.id] != [
                        row['new_product_id'], row['new_lot_id'], row['new_location_id']]
                    or not _positive(row['new_quantity'], quant.product_id.uom_id)
                    or quant.product_id.tracking != 'none' and not quant.lot_id
                    or quant.product_id != old.product_id and not (row.get('analog_reason') or '').strip()):
                raise UserError(_('Заміна має належати точному утриманому виробу, фактичному складу і придатній деталі зі складу CAB; аналог потребує явної підстави.'))
            if old.quality_unit_ids:
                if (len(parent) != 1 or parent not in old.quality_unit_ids or parent not in current_component_ids(child)
                        or parent.id in removed_ids.ids or parent.id in old_units
                        or parent.state != 'active' or parent._current_stock_line() != old
                        or not isclose(row['old_quantity'], self.env.ref('uom.product_uom_unit')._compute_quantity(
                            1, old.product_id.uom_id, round=False), abs_tol=1e-9)):
                    raise UserError(_('Зняти можна лише підтверджений поточний фізичний компонент цього виробу.'))
                old_units.add(parent.id)
            elif parent:
                raise UserError(_('Не створюйте фіктивний ID для звичайного матеріалу.'))
            if quant.product_id.quality_unit_identity_control:
                if (len(new_unit) != 1 or new_unit.id in new_units or new_unit.product_id != quant.product_id
                        or new_unit.lot_id != quant.lot_id or new_unit.company_id != self.company_id
                        or new_unit.state != 'active' or new_unit._current_stock_line().location_dest_id != quant.location_id
                        or not isclose(row['new_quantity'], self.env.ref('uom.product_uom_unit')._compute_quantity(
                            1, quant.product_id.uom_id, round=False), abs_tol=1e-9)):
                    raise UserError(_('Призначте точний придатний фізичний ID нової деталі.'))
                new_units.add(new_unit.id)
            elif new_unit:
                raise UserError(_('Фізичний ID не відповідає типу обліку нової деталі.'))
            if quant.product_id.tracking == 'serial' and row['new_quantity'] != 1:
                raise UserError(_('Одна серійна деталь потребує окремого рядка заміни.'))
            amounts[old.id] += row['old_quantity']
            if amounts[old.id] + previously_removed[old.id] > old.quantity_product_uom + 1e-9:
                raise UserError(_('Зняття перевищує фактичне невідновлене споживання компонента.'))
        return plan

    @api.model_create_multi
    def create(self, vals_list):
        if not repair_internal(self.env) and (any(vals.get('quality_replacement_plan') for vals in vals_list)
                or self.default_get(['quality_replacement_plan']).get('quality_replacement_plan')):
            raise AccessError(_('План заміни створюється лише перевіреною таблицею.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_replacement_plan' in vals and not repair_internal(self.env):
            raise AccessError(_('Не можна підмінити погоджуваний план заміни.'))
        reset = self.browse()
        if not repair_internal(self.env) and {'decision_type', 'production_case_proposal'} & vals.keys():
            if vals.get('decision_type', vals.get('production_case_proposal')) != 'repair':
                reset = self.filtered('quality_replacement_plan')
        result = super().write(vals)
        if reset:
            reset.with_context(repair_context(self.env)).write({'quality_replacement_plan': False})
        return result

    def _production_residual_scope(self, *, lock=False):
        scopes = super()._production_residual_scope(lock=lock)
        if self.decision_type == 'repair' and self.quality_replacement_plan:
            plan = self._validate_replacement_plan(scopes)
            for scope in scopes:
                scope['replacement_plan'] = deepcopy(plan)
        return scopes

    def _quality_mrb_request_reason(self, snapshot):
        result = super()._quality_mrb_request_reason(snapshot)
        if self.quality_replacement_plan:
            result += Markup('<p><strong>%s</strong></p><pre>%s</pre>') % (
                _('Точний план заміни компонентів'), self.quality_replacement_text)
        return result


class ReplacementWizard(models.TransientModel):
    _name = 'quality.component.replacement'
    _description = 'План заміни компонентів перед погодженням C'

    alert_id = fields.Many2one('quality.alert', required=True, readonly=True)
    reason = fields.Text(string='Причина та підтвердження фактичного складу', required=True)
    line_ids = fields.One2many('quality.component.replacement.line', 'wizard_id', string='Заміни')
    scope_unit_ids = fields.Many2many('quality.production.unit', compute='_compute_scope')
    scope_line_ids = fields.Many2many('stock.move.line', compute='_compute_scope')
    single_unit_id = fields.Many2one('quality.production.unit', compute='_compute_scope')
    finished_product_id = fields.Many2one(related='alert_id.product_id')

    @api.depends('alert_id')
    def _compute_scope(self):
        from .production_disassembly_composition import composition_sources
        for wizard in self:
            # A native one2many onchange can visit a not-yet-bound parent.
            # An empty draft has no stock scope; never resolve a case for it.
            if not wizard.alert_id:
                wizard.scope_unit_ids = False
                wizard.scope_line_ids = False
                wizard.single_unit_id = False
                continue
            # An editable draft must be repairable when its old proposal has
            # become stale. Keep all base C stock proof, omit only this draft
            # replacement plan's additional validation.
            scopes = super(ReplacementCase, wizard.alert_id.sudo())._production_residual_scope()
            wizard.scope_unit_ids = self.env['quality.production.unit'].browse([
                key for scope in scopes for key in scope.get('held_unit_ids', [])])
            wizard.scope_line_ids = composition_sources(wizard.alert_id.production_case_mo_id)[1]
            wizard.single_unit_id = wizard.scope_unit_ids if len(wizard.scope_unit_ids) == 1 else False

    @api.model
    def default_get(self, names):
        vals = super().default_get(names)
        case = self.env['quality.alert'].browse(vals.get('alert_id')).exists()
        if case:
            case = case._replacement_editor()
            plan = case.quality_replacement_plan or {}
            vals['reason'] = plan.get('reason', '')
            if 'line_ids' in names:
                keys = {'unit_id', 'old_line_id', 'old_unit_id', 'old_quantity',
                        'new_quant_id', 'new_unit_id', 'new_quantity', 'analog_reason'}
                vals['line_ids'] = [Command.create(dict({k: row[k] for k in keys},
                    replacement_product_id=self.env['stock.quant'].browse(row['new_quant_id']).product_id.id)) for row in plan.get('rows', [])]
                if not vals['line_ids']:
                    scopes = super(ReplacementCase, case)._production_residual_scope()
                    units = {key for scope in scopes for key in scope.get('held_unit_ids', [])}
                    if len(units) == 1:
                        vals['line_ids'] = [Command.create({'unit_id': next(iter(units))})]
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['alert_id']).get('alert_id')
        for vals in vals_list:
            self.env['quality.alert'].browse(vals.get('alert_id', default))._replacement_editor()
        return super().create(vals_list)

    def write(self, vals):
        for wizard in self:
            wizard.alert_id._replacement_editor()
            if 'alert_id' in vals and vals['alert_id'] != wizard.alert_id.id:
                raise AccessError(_('Не можна підмінити випадок C у плані.'))
        return super().write(vals)

    def action_confirm(self):
        self.ensure_one()
        case = self.alert_id._replacement_editor()
        rows = []
        for line in self.line_ids:
            if line.replacement_product_id and line.new_quant_id.product_id != line.replacement_product_id:
                raise UserError(_('Оберіть доступний залишок саме встановлюваного товару.'))
            row = {key: line[key].id for key in ('unit_id', 'old_line_id', 'old_unit_id', 'new_quant_id', 'new_unit_id')}
            row.update(old_quantity=line.old_quantity, new_quantity=line.new_quantity, analog_reason=line.analog_reason or '',
                new_product_id=line.new_quant_id.product_id.id, new_lot_id=line.new_quant_id.lot_id.id,
                new_location_id=line.new_quant_id.location_id.id, old_signature=source_signature(line.old_line_id))
            rows.append(row)
        with self.env.cr.savepoint():
            plan = {
                'reason': (self.reason or '').strip(), 'rows': rows,
                'prepared_by_id': self.env.uid, 'prepared_at': str(fields.Datetime.now())}
            if not plan['reason']:
                raise UserError(_('Укажіть причину підготовки або скасування плану.'))
            case.with_context(repair_context(self.env)).write({'quality_replacement_plan': plan if rows else False})
            case._production_residual_scope()
            case.message_post(author_id=self.env.user.partner_id.id,
                body=_('План Repair Add/Remove змінено перед погодженням C: %s', self.reason))
        return {'type': 'ir.actions.act_window_close'}


class ReplacementWizardLine(models.TransientModel):
    _name = 'quality.component.replacement.line'
    _description = 'Конкретна заміна компонента'

    wizard_id = fields.Many2one('quality.component.replacement', required=True, ondelete='cascade')
    unit_id = fields.Many2one('quality.production.unit', string='Виріб', required=True)
    old_line_id = fields.Many2one('stock.move.line', string='Фактичний спожитий компонент', required=True)
    old_product_id = fields.Many2one(related='old_line_id.product_id', string='Зняти: товар')
    old_lot_id = fields.Many2one(related='old_line_id.lot_id', string='Зняти: партія / SN')
    old_unit_id = fields.Many2one('quality.production.unit', string='ID знятої деталі')
    old_quantity = fields.Float(string='Зняти, в од. товару', required=True, default=1)
    new_quant_id = fields.Many2one('stock.quant', string='Придатна нова деталь: залишок', required=True)
    new_product_id = fields.Many2one(related='new_quant_id.product_id', string='Додати: товар')
    new_lot_id = fields.Many2one(related='new_quant_id.lot_id', string='Додати: партія / SN')
    new_unit_id = fields.Many2one('quality.production.unit', string='ID нової деталі')
    new_quantity = fields.Float(string='Додати, в од. товару', required=True, default=1)
    analog_reason = fields.Text(string='Підстава дозволу аналога')
    replacement_product_id = fields.Many2one('product.product', string='Встановити компонент')
    available_old_line_ids = fields.Many2many('stock.move.line', compute='_compute_replacement_choices')
    available_new_quant_ids = fields.Many2many('stock.quant', compute='_compute_replacement_choices')
    available_old_unit_ids = fields.Many2many('quality.production.unit', 'quality_replace_old_choices_rel', compute='_compute_replacement_choices')
    available_new_unit_ids = fields.Many2many('quality.production.unit', 'quality_replace_new_choices_rel', compute='_compute_replacement_choices')
    old_tracking = fields.Selection(related='old_product_id.tracking')
    new_tracking = fields.Selection(related='replacement_product_id.tracking')
    new_identity_required = fields.Boolean(related='replacement_product_id.quality_unit_identity_control')
    replacement_help = fields.Text(compute='_compute_replacement_choices')

    @api.depends('unit_id', 'wizard_id.scope_line_ids', 'old_line_id', 'replacement_product_id', 'new_quant_id')
    @api.depends_context('default_alert_id')
    def _compute_replacement_choices(self):
        for row in self:
            wizard = row.wizard_id
            if not wizard.alert_id and self.env.context.get('default_alert_id'):
                # The native add-row dialog does not send an unsaved parent.
                # Resolve preview choices through the same scoped editor, with
                # its normal authority checks. Persisted rows and confirmation
                # still require their actual wizard and authoritative validator.
                case = self.env['quality.alert'].browse(self.env.context['default_alert_id']).exists()
                if case:
                    case = case._replacement_editor()
                    wizard = self.env['quality.component.replacement'].new({'alert_id': case.id})
            sources = wizard.scope_line_ids.filtered(lambda source: row.unit_id in line_children(source)) if row.unit_id else self.env['stock.move.line']
            current = current_component_ids(row.unit_id)
            row.available_old_line_ids = sources.filtered(lambda source: not source.quality_unit_ids or bool(source.quality_unit_ids & current))
            row.available_old_unit_ids = row.old_line_id.quality_unit_ids & current
            row.available_new_quant_ids = self.env['stock.quant']
            row.available_new_unit_ids = self.env['quality.production.unit']
            row.replacement_help = _('Оберіть фактично спожитий компонент. Для звичайних матеріалів без індивідуальних ID належність конкретному виробу підтверджується причиною плану та наявними документами.')
            if not row.replacement_product_id or not wizard.alert_id:
                continue
            if row.replacement_product_id.type != 'product':
                row.replacement_help = _('Цей компонент є витратним матеріалом і не має складського залишку для підбору. Чинний маршрут заміни потребує складського товару; для іншого товару вкажіть обґрунтування аналога. Тип обліку початкового компонента не змінюється.')
                continue
            case = wizard.alert_id
            try:
                quants = self.env['stock.quant'].search([
                    ('company_id', '=', case.company_id.id), ('product_id', '=', row.replacement_product_id.id),
                    ('location_id.usage', '=', 'internal'), ('location_id.quality_quarantine', '=', False),
                    ('location_id.warehouse_id', '=', case.production_case_mo_id.picking_type_id.warehouse_id.id),
                    ('owner_id', '=', False), ('package_id', '=', False), ('quantity', '>', 0),
                ]).filtered(lambda quant: quant.quantity > quant.reserved_quantity)
                row.available_new_quant_ids = quants
                if row.new_quant_id and row.new_identity_required:
                    candidates = self.env['quality.production.unit'].search([
                        ('company_id', '=', case.company_id.id), ('product_id', '=', row.replacement_product_id.id),
                        ('lot_id', '=', row.new_quant_id.lot_id.id), ('state', '=', 'active')])
                    row.available_new_unit_ids = candidates.filtered(lambda unit: unit._current_stock_line().location_dest_id == row.new_quant_id.location_id)
                if not quants:
                    row.replacement_help = _('Немає доступного вільного залишку цього компонента на складі ділянки. Перевірте партію, місце зберігання та резерви; карантинні деталі не пропонуються.')
            except AccessError:
                row.replacement_help = _('Перегляд залишків обмежений чинними правами складу. Зверніться до координатора або уповноваженого складського працівника.')

    @api.onchange('unit_id')
    def _onchange_replacement_unit(self):
        if self.old_line_id and self.old_line_id not in self.available_old_line_ids:
            self.old_line_id = False
            self.old_unit_id = False

    @api.onchange('old_line_id')
    def _onchange_old_component(self):
        self.old_unit_id = self.available_old_unit_ids if len(self.available_old_unit_ids) == 1 else False
        self.replacement_product_id = self.old_product_id
        if self.old_unit_id:
            self.old_quantity = self.env.ref('uom.product_uom_unit')._compute_quantity(1, self.old_product_id.uom_id, round=False)
        else:
            self.old_quantity = min(1, self.old_line_id.quantity_product_uom) if self.old_line_id else 1
        self.new_quantity = self.old_quantity
        self._onchange_replacement_product()

    @api.onchange('replacement_product_id')
    def _onchange_replacement_product(self):
        self.new_quant_id = False
        self.new_unit_id = False
        if self.replacement_product_id == self.old_product_id:
            self.analog_reason = False
        if len(self.available_new_quant_ids) == 1:
            self.new_quant_id = self.available_new_quant_ids
        self._onchange_new_component_quant()

    @api.onchange('new_quant_id')
    def _onchange_new_component_quant(self):
        self.new_unit_id = self.available_new_unit_ids if len(self.available_new_unit_ids) == 1 else False
        if self.new_identity_required:
            self.new_quantity = self.env.ref('uom.product_uom_unit')._compute_quantity(1, self.replacement_product_id.uom_id, round=False)
        elif self.new_tracking == 'serial':
            self.new_quantity = 1

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            wizard = self.env['quality.component.replacement'].browse(vals.get('wizard_id'))
            wizard.check_access_rule('read')
            wizard.alert_id._replacement_editor()
            if vals.get('new_quant_id') and not vals.get('replacement_product_id'):
                vals['replacement_product_id'] = self.env['stock.quant'].browse(vals['new_quant_id']).product_id.id
        return super().create(vals_list)

    def write(self, vals):
        for row in self:
            row.wizard_id.alert_id._replacement_editor()
            if vals.get('wizard_id', row.wizard_id.id) != row.wizard_id.id:
                raise AccessError(_('Рядок заміни не переноситься між випадками.'))
        return super().write(vals)


class ReplacementRepair(models.Model):
    _inherit = 'repair.order'

    quality_internal_production_repair = fields.Boolean(compute='_compute_internal_production_repair')

    @api.depends('quality_native_alert_id', 'partner_id', 'under_warranty', 'picking_id', 'sale_order_id')
    def _compute_internal_production_repair(self):
        for repair in self:
            repair.quality_internal_production_repair = bool(repair.quality_native_alert_id
                and not repair.partner_id and not repair.under_warranty and not repair.picking_id and not repair.sale_order_id)

    @api.model
    def _configure_internal_repair_studio_view(self):
        """Optional Studio presentation at module update; never creates business data.

        Copy the existing widget/modifiers only if the database has that field.
        The original field remains in its original position for customer repairs.
        """
        from copy import deepcopy
        from lxml import etree
        base = self.env.ref('repair.view_repair_order_form')
        # Odoo excludes database/Studio views during module initialization unless
        # explicitly requested. Their fields are already loaded at this stage.
        combined = base.with_context(load_all_views=True)._get_combined_arch()
        specs = etree.Element('data')
        insert = etree.SubElement(specs, 'xpath', expr='//sheet/notebook', position='after')
        details = etree.SubElement(insert, 'details', name='quality_production_repair_properties',
            invisible='not quality_internal_production_repair')
        etree.SubElement(details, 'summary').text = 'Додаткові реквізити'
        # Self-contained even on the first installation, before the later form extension.
        etree.SubElement(details, 'field', name='quality_internal_production_repair', invisible='1')
        group = etree.SubElement(details, 'group')
        for name in ('x_studio_finance_top', 'x_studio_technical_poc', 'x_studio_boolean_field_60g_1j60g5uf8'):
            nodes = combined.xpath("//field[@name='%s'][not(ancestor::details[@name='quality_production_repair_properties'])]" % name)
            if name not in self._fields or not nodes:
                continue
            original = deepcopy(nodes[0])
            original.set('invisible', original.get('invisible', 'False').replace('quality_internal_production_repair', 'False'))
            group.append(original)
            target = "//field[@name='%s'][not(ancestor::details[@name='quality_production_repair_properties'])]" % name
            # Other views are also validated during upgrade with Studio temporarily
            # excluded. Use the same native hidden-field fallback as ui_cleanup_views.
            target += " | //field[@name='unreserve_visible'][not(%s)]" % target
            rule = etree.SubElement(specs, 'xpath', expr=target, position='attributes')
            etree.SubElement(rule, 'attribute', name='invisible', add='quality_internal_production_repair', separator=' or ')
        if not len(group):
            return
        values = dict(name='repair.order.production.optional.properties', model='repair.order',
            inherit_id=base.id, priority=1700, arch_db=etree.tostring(specs, encoding='unicode'))
        view = self.env.ref('quality_vataga.production_repair_studio_compact', raise_if_not_found=False)
        if view:
            view.with_context(load_all_views=True).write(values)
        else:
            view = self.env['ir.ui.view'].with_context(load_all_views=True).create(values)
            self.env['ir.model.data'].create(dict(module='quality_vataga', name='production_repair_studio_compact',
                model='ir.ui.view', res_id=view.id, noupdate=True))

    quality_removed_scrap_complete = fields.Boolean(compute='_compute_removed_scrap_complete')

    @api.depends('state', 'move_ids.state', 'move_ids.move_line_ids')
    def _compute_removed_scrap_complete(self):
        for repair in self:
            sources = repair.move_ids.filtered(lambda move: move.repair_line_type == 'remove').move_line_ids.filtered('quantity')
            scraps = self.env['stock.scrap'].search([('quality_replacement_source_id', 'in', sources.ids), ('state', '=', 'done')]) if sources and self.env['stock.scrap'].check_access_rights('read', raise_exception=False) else self.env['stock.scrap']
            repair.quality_removed_scrap_complete = bool(repair.quality_c_alert_id and repair.state == 'done'
                and sources and set(scraps.quality_replacement_source_id.ids) == set(sources.ids))

    def action_view_removed_component_scraps(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.env['stock.scrap'].check_access_rights('read')
        sources = self.move_ids.filtered(lambda move: move.repair_line_type == 'remove').move_line_ids
        return {'type': 'ir.actions.act_window', 'name': _('Списання знятих компонентів'),
                'res_model': 'stock.scrap', 'view_mode': 'tree,form', 'views': [(False, 'tree'), (False, 'form')],
                'domain': [('quality_replacement_source_id', 'in', sources.ids)]}


    def _replacement_lock(self):
        # FOR UPDATE alone does not refresh a PostgreSQL repeatable-read
        # snapshot. A flushed native row update forces the standard Odoo
        # serialization retry before a concurrent caller can see stale QC or
        # scrap evidence. No stock quantity or historical approval is changed.
        for repair in self.sudo().sorted('id'):
            repair.with_context(repair_context(self.env)).write({'write_date': fields.Datetime.now()})
        self.flush_recordset(['write_date'])
        self.invalidate_recordset()

    def _c_can_cancel_before_posting(self):
        if replacement_rows(self) and self.state == 'under_repair':
            return not self.move_id and not self.quality_c_check_id and not self.move_ids.filtered(lambda move: move.state == 'done')
        return super()._c_can_cancel_before_posting()

    def _replacement_part_values(self, index, row, kind):
        old = self.env['stock.move.line'].browse(row['old_line_id'])
        warehouse = self.quality_c_alert_id.production_case_mo_id.picking_type_id.warehouse_id
        warehouse._quality_check_disassembly_locations()
        if not warehouse.quality_disassembly_defect_location_id:
            raise UserError(_('Налаштуйте захищений ізолятор компонентів на складі CAB.'))
        product = old.product_id if kind == 'remove' else self.env['product.product'].browse(row['new_product_id'])
        return {'name': self.name, 'repair_id': self.id, 'repair_line_type': kind,
            'sequence': 1000 + index * 2 + (kind == 'add'), 'product_id': product.id,
            'product_uom': product.uom_id.id, 'product_uom_qty': row['old_quantity' if kind == 'remove' else 'new_quantity'],
            'company_id': self.company_id.id, 'procure_method': 'make_to_stock',
            'location_id': old.location_dest_id.id if kind == 'remove' else row['new_location_id'],
            'location_dest_id': warehouse.quality_disassembly_defect_location_id.id if kind == 'remove' else old.location_dest_id.id,
            'origin_returned_move_id': old.move_id.id if kind == 'remove' else False}

    def _replacement_entry(self, move):
        return next(((index, row) for index, row in replacement_rows(self)
                     if move.sequence in (1000 + index * 2, 1001 + index * 2)), None)

    def _c_allow_part_create(self, values):
        if not repair_internal(self.env) or self.state != 'draft':
            return False
        for index, row in replacement_rows(self):
            kind = values.get('repair_line_type')
            if kind in ('add', 'remove') and values.get('sequence') == 1000 + index * 2 + (kind == 'add'):
                expected = self._replacement_part_values(index, row, kind)
                return (not self.move_ids.filtered(lambda move: move.sequence == values['sequence'])
                        and all(values.get(key) == value for key, value in expected.items()))
        return False

    def _c_parts_valid(self):
        if not replacement_rows(self):
            return super()._c_parts_valid()
        if any(source_signature(self.env['stock.move.line'].browse(row['old_line_id'])) != row['old_signature']
               for _index, row in replacement_rows(self)):
            return False
        seen = set()
        for move in self.move_ids:
            entry = self._replacement_entry(move)
            if not entry or move.sequence in seen:
                return False
            seen.add(move.sequence)
            expected = self._replacement_part_values(*entry, move.repair_line_type)
            if any((move[key].id if move._fields[key].type == 'many2one' else move[key]) != value
                   for key, value in expected.items() if key != 'name'):
                return False
        return True

    def action_validate(self):
        if not self.filtered(lambda repair: replacement_rows(repair)):
            return super().action_validate()
        with self.env.cr.savepoint():
            self._c_managed()
            self._replacement_lock()
            for repair in self.filtered(lambda order: order.state == 'draft'):
                target = repair.with_context(repair_context(self.env))
                if not target.move_ids:
                    target.env['stock.move'].create([target._replacement_part_values(index, row, kind)
                        for index, row in replacement_rows(target) for kind in ('remove', 'add')])
                # Native Repair recomputes its generic locations when setting
                # picking_type_id during create. Restore the exact approved
                # locations before confirmation/reservation, never change the
                # warehouse's standard Repair operation configuration.
                for move in target.move_ids:
                    entry = target._replacement_entry(move)
                    expected = target._replacement_part_values(*entry, move.repair_line_type)
                    move.write({key: expected[key] for key in ('location_id', 'location_dest_id')})
                target.move_ids._action_confirm(merge=False)
                target._reserve_replacement_parts()
            return super().action_validate()

    def _reserve_replacement_parts(self):
        self.ensure_one()
        context = unit_posting_context(self.with_context(unit_allocation_context(
            self.with_context(repair_context(self.env)).env, quarantine=True)).env)
        target = self.with_context(context)
        for index, row in replacement_rows(target):
            for kind in ('remove', 'add'):
                move = target.move_ids.filtered(lambda part: part.sequence == 1000 + index * 2 + (kind == 'add'))
                if len(move) != 1:
                    raise UserError(_('Потрібна рівно одна штатна пара Add/Remove для кожної заміни.'))
                if kind == 'remove' and move.move_line_ids and all(not line.quality_unit_ids and not line.lot_id
                        and line.state not in ('done', 'cancel') for line in move.move_line_ids):
                    # Native production-location bypass creates an unlabelled
                    # placeholder; it is not a physical component selection.
                    move.move_line_ids.unlink()
                if move.move_line_ids:
                    target._c_validate_part_move(move)
                    move.write({'picked': True})
                    continue
                old = self.env['stock.move.line'].browse(row['old_line_id'])
                unit = self.env['quality.production.unit'].browse(row['old_unit_id' if kind == 'remove' else 'new_unit_id'])
                lot = old.lot_id if kind == 'remove' else self.env['stock.lot'].browse(row['new_lot_id'])
                amount = row['old_quantity' if kind == 'remove' else 'new_quantity']
                if kind == 'add':
                    if unit:
                        unit._lock_stock_identity()
                        unit._check_stock_selection(move)
                    quants = target.env['stock.quant']._get_reserve_quantity(move.product_id,
                        move.location_id, amount, uom_id=move.product_uom, lot_id=lot, strict=True)
                    if not isclose(sum(qty for _quant, qty in quants), amount, abs_tol=1e-9):
                        raise UserError(_('Недостатньо вільної придатної нової деталі. Чужі резерви не знімаються.'))
                move.write({'move_line_ids': [Command.create({'product_id': move.product_id.id,
                    'product_uom_id': move.product_uom.id, 'quantity': amount, 'lot_id': lot.id,
                    'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id,
                    'company_id': self.company_id.id, 'quality_unit_ids': [Command.set(unit.ids)], 'picked': True})], 'picked': True})
                move._recompute_state()

    def action_assign(self):
        managed = self.filtered(lambda repair: replacement_rows(repair))
        if managed:
            if managed != self:
                raise UserError(_('Резервуйте погоджені заміни окремо.'))
            with self.env.cr.savepoint():
                self._c_managed()
                self._replacement_lock()
                for repair in self:
                    repair._reserve_replacement_parts()
            return True
        return super().action_assign()

    def _c_validate_part_move(self, move):
        entry = self._replacement_entry(move)
        if not entry or not repair_internal(self.env) or not self._c_parts_valid():
            return super()._c_validate_part_move(move)
        _index, row = entry
        kind = move.repair_line_type
        old = self.env['stock.move.line'].browse(row['old_line_id'])
        lines = move.move_line_ids.filtered('quantity')
        unit_id = row['old_unit_id' if kind == 'remove' else 'new_unit_id']
        if (len(lines) != 1 or lines.product_id != move.product_id or lines.company_id != move.company_id
                or lines.location_id != move.location_id or lines.location_dest_id != move.location_dest_id
                or lines.lot_id.id != (old.lot_id.id if kind == 'remove' else row['new_lot_id'])
                or lines.quality_unit_ids.ids != ([unit_id] if unit_id else [])
                or lines.owner_id or lines.package_id or lines.result_package_id
                or not isclose(lines.quantity_product_uom, row['old_quantity' if kind == 'remove' else 'new_quantity'], abs_tol=1e-9)):
            raise UserError(_('Рядки Repair Add/Remove не відповідають погодженим деталям, партіям і кількості.'))

    def action_repair_done(self):
        managed = self.filtered(lambda repair: replacement_rows(repair))
        if not managed:
            return super().action_repair_done()
        if managed != self:
            raise UserError(_('Завершуйте погоджені заміни окремо.'))
        with self.env.cr.savepoint():
            self._c_managed()
            self._replacement_lock()
            for repair in self.filtered(lambda order: order.state != 'done'):
                original_moves = self.env['stock.move.line'].browse([row['old_line_id'] for _i, row in replacement_rows(repair)]).move_id
                for move in original_moves.sorted('id'):
                    move.sudo().write({'write_date': fields.Datetime.now()})
                original_moves.flush_recordset(['write_date'])
                repair._reserve_replacement_parts()
                if len(repair.move_ids) != 2 * len(replacement_rows(repair)):
                    raise UserError(_('План заміни не покритий фактичними Add/Remove.'))
                requests = defaultdict(float)
                for _index, row in replacement_rows(repair):
                    old = self.env['stock.move.line'].browse(row['old_line_id'])
                    requests[old.move_id.id, old.lot_id.id] += row['old_quantity']
                    check_return_budget(old, requests[old.move_id.id, old.lot_id.id])
            result = super().action_repair_done()
            for repair in managed:
                for move in repair.move_ids:
                    repair.with_context(repair_context(self.env))._c_validate_part_move(move)
                    if move.state != 'done':
                        raise UserError(_('Заміна не має фактичного складського проведення.'))
            return result

    def action_unreserve(self):
        managed = self.filtered(lambda repair: replacement_rows(repair))
        if not managed:
            return super().action_unreserve()
        self._c_managed()
        self._replacement_lock()
        own = self.with_context(repair_context(self.env)).move_ids.filtered(
            lambda move: move.repair_line_type == 'add' and move.state not in ('draft', 'done', 'cancel'))
        own.write({'picked': False})
        return own._do_unreserve()

    def action_repair_cancel(self):
        if self.filtered(lambda repair: replacement_rows(repair)):
            self._c_managed()
            self._replacement_lock()
        return super().action_repair_cancel()

    def action_scrap_removed_components(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._c_actor()
            self._replacement_lock()
            if self.state != 'done' or not (replacement_rows(self) or self.quality_native_parts):
                raise UserError(_('Спочатку фактично завершіть погоджену заміну.'))
            target = self.with_context(unit_posting_context(self.with_context(
                unit_allocation_context(self.with_context(repair_context(self.env)).env, quarantine=True)).env))
            sources = target.move_ids.filtered(lambda move: move.repair_line_type == 'remove').move_line_ids.filtered('quantity')
            from .production_disassembly_stock import _stock_quantity
            for source in sources:
                previous = target.env['stock.scrap'].search([('quality_replacement_source_id', '=', source.id)])
                if previous:
                    if previous.state != 'done':
                        raise UserError(_('Є незавершений доказ списання знятої деталі.'))
                    continue
                if _stock_quantity(target.env, source.product_id, source.lot_id, source.location_dest_id) + 1e-9 < source.quantity_product_uom:
                    raise UserError(_('Знята деталь відсутня в ізоляторі або зарезервована.'))
                scrap = target.env['stock.scrap'].create({'quality_replacement_source_id': source.id,
                    'product_id': source.product_id.id, 'product_uom_id': source.product_uom_id.id,
                    'scrap_qty': source.quantity, 'lot_id': source.lot_id.id,
                    'company_id': source.company_id.id, 'location_id': source.location_dest_id.id,
                    'origin': self.name, 'should_replenish': False})
                if not scrap.scrap_location_id.scrap_location or scrap.scrap_location_id.usage != 'inventory':
                    raise UserError(_('Налаштуйте стандартну локацію остаточного списання.'))
                scrap.action_validate()
                posted = scrap.move_ids.move_line_ids.filtered('quantity')
                if (len(posted) != 1 or posted.state != 'done' or posted.product_id != source.product_id
                        or posted.lot_id != source.lot_id or posted.quality_unit_ids != source.quality_unit_ids
                        or posted.location_id != source.location_dest_id
                        or posted.location_dest_id != scrap.scrap_location_id
                        or not isclose(posted.quantity_product_uom, source.quantity_product_uom, abs_tol=1e-9)):
                    raise UserError(_('Списання не підтвердило фактичну зняту деталь.'))
            return {'type': 'ir.actions.act_window', 'res_model': 'stock.scrap', 'view_mode': 'tree,form',
                    'domain': [('quality_replacement_source_id', 'in', sources.ids)]}


class ReplacementMove(models.Model):
    _inherit = 'stock.move'

    def write(self, vals):
        if not repair_internal(self.env) and self.filtered(lambda move: replacement_rows(move.repair_id)) and {
                'sequence', 'origin_returned_move_id', 'procure_method', 'picked', 'picking_id',
                'production_id', 'raw_material_production_id', 'workorder_id', 'scrap_id',
                'unbuild_id', 'consume_unbuild_id', 'move_orig_ids', 'move_dest_ids'} & vals.keys():
            raise AccessError(_('Призначення рядка погодженої заміни незмінне.'))
        return super().write(vals)


class ReplacementUnit(models.Model):
    _inherit = 'quality.production.unit'

    def _check_stock_selection(self, move, line=False):
        repair = move.repair_id
        removed = move.scrap_id.quality_replacement_source_id
        if removed and repair_internal(self.env):
            self.ensure_one()
            if (self.state != 'active' or removed.quality_unit_ids != self or self._current_stock_line() != removed
                    or move.location_id != removed.location_dest_id or move.product_id != removed.product_id
                    or not move.location_dest_id.scrap_location):
                raise UserError(_('Списується тільки фізична деталь фактичного Remove з ізолятора.'))
            return removed
        if repair.quality_c_alert_id and move.repair_line_type == 'remove' and repair_internal(self.env):
            self.ensure_one()
            entry = repair._replacement_entry(move)
            if not entry or entry[1]['old_unit_id'] != self.id:
                raise UserError(_('Фізична знята деталь не відповідає плану.'))
            source = self.env['stock.move.line'].browse(entry[1]['old_line_id'])
            if self.state != 'active' or self._current_stock_line() != source:
                raise UserError(_('Компонент уже знято, списано або використано іншим шляхом.'))
            return source
        # Add still uses the normal proven-good selection; the final-product
        # self move retains the existing C identity validation.
        if repair.quality_c_alert_id and move.repair_line_type == 'add' and repair_internal(self.env):
            from .production_case_repair import CRepairUnit
            return super(CRepairUnit, self)._check_stock_selection(move, line)
        return super()._check_stock_selection(move, line)


class ReplacementMoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _replacement_guard(self, move=False):
        moves = self.move_id | (move or self.env['stock.move'])
        if not repair_internal(self.env) and moves.filtered(lambda item: replacement_rows(item.repair_id)):
            raise AccessError(_('Складські рядки заміни змінюються лише перевіреним виконанням Repair.'))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['move_id']).get('move_id')
        for vals in vals_list:
            self._replacement_guard(self.env['stock.move'].browse(vals.get('move_id', default)))
        return super().create(vals_list)

    def write(self, vals):
        if {'move_id', 'product_id', 'lot_id', 'quantity', 'product_uom_id', 'location_id', 'location_dest_id',
                'company_id', 'quality_unit_ids', 'picked', 'owner_id', 'package_id', 'result_package_id',
                'consume_line_ids', 'produce_line_ids'} & vals.keys():
            self._replacement_guard(self.env['stock.move'].browse(vals.get('move_id')))
        return super().write(vals)

    def unlink(self):
        self._replacement_guard()
        return super().unlink()

    @timed
    def _action_done(self):
        self._replacement_guard()
        with phase(self.env.cr, "ReplacementMoveLine.super._action_done"):
            return super()._action_done()


class ReplacementScrap(models.Model):
    _inherit = 'stock.scrap'

    quality_replacement_source_id = fields.Many2one('stock.move.line', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Фактичне зняття Repair Remove')
    _sql_constraints = [('replacement_source_once', 'unique(quality_replacement_source_id)',
                         'Цей фактично знятий компонент уже списано.')]

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['quality_replacement_source_id']).get('quality_replacement_source_id')
        if not repair_internal(self.env) and any(vals.get('quality_replacement_source_id', default) for vals in vals_list):
            raise AccessError(_('Списання знятого компонента створює лише виконаний Repair.'))
        return super().create(vals_list)

    def write(self, vals):
        if not repair_internal(self.env) and (self.quality_replacement_source_id or 'quality_replacement_source_id' in vals):
            raise AccessError(_('Доказ списання знятого компонента незмінний.'))
        return super().write(vals)

    def _prepare_move_values(self):
        values = super()._prepare_move_values()
        if self.quality_replacement_source_id:
            if not repair_internal(self.env):
                raise AccessError(_('Пряме проведення списання знятого компонента заборонене.'))
            for operation, _identifier, row in values['move_line_ids']:
                if operation != Command.CREATE:
                    raise UserError(_('Змінилася структура штатного stock.scrap.'))
                row['quality_unit_ids'] = [Command.set(self.quality_replacement_source_id.quality_unit_ids.ids)]
        return values

    def action_validate(self):
        if self.quality_replacement_source_id and not repair_internal(self.env):
            raise AccessError(_('Списуйте знятий компонент з його Repair.'))
        return super().action_validate()

    def do_scrap(self):
        if self.quality_replacement_source_id and not repair_internal(self.env):
            raise AccessError(_('Пряме повторне списання заборонене.'))
        return super().do_scrap()

    def do_replenish(self, values=False):
        if self.quality_replacement_source_id:
            raise UserError(_('Заміна не створює автоматичних закупівель. Непокритий дефіцит повідомляється відповідальному закупівельнику після остаточного списання.'))
        return super().do_replenish(values=values)
