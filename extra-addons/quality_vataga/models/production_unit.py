"""Physical labels shared by operations; this model does not maintain stock.

Creation uses the existing immutable actual-quantity snapshot. A scan binds an
explicit physical ID, never the ordinal of another operation's matrix row.
"""
import uuid

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .production_unit_identity import identity_context, identity_internal


class ProductionUnit(models.Model):
    _name = 'quality.production.unit'
    _description = 'Індивідуальна етикетка виробу ВТК'
    _order = 'lot_id, suffix, id'
    _check_company_auto = True

    name = fields.Char(string='Ідентифікатор виробу', required=True, readonly=True, copy=False)
    code = fields.Char(string='Код етикетки', required=True, readonly=True, copy=False, index=True)
    suffix = fields.Integer(required=True, readonly=True, copy=False)
    production_id = fields.Many2one('mrp.production', string='Виготовлено за MO', required=True,
                                  readonly=True, ondelete='restrict', check_company=True, index=True)
    company_id = fields.Many2one(related='production_id.company_id', store=True)
    product_id = fields.Many2one(related='production_id.product_id', string='Товар', store=True)
    lot_id = fields.Many2one('stock.lot', string='Спільна партія', required=True, readonly=True,
                           ondelete='restrict', check_company=True, index=True)
    state = fields.Selection([('active', 'Діючий'), ('scrapped', 'Списано'), ('unbuilt', 'Розібрано')],
                             string='Стан ідентифікатора', required=True, default='active', readonly=True)
    sample_ids = fields.One2many('quality.check.sample', 'unit_id', string='Перевірки виробу', readonly=True)
    source_line_id = fields.Many2one('stock.move.line', string='Фактичний випуск', readonly=True,
                                    copy=False, ondelete='restrict', check_company=True)
    release_line_id = fields.Many2one('stock.move.line', string='Дозволений випуск', readonly=True,
                                     copy=False, ondelete='restrict', check_company=True)
    terminal_line_id = fields.Many2one('stock.move.line', string='Остаточне вибуття', readonly=True,
                                      copy=False, ondelete='restrict', check_company=True)

    _sql_constraints = [
        ('code_unique', 'unique(code)', 'Код фізичного виробу вже існує.'),
        ('lot_suffix_unique', 'unique(lot_id, suffix)', 'Суфікс виробу цієї партії вже існує.'),
        ('suffix_positive', 'check(suffix > 0)', 'Суфікс повинен бути додатним.'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        if not identity_internal(self.env):
            raise AccessError(_('Етикетки створюються лише з підтвердженої фактичної кількості QC.'))
        # Public QC actions preserve caller context. No default_* value may
        # manufacture a stock proof, genealogy or a scanned sample binding.
        return super().create([dict(vals, source_line_id=False, release_line_id=False,
            terminal_line_id=False, current_line_id=False, parent_ids=[Command.clear()],
            movement_line_ids=[Command.clear()], sample_ids=[Command.clear()], state='active',
            create_uid=self.env.uid, create_date=fields.Datetime.now()) for vals in vals_list])

    def write(self, vals):
        if not identity_internal(self.env) or set(vals) - {
                'source_line_id', 'release_line_id', 'terminal_line_id', 'state',
                'current_line_id', 'parent_ids', 'write_date'}:
            raise AccessError(_('Ідентичність виробу та її історія не редагуються.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _keep_identity(self):
        raise UserError(_('Історичні ідентифікатори виробів не видаляються.'))

    @api.constrains('production_id', 'lot_id', 'suffix', 'name', 'code')
    def _check_identity_source(self):
        for unit in self:
            if (not unit.production_id.quality_unit_identity_enabled
                    or unit.lot_id.product_id != unit.product_id
                    or unit.lot_id.company_id != unit.company_id
                    or unit.production_id.picking_type_id.warehouse_id.code != 'CAB'):
                raise ValidationError(_('Ідентифікатор не відповідає новому поштучному MO на складі CAB та його партії.'))

    @api.model
    def _for_check(self, check, create=False):
        """One label pool for the actual MO/lot, reused by every operation.

        The caller locks its QC first, as the existing QC completion path does.
        MO then lot locks serialize label allocation across different checks.
        Historical/unconfigured checks never obtain a pool through this method.
        """
        production = check.production_id
        lot = check.automatic_sample_lot_id
        count = check.automatic_sample_count
        if (not production.quality_unit_identity_enabled or not count or not lot
                or count != len(check.sample_ids) or check.quality_recheck_of_id
                or check.x_control_stage != 'in_process' or check not in production._quality_matrix_checks()
                or production.state == 'cancel' or lot.product_id != production.product_id
                or lot.company_id != production.company_id):
            raise UserError(_('Спочатку сформуйте матрицю на підтверджену фактичну кількість і партію нового MO.'))
        production.sudo().write({'write_date': fields.Datetime.now()})
        production.flush_recordset(['write_date'])
        actual, _message = check._get_in_process_sample_quantity()
        if actual != count:
            raise UserError(_('Фактична кількість змінилася після формування матриці. Етикетки не створено.'))
        # A lock-only SELECT leaves a competing REPEATABLE READ transaction
        # with a stale pool snapshot. Touch + flush the shared lot so standard
        # Odoo serialization retry obtains a fresh snapshot, also across MOs.
        lot.sudo().write({'write_date': fields.Datetime.now()})
        lot.flush_recordset(['write_date'])
        units = production.sudo()._quality_scope_units().filtered(lambda unit: unit.lot_id == lot)
        if units:
            if len(units) != count or any(unit.state != 'active' for unit in units):
                raise UserError(_('Набір етикеток вже зафіксовано. Кількість або стан виробів змінилися.'))
            return units
        if not create:
            return units
        if production.quality_unit_continuation:
            raise UserError(_('Для продовження використовуються лише реально спожиті ID, без нових етикеток.'))
        if check.quality_state != 'none' or any(check.sample_ids.mapped('unit_id')):
            raise UserError(_('Не створюйте фізичні відповідності для завершеного історичного контролю.'))
        if self.sudo().search_count([('production_id', '=', production.id), ('lot_id', '!=', lot.id)], limit=1):
            raise UserError(_('Етикетки цього MO вже створено для іншої партії. Потрібне окреме виробництво.'))
        last = self.sudo().search([('lot_id', '=', lot.id)], order='suffix desc', limit=1).suffix
        return self.sudo().with_context(identity_context(self.env)).create([
            {'production_id': production.id, 'lot_id': lot.id, 'suffix': last + offset,
             'name': '%s-%03d' % (lot.name, last + offset), 'code': 'QVU:' + uuid.uuid4().hex}
            for offset in range(1, count + 1)
        ])

    def action_print_labels(self):
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self or any(unit.state != 'active' for unit in self):
            raise UserError(_('Друкувати можна лише діючі фізичні ідентифікатори.'))
        return self.env.ref('quality_vataga.production_unit_label_report').report_action(self)


class ProductUnitIdentity(models.Model):
    _inherit = 'product.template'

    quality_unit_identity_control = fields.Boolean(
        string='Індивідуальні етикетки ВТК', copy=False,
        groups='quality.group_quality_manager,stock.group_stock_manager',
        help='Лише нові MO на складі CAB з етапами B/C. Етикетку наносять на фізичний виріб і сканують на кожній операції.')

    def write(self, vals):
        if 'quality_unit_identity_control' in vals and not vals['quality_unit_identity_control']:
            units = self.env['quality.production.unit'].sudo().search([
                ('product_id.product_tmpl_id', 'in', self.ids), ('state', '=', 'active')])
            if any(not unit._current_stock_line() or unit._current_stock_line().location_dest_id.usage == 'internal'
                   for unit in units):
                raise UserError(_('Не вимикайте фізичну ідентифікацію, доки є вироби на складі або в карантині.'))
        return super().write(vals)

    @api.constrains('quality_unit_identity_control', 'quality_partial_production_control',
                    'quality_production_case_control', 'tracking', 'uom_id', 'type')
    def _check_unit_control_configuration(self):
        unit = self.env.ref('uom.product_uom_unit')
        for product in self.sudo():
            if product.quality_unit_identity_control and (
                    not product.quality_partial_production_control or not product.quality_production_case_control
                    or product.type != 'product'
                    or product.tracking not in ('lot', 'serial')
                    or product.uom_id.category_id != unit.category_id):
                raise ValidationError(_('Індивідуальні етикетки потребують етапів B/C та обліку партії або серії.'))


class ProductionUnitIdentity(models.Model):
    _inherit = 'mrp.production'

    quality_unit_identity_enabled = fields.Boolean(readonly=True, copy=False)
    quality_unit_ids = fields.One2many('quality.production.unit', 'production_id', string='Вироби ВТК', readonly=True)

    def _quality_scope_units(self):
        return self.quality_unit_ids

    def action_open_quality_units(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.env['quality.production.unit'].check_access_rights('read')
        return {'type': 'ir.actions.act_window', 'name': _('Вироби ВТК'),
                'res_model': 'quality.production.unit', 'view_mode': 'tree,form',
                'domain': [('id', 'in', self._quality_scope_units().ids)],
                'context': dict(self.env.context, create=False)}

    @api.model_create_multi
    def create(self, vals_list):
        productions = super().create([dict(vals, quality_unit_identity_enabled=False) for vals in vals_list])
        for production in productions:
            if (production.quality_partial_release_enabled and production.quality_production_case_enabled
                    and production.product_id.sudo().quality_unit_identity_control
                    and production.product_id.tracking in ('lot', 'serial')
                    and production.picking_type_id.warehouse_id.code == 'CAB'):
                production.with_context(identity_context(self.env)).write({'quality_unit_identity_enabled': True})
        return productions

    def write(self, vals):
        if 'quality_unit_identity_enabled' in vals and not identity_internal(self.env):
            raise AccessError(_('Ідентифікацію фіксує лише створення нового поштучного MO.'))
        return super().write(vals)

    def _quality_disposition_facts(self):
        receipts, checks, sources, facts = super()._quality_disposition_facts()
        if self.quality_unit_identity_enabled:
            samples = {row.id: row for row in checks.sample_ids}
            for check in facts:
                for sample in check['samples']:
                    sample['unit_id'] = samples[sample['id']].unit_id.id
        return receipts, checks, sources, facts

    def _quality_disposition_options(self, receipts, checks, sources, facts):
        if not self.quality_unit_identity_enabled:
            return super()._quality_disposition_options(receipts, checks, sources, facts)
        records = self.sudo()._quality_scope_units()
        unit_sources = []
        for source in sources:
            matching = [item for item in sources if item['lot_id'] == source['lot_id']]
            pool = records.filtered(lambda item: item.lot_id.id == source['lot_id'])
            # Never assign individual labels between multiple physical receipt
            # lines by row order. That requires a separate explicit allocation.
            if (len(matching) != 1 or len(pool) != source['quantity'] or source['owner_id']
                    or source['package_id'] or any(item._receipt_line_for(self) and item._receipt_line_for(self).id != source['id']
                                                  for item in pool)):
                return {'unit_sources': [], 'require_unit_identity': True}
            if not self.quality_unit_continuation:
                pool.with_context(identity_context(self.env)).write({'source_line_id': source['id']})
            from .production_unit_stock import unit_allocation_context
            source_record = self.env['stock.move.line'].sudo().browse(source['id'])
            if source_record.quality_unit_ids and source_record.quality_unit_ids != pool:
                raise UserError(_('Фізичний склад джерела вже зафіксовано інакше.'))
            if not source_record.quality_unit_ids:
                source_record.with_context(unit_allocation_context(self.env, quarantine=True)).write({
                    'quality_unit_ids': [Command.set(pool.ids)]})
            unit_sources.extend({'id': item.id, 'lot_id': item.lot_id.id, 'source_id': source['id'],
                                 'state': 'quarantine' if item.state == 'active' and item._current_stock_line() == source_record
                                 else item.state} for item in pool)
        return {'unit_sources': unit_sources, 'require_unit_identity': True}

    def _quality_record_unit_release(self, releases, plan):
        if not self.quality_unit_identity_enabled:
            return super()._quality_record_unit_release(releases, plan)
        for source_id, unit_ids in plan.get('unit_allocations', {}).items():
            units = self.sudo()._quality_scope_units().filtered(lambda item: item.id in unit_ids)
            source = self.env['stock.move.line'].sudo().browse(source_id)
            lines = releases.filtered(lambda move: move.quality_held_move_id == source.move_id
                                      and move.state == 'done').move_line_ids.filtered(
                lambda line: line.lot_id == source.lot_id and line.quantity > 0)
            if (len(units) != len(unit_ids) or len(lines) != 1
                    or any(item._receipt_line_for(self) != source or item._current_stock_line() != source
                           or item.state != 'active' for item in units)
                    or lines.location_id != source.location_dest_id
                    or lines.product_id != source.product_id or lines.company_id != source.company_id
                    or lines.owner_id or lines.package_id or lines.result_package_id
                    or lines.product_uom_id._compute_quantity(lines.quantity, self.env.ref('uom.product_uom_unit'),
                                                              round=False) != len(units)):
                raise UserError(_('Проведений випуск не відповідає підтвердженим фізичним виробам.'))
            units.filtered(lambda unit: not unit.release_line_id).with_context(identity_context(self.env)).write({'release_line_id': lines.id})
            # Native movements are already done and were checked above. These
            # links describe their physical coverage; they do not move stock.
            from .production_unit_stock import unit_allocation_context
            lines.with_context(unit_allocation_context(self.env, quarantine=True)).write({'quality_unit_ids': [Command.set(units.ids)]})
            units.with_context(identity_context(self.env)).write({'current_line_id': lines.id})


class SampleUnitIdentity(models.Model):
    _inherit = 'quality.check.sample'

    unit_id = fields.Many2one('quality.production.unit', string='Фізичний виріб', readonly=True,
                             copy=False, ondelete='restrict', index=True)

    _sql_constraints = [('check_unit_unique', 'unique(quality_check_id, unit_id)',
                         'Фізичний виріб вже прив’язано до іншого зразка цієї перевірки.')]

    def _validate_unit_binding(self, unit_id):
        self.ensure_one()
        unit = self.env['quality.production.unit'].sudo().browse(unit_id).exists()
        check = self.quality_check_id
        if (not unit or check.quality_state != 'none' or not check.production_id.quality_unit_identity_enabled
                or unit not in check.production_id._quality_scope_units() or unit.lot_id != check.automatic_sample_lot_id
                or unit.state != 'active' or (self.unit_id and self.unit_id != unit)
                or (not self.unit_id and self._has_entered_results())):
            raise UserError(_('Етикетка не відповідає порожньому зразку поточної операції, партії або стану виробу.'))


class QualityCheckUnitIdentity(models.Model):
    _inherit = 'quality.check'

    quality_unit_identity_required = fields.Boolean(compute='_compute_unit_identity_required')

    @api.depends('production_id.quality_unit_identity_enabled', 'x_control_stage',
                 'measurement_matrix_required', 'point_id')
    def _compute_unit_identity_required(self):
        for check in self:
            # Native Shop Floor registration/instruction checks must keep their
            # own lifecycle. Only the per-piece matrix requires physical scans.
            check.quality_unit_identity_required = bool(check.production_id.quality_unit_identity_enabled
                and check.x_control_stage == 'in_process' and check.measurement_matrix_required and check.point_id)

    @api.model_create_multi
    def create(self, vals_list):
        checks = super().create(vals_list)
        if any(check.quality_unit_identity_required and check.quality_state != 'none' for check in checks):
            raise UserError(_('Нова поштучна QC починається без результату та потребує фізичного сканування.'))
        return checks

    def _ensure_unit_inspector(self):
        self.ensure_one()
        self._ensure_measurement_editable()
        if not self.env.user.has_group('quality.group_quality_user'):
            raise AccessError(_('Сканування та етикетки доступні інспектору ВТК.'))
        self._lock_measurement_checks()
        if self._unit_source_disposition_frozen():
            raise UserError(_('Фізичний розподіл цього MO вже зафіксовано. Потрібна призначена повторна перевірка.'))

    def _unit_source_disposition_frozen(self):
        return bool(self.production_id.quality_disposition_ids)

    def action_prepare_unit_labels(self):
        self._ensure_unit_inspector()
        self._prepare_automatic_measurement_samples()
        units = self.env['quality.production.unit']._for_check(self, create=True)
        return {'type': 'ir.actions.act_window', 'name': _('Етикетки фізичних виробів'),
                'res_model': 'quality.production.unit', 'view_mode': 'tree,form',
                'domain': [('id', 'in', units.ids)], 'context': {'create': False}}

    def bind_production_unit(self, code, sample_id=False, quick_pass=False):
        """Native scanner entry: bind only, or set visual Yes without final QC.

        Numeric, equipment and whole-check validation are delegated unchanged.
        An existing failed measurement/visual result is never cleared by a scan.
        """
        self._ensure_unit_inspector()
        if not isinstance(code, str) or not code.strip() or not isinstance(quick_pass, bool):
            raise ValidationError(_('Відскануйте код індивідуальної етикетки.'))
        units = self.env['quality.production.unit']._for_check(self)
        unit = units.filtered(lambda item: item.code == code.strip())
        if not unit or unit.state != 'active':
            raise UserError(_('Невідома, чужа або погашена етикетка для поточної операції.'))
        sample = self.sample_ids.filtered(lambda item: item.unit_id == unit)
        if sample_id:
            if not isinstance(sample_id, int) or isinstance(sample_id, bool):
                raise ValidationError(_('Некоректний зразок поточної перевірки.'))
            requested = self.sample_ids.filtered(lambda item: item.id == sample_id)
            if not requested or (sample and requested != sample):
                raise UserError(_('Виріб вже прив’язано до іншого зразка цієї перевірки.'))
            sample = requested
        if not sample:
            sample = self.sample_ids.filtered(lambda item: not item.unit_id and not item._has_entered_results())[:1]
        if not sample:
            raise UserError(_('Немає порожнього зразка. Перевірте кількість та вже відскановані вироби.'))
        sample._validate_unit_binding(unit.id)
        if quick_pass and (sample.has_failure or sample.initial_failures or sample.x_was_reworked):
            raise UserError(_('Quick Pass не змінює FAIL або історію доопрацювання. Виконайте призначений контроль.'))
        if not sample.unit_id:
            sample.sudo().with_context(identity_context(self.env)).write({'unit_id': unit.id})
            self.message_post(body=_('Зразок №%(number)s: відскановано виріб %(unit)s.',
                                     number=sample.sample_number, unit=unit.name), subtype_xmlid='mail.mt_note')
        if quick_pass and sample.visual_result != 'yes':
            self.update_measurement_visual_result(sample.id, 'yes')
        return {'sample_id': sample.id, 'unit_id': unit.id, 'name': unit.name,
                'result': sample.sample_result, 'complete': sample.is_complete}

    def write(self, vals):
        if vals.get('quality_state') in ('pass', 'fail'):
            for check in self.filtered(lambda item: item.quality_unit_identity_required
                                       and item.quality_state != vals['quality_state']):
                check._lock_measurement_checks()
                units = self.env['quality.production.unit']._for_check(check)
                if not units or set(check.sample_ids.unit_id.ids) != set(units.ids) or any(
                        not sample.unit_id for sample in check.sample_ids):
                    raise UserError(_('Прив’яжіть фізичну етикетку кожного виробу перед завершенням QC.'))
                # A final FAIL freezes the matrix too. Keep incomplete items
                # editable rather than leaving an unrecoverable pending unit.
                if any(not sample.is_complete for sample in check.sample_ids):
                    raise UserError(_('Завершіть усі обов’язкові поштучні перевірки перед завершенням QC.'))
        return super().write(vals)

    def get_measurement_matrix_data(self):
        result = super().get_measurement_matrix_data()
        # Readable only after the normal parent QC rights/rules were checked.
        samples = {sample.id: sample for sample in self.sample_ids.sudo()}
        for item in result['samples']:
            item['unit_name'] = samples[item['id']].unit_id.name or ''
        return result


class ProductionDispositionUnitScope(models.Model):
    _inherit = 'quality.production.disposition'

    def _quality_source_production(self):
        self.ensure_one()
        return self.production_id

    def _quality_residual_unit_scope(self, source):
        self.ensure_one()
        production = self._quality_source_production()
        bad = {key for lot in self.snapshot['plan']['lots'] for key in lot.get('bad_unit_ids', [])}
        return production.sudo()._quality_scope_units().filtered(
            lambda unit: unit.id in bad and unit._receipt_line_for(production) == source)


class ProductionResidualUnitRetirement(models.Model):
    _inherit = 'quality.production.residual.operation'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for operation in records.filtered('scrap_id'):
            production = operation.disposition_id._quality_source_production()
            if not production.quality_unit_identity_enabled:
                continue
            units = operation.disposition_id._quality_residual_unit_scope(operation.source_line_id)
            if operation.snapshot.get('d_scrap_unit_ids'):
                approved = [row for row in operation.alert_id.production_residual_approval or []
                    if row['id'] == operation.source_line_id.id]
                selected = operation.snapshot['d_scrap_unit_ids']
                if (len(approved) != 1 or selected != approved[0].get('d_scrap_unit_ids')
                        or operation.alert_id.decision_type != 'unbuild'
                        or set(selected) - set(units.ids)):
                    raise UserError(_('Списання не відповідає погодженій частині плану D.'))
                units = units.filtered(lambda unit: unit.id in selected)
            lines = operation.scrap_id.move_ids.move_line_ids.filtered(lambda line: line.quantity > 0)
            if (len(units) != operation.quantity or any(item.state != 'active'
                    or item._current_stock_line() != operation.source_line_id for item in units)
                    or operation.scrap_id.state != 'done' or len(lines) != 1
                    or lines.lot_id != units.lot_id or lines.location_id != operation.source_line_id.location_dest_id
                    or lines.product_id != production.product_id or lines.company_id != production.company_id
                    or lines.location_dest_id != operation.scrap_id.scrap_location_id
                    or lines.owner_id or lines.package_id or lines.result_package_id
                    or lines.product_uom_id._compute_quantity(lines.quantity, self.env.ref('uom.product_uom_unit'),
                                                              round=False) != len(units)):
                raise UserError(_('Списання не відповідає утриманим фізичним виробам; операцію скасовано.'))
            units.with_context(identity_context(self.env)).write({'state': 'scrapped', 'terminal_line_id': lines.id})
            from .production_unit_stock import unit_allocation_context
            lines.with_context(unit_allocation_context(self.env, quarantine=True)).write({'quality_unit_ids': [Command.set(units.ids)]})
            units.with_context(identity_context(self.env)).write({'current_line_id': lines.id})
        return records


class ProductionUnitLabelReport(models.AbstractModel):
    _name = 'report.quality_vataga.production_unit_labels'
    _description = 'Етикетки діючих фізичних виробів ВТК'

    @api.model
    def _get_report_values(self, docids, data=None):
        units = self.env['quality.production.unit'].browse(docids).exists()
        units.check_access_rights('read')
        units.check_access_rule('read')
        if not units or len(units) != len(set(docids)) or any(unit.state != 'active' for unit in units):
            raise UserError(_('Друкувати можна лише діючі фізичні ідентифікатори.'))
        return {'doc_ids': units.ids, 'doc_model': units._name, 'docs': units}
