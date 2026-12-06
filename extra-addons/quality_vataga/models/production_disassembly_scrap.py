"""Final native scrap of failed recovered parts, under the existing D decision."""
from math import isclose

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_disassembly_stock import disassembly_context, disassembly_internal, _stock_quantity
from .production_unit_stock import prove_unit_quarantine


SCRAP_LINKS = {'quality_d_unbuild_id', 'quality_d_unit_id', 'quality_d_source_line_id'}


class DisassemblyFinalDisposal(models.Model):
    _inherit = 'mrp.unbuild'

    quality_component_scrap_ids = fields.One2many('stock.scrap', 'quality_d_unbuild_id',
        string='Списання зіпсованих компонентів', readonly=True)
    quality_d_can_execute = fields.Boolean(compute='_compute_quality_d_actions')
    quality_sort_can_prepare = fields.Boolean(compute='_compute_quality_d_actions')
    quality_sort_can_execute = fields.Boolean(compute='_compute_quality_d_actions')
    quality_component_can_scrap = fields.Boolean(compute='_compute_quality_d_actions')

    @api.depends_context('uid', 'company')
    @api.depends('state', 'quality_sort_scope', 'quality_sort_picking_id.state', 'quality_component_scrap_ids.state',
                 'quality_sort_check_ids.quality_state', 'quality_alert_id.production_executor_id',
                 'quality_alert_id.production_master_id', 'quality_alert_id.approval_user_id')
    def _compute_quality_d_actions(self):
        for order in self:
            record = order.sudo()
            actor = bool(order.quality_alert_id and order.quality_alert_id._quality_disassembly_actor_available())
            order.quality_d_can_execute = bool(actor and record.state == 'draft')
            order.quality_sort_can_prepare = bool(record.quality_alert_id and record.state == 'done'
                and not record.quality_sort_scope and self.env.user.has_group('quality.group_quality_manager'))
            order.quality_sort_can_execute = bool(actor and record.state == 'done' and record.quality_sort_scope
                and not record.quality_sort_picking_id and record.quality_sort_check_ids
                and all(check.quality_state in ('pass', 'fail') for check in record.quality_sort_check_ids))
            warehouse = record.mo_id.picking_type_id.warehouse_id
            order.quality_component_can_scrap = bool(actor and record.quality_sort_picking_id.state == 'done'
                and not record.quality_component_scrap_ids and record.quality_sort_picking_id.move_line_ids.filtered(
                    lambda line: line.quantity > 0 and line.location_dest_id == warehouse.quality_disassembly_defect_location_id))

    def write(self, vals):
        if 'quality_component_scrap_ids' in vals and not disassembly_internal(self.env):
            raise AccessError(_('Документи остаточного списання створює лише підтверджене виконання D.'))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env) and (
                any(vals.get('quality_component_scrap_ids') for vals in vals_list)
                or self.default_get(['quality_component_scrap_ids']).get('quality_component_scrap_ids')):
            raise AccessError(_('Не можна вкладати складські списання у створення заявки D.'))
        return super().create(vals_list)

    def _quality_failed_component_lines(self):
        self.ensure_one()
        warehouse = self.mo_id.picking_type_id.warehouse_id
        picking = self.quality_sort_picking_id
        if not picking or picking.state != 'done' or not self.quality_sort_scope:
            raise UserError(_('Спочатку завершіть перевірку та фізичне сортування компонентів.'))
        lines = picking.move_line_ids.filtered(lambda line: line.quantity > 0)
        expected = {key for group in self.quality_sort_scope['groups'] for key in group['unit_ids']}
        raw_ids = {key for group in self.quality_sort_scope['groups'] for key in group.get('source_line_ids', [])}
        raw_lines = lines.filtered(lambda line: not line.quality_unit_ids)
        if (set(lines.quality_unit_ids.ids) != expected or len(lines) != len(expected) + len(raw_lines)
                or set(raw_lines.move_id.move_orig_ids.move_line_ids.ids) != raw_ids
                or any(line.state != 'done' or line.move_id.quality_disassembly_sort_id != self
                    or len(line.quality_unit_ids) > 1 or line.company_id != self.company_id
                    or (line.quality_unit_ids and (line.product_id != line.quality_unit_ids.product_id or line.lot_id != line.quality_unit_ids.lot_id))
                    or line.location_id != warehouse.quality_disassembly_inspection_location_id
                    or line.location_dest_id not in (warehouse.lot_stock_id | warehouse.quality_disassembly_defect_location_id)
                    for line in lines)):
            raise UserError(_('Немає незмінного складського доказу сортування компонентів D.'))
        for source in self.env['stock.move.line'].sudo().browse(sorted(raw_ids)):
            portions = raw_lines.filtered(lambda line: line.move_id.move_orig_ids == source.move_id)
            if (not portions or len(portions) != len(portions.location_dest_id)
                    or any(line.product_id != source.product_id or line.lot_id != source.lot_id
                        or line.owner_id or line.package_id or line.result_package_id for line in portions)
                    or not isclose(sum(portions.mapped('quantity_product_uom')), source.quantity_product_uom, abs_tol=1e-9)):
                raise UserError(_('Кількісний розподіл матеріалу не відповідає фактичному відновленню.'))
        return lines.filtered(lambda line: line.location_dest_id == warehouse.quality_disassembly_defect_location_id)

    def action_scrap_disassembly_components(self):
        with self.env.cr.savepoint():
            return self._quality_scrap_disassembly_components()

    def _quality_scrap_disassembly_components(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.quality_alert_id._quality_disassembly_authority()
        self.invalidate_recordset()
        lines = self.sudo()._quality_failed_component_lines()
        if not lines:
            raise UserError(_('Після контролю немає зіпсованих компонентів для списання.'))
        scraps = self.sudo().quality_component_scrap_ids
        if scraps:
            if (set(scraps.quality_d_source_line_id.ids) != set(lines.ids)
                    # Historical identified D records predate the source link.
                    and set(scraps.quality_d_unit_id.ids) != set(lines.quality_unit_ids.ids)
                    or len(scraps) != len(lines) or any(scrap.state != 'done' for scrap in scraps)):
                raise UserError(_('Історія остаточного списання не відповідає зіпсованим фізичним компонентам.'))
            return self._quality_component_scrap_action()
        units = lines.quality_unit_ids
        units._lock_stock_identity()
        target = self.with_company(self.company_id)
        context = disassembly_context(target.env)
        for line in lines.sorted('id'):
            unit = line.quality_unit_ids
            if unit and (unit.state != 'active' or unit._current_stock_line() != line):
                raise UserError(_('Зіпсований компонент уже вибув або більше не перебуває в цьому ізоляторі.'))
            if unit:
                proof = prove_unit_quarantine(self.env, line)
                if not proof['unit_stock_proven'] or proof['held_unit_ids'] != unit.ids:
                    raise UserError(_('Ізолятор не має повного доказу кількості та фізичного ID компонента.'))
            before = _stock_quantity(target.env, line.product_id, line.lot_id, line.location_dest_id)
            if before < line.quantity_product_uom:
                raise UserError(_('Недостатній фактичний залишок зіпсованого компонента.'))
            scrap = self.env['stock.scrap'].with_context(context).create({
                'quality_d_unbuild_id': self.id, 'quality_d_unit_id': unit.id,
                'quality_d_source_line_id': line.id,
                'company_id': self.company_id.id, 'product_id': line.product_id.id,
                'product_uom_id': line.product_uom_id.id, 'scrap_qty': line.quantity,
                'lot_id': line.lot_id.id, 'location_id': line.location_dest_id.id,
                # Native MRP scrap.production_id adds another raw consumption
                # move to the closed MO. This is disposal AFTER recovery, not
                # a second manufacturing consumption. Trace through unbuild.
                'origin': '%s — %s' % (self.mo_id.name, self.name), 'should_replenish': False})
            if (not scrap.scrap_location_id.active or not scrap.scrap_location_id.scrap_location
                    or scrap.scrap_location_id.usage != 'inventory'
                    or scrap.scrap_location_id.company_id not in (self.env['res.company'], self.company_id)):
                raise UserError(_('Не налаштована чинна стандартна локація списання цієї компанії.'))
            scrap.action_validate()
            posted = scrap.move_ids.move_line_ids.filtered(lambda row: row.quantity > 0)
            if (scrap.state != 'done' or len(posted) != 1 or posted.state != 'done'
                    or posted.quality_unit_ids != unit or posted.product_id != line.product_id
                    or posted.lot_id != line.lot_id or posted.company_id != self.company_id
                    or posted.location_id != line.location_dest_id or posted.location_dest_id != scrap.scrap_location_id
                    or not isclose(posted.quantity_product_uom, line.quantity_product_uom, abs_tol=1e-9)
                    or (unit and (unit.state != 'scrapped' or unit.terminal_line_id != posted))
                    or not isclose(before - _stock_quantity(target.env, line.product_id, line.lot_id,
                        line.location_dest_id), line.quantity_product_uom, abs_tol=1e-9)):
                raise UserError(_('Післяконтроль не підтвердив точне остаточне списання компонента.'))
        self.with_context(context).message_post(author_id=self.env.user.partner_id.id,
            body=_('Зіпсовані відновлені компоненти списано з ізолятора стандартними stock.scrap. Годні вироби та компоненти збережено.'))
        return self._quality_component_scrap_action()

    def _quality_component_scrap_action(self):
        return {'type': 'ir.actions.act_window', 'res_model': 'stock.scrap', 'view_mode': 'tree,form',
                'domain': [('quality_d_unbuild_id', '=', self.id)]}


class DisassemblyScrap(models.Model):
    _inherit = 'stock.scrap'

    quality_d_unbuild_id = fields.Many2one('mrp.unbuild', string='Розбирання D', readonly=True,
        copy=False, ondelete='restrict', check_company=True, index=True)
    quality_d_unit_id = fields.Many2one('quality.production.unit', string='Зіпсований фізичний компонент',
        readonly=True, copy=False, ondelete='restrict', check_company=True)
    quality_d_source_line_id = fields.Many2one('stock.move.line', string='Фактичне джерело компонента',
        readonly=True, copy=False, ondelete='restrict', check_company=True)

    _sql_constraints = [('one_d_unit_scrap', 'unique(quality_d_unbuild_id, quality_d_unit_id)',
                         'Цей фізичний компонент уже списаний у межах розбирання.'),
                        ('one_d_source_scrap', 'unique(quality_d_source_line_id)',
                         'Це фактичне відновлення вже остаточно списано.')]

    @api.model_create_multi
    def create(self, vals_list):
        if not disassembly_internal(self.env):
            defaults = self.default_get(list(SCRAP_LINKS))
            if any(any(dict(defaults, **vals).get(key) for key in SCRAP_LINKS) for vals in vals_list):
                raise AccessError(_('Списання компонента D створюється лише з проведеної розбірки.'))
            vals_list = [dict(vals, quality_d_unbuild_id=False, quality_d_unit_id=False) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if not disassembly_internal(self.env) and (self.quality_d_unbuild_id or SCRAP_LINKS & vals.keys()):
            raise AccessError(_('Не можна змінити або повторно провести складський доказ списання D.'))
        return super().write(vals)

    def _prepare_move_values(self):
        values = super()._prepare_move_values()
        if self.quality_d_unbuild_id:
            if not disassembly_internal(self.env):
                raise AccessError(_('Складський рух компонента створює лише підтверджене виконання D.'))
            for operation, _identifier, row in values['move_line_ids']:
                if operation != Command.CREATE:
                    raise UserError(_('Нативний stock.scrap змінив структуру підготовки рухів.'))
                row['quality_unit_ids'] = [Command.set(self.quality_d_unit_id.ids)]
        return values

    def action_validate(self):
        if self.quality_d_unbuild_id and not disassembly_internal(self.env):
            raise AccessError(_('Виконуйте остаточне списання з підтвердженого документа розбирання.'))
        return super().action_validate()

    def do_scrap(self):
        if self.quality_d_unbuild_id and not disassembly_internal(self.env):
            raise AccessError(_('Повторний прямий виклик списання D заборонений.'))
        return super().do_scrap()

    def do_replenish(self, values=False):
        if self.quality_d_unbuild_id:
            raise UserError(_('Остаточне списання D не створює автоматичних закупівель. Дефіцит обробляється окремим сповіщенням закупівельнику.'))
        return super().do_replenish(values=values)


class DisassemblyCompletion(models.Model):
    _inherit = 'quality.alert'

    production_case_status = fields.Selection(selection_add=[
        ('waiting_d', 'Обробка розбирання та компонентів D'), ('done', 'Обробку браку завершено')])

    @api.depends('quality_unbuild_ids.quality_sort_picking_id.state',
                 'quality_unbuild_ids.quality_component_scrap_ids.state')
    def _compute_case_status(self):
        super()._compute_case_status()
        for case in self:
            completed = case.sudo().quality_unbuild_ids.filtered(lambda order: order.state == 'done')
            if not completed or case.production_case_held_qty:
                continue
            finished = True
            for order in completed:
                if not order.quality_sort_picking_id or order.quality_sort_picking_id.state != 'done':
                    finished = False
                    break
                try:
                    bad_lines = order._quality_failed_component_lines()
                except UserError:
                    finished = False
                    break
                scraps = order.quality_component_scrap_ids
                historical = not bad_lines.filtered(lambda line: not line.quality_unit_ids)
                if ((set(scraps.quality_d_source_line_id.ids) != set(bad_lines.ids)
                        and not (historical and set(scraps.quality_d_unit_id.ids) == set(bad_lines.quality_unit_ids.ids)))
                        or len(scraps) != len(bad_lines)
                        or any(scrap.state != 'done' for scrap in scraps)):
                    finished = False
                    break
            if finished:
                case.production_case_status = 'done'
                case.production_case_reason = _('Розбирання завершено; годні компоненти повернуто на склад, зіпсовані списано. Початковий FAIL збережено.')
