"""An assigned QC owns its own immutable disposition and existing C route."""
from collections import defaultdict

from markupsafe import Markup

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_assigned_inspection import assignment_context, assignment_internal
from .production_residual_plan import residual_scope
from .production_residual_stock import case_context, check_residual_stock


class AssignedInspectionDisposition(models.Model):
    _inherit = 'quality.production.disposition'

    # A native inspection transfer is not a second production receipt. Keep
    # the original MO's unique disposition and inverse relation unchanged.
    production_id = fields.Many2one(required=False)
    inspection_check_id = fields.Many2one('quality.check', readonly=True, copy=False,
        ondelete='restrict', check_company=True, string='Окремий контроль')
    company_id = fields.Many2one('res.company', related=False, compute='_compute_assignment_source', store=True)
    product_id = fields.Many2one('product.product', related=False, compute='_compute_assignment_source')

    _sql_constraints = [
        ('one_inspection_disposition', 'unique(inspection_check_id)', 'Результат окремого контролю вже зафіксовано.'),
        ('one_disposition_origin', 'check((production_id IS NOT NULL) <> (inspection_check_id IS NOT NULL))',
         'Розподіл має рівно одне виробниче або призначене джерело.'),
    ]

    @api.depends('production_id.company_id', 'production_id.product_id',
                 'inspection_check_id.production_id.company_id', 'inspection_check_id.production_id.product_id')
    def _compute_assignment_source(self):
        for disposition in self:
            production = disposition._quality_source_production()
            disposition.company_id, disposition.product_id = production.company_id, production.product_id

    def _quality_source_production(self):
        self.ensure_one()
        return self.inspection_check_id.production_id or super()._quality_source_production()

    @api.depends('production_id', 'inspection_check_id.name', 'inspection_check_id.production_id.name')
    def _compute_display_name(self):
        assigned = self.filtered('inspection_check_id')
        super(AssignedInspectionDisposition, self - assigned)._compute_display_name()
        for disposition in assigned:
            disposition.display_name = '%s — %s' % (disposition.inspection_check_id.production_id.name,
                                                     disposition.inspection_check_id.name)

    @api.model_create_multi
    def create(self, vals_list):
        if not assignment_internal(self.env):
            if any(vals.get('inspection_check_id') for vals in vals_list):
                raise AccessError(_('Призначений результат створює лише підтверджений контроль.'))
            vals_list = [dict(vals, inspection_check_id=False) for vals in vals_list]
        else:
            vals_list = [dict(vals, production_id=False) if vals.get('inspection_check_id') else vals for vals in vals_list]
        return super().create(vals_list)

    def _quality_residual_unit_scope(self, source):
        self.ensure_one()
        if not self.inspection_check_id:
            return super()._quality_residual_unit_scope(source)
        bad = {key for lot in self.snapshot['plan']['lots'] for key in lot.get('bad_unit_ids', [])}
        return self.inspection_check_id.quality_assignment_unit_ids.filtered(
            lambda unit: unit.id in bad and unit._current_stock_line() == source)


class AssignedCaseProduction(models.Model):
    _inherit = 'mrp.production'

    quality_production_case_ids = fields.One2many(domain=[('production_inspection_check_id', '=', False)])
    quality_all_production_case_ids = fields.One2many('quality.alert', 'production_case_mo_id', readonly=True,
        groups='quality.group_quality_user,quality_vataga.group_quality_production_master,quality_vataga.group_quality_production_executor')


class AssignedCaseAlert(models.Model):
    _inherit = 'quality.alert'

    production_inspection_check_id = fields.Many2one('quality.check', readonly=True, copy=False,
        check_company=True, ondelete='restrict', string='Окремий контроль')
    production_case_key = fields.Char(required=True, readonly=True, default='original', copy=False)

    _sql_constraints = [
        ('one_production_case', 'unique(production_case_mo_id, production_case_key)',
         'Сповіщення цього виробничого випадку вже існує.'),
        ('canonical_inspection_case_key', "check((production_inspection_check_id IS NULL AND production_case_key = 'original')"
         " OR (production_inspection_check_id IS NOT NULL AND production_case_key = 'inspection:' || production_inspection_check_id::text))",
         'Ключ випадку має відповідати конкретному призначеному контролю.'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            root_id = vals.get('production_inspection_check_id')
            if root_id and not assignment_internal(self.env):
                raise AccessError(_('Випадок окремого контролю створюється лише з підтвердженого FAIL.'))
            prepared.append(dict(vals, production_inspection_check_id=root_id if assignment_internal(self.env) else False,
                                 production_case_key='inspection:%s' % root_id if root_id else 'original'))
        return super().create(prepared)

    def write(self, vals):
        if {'production_inspection_check_id', 'production_case_key'} & vals.keys():
            raise AccessError(_('Призначення та ключ канонічного випадку незмінні.'))
        return super().write(vals)

    def _is_canonical_production_case(self, production):
        self.ensure_one()
        root = self.sudo().production_inspection_check_id
        if not root:
            return super()._is_canonical_production_case(production)
        root._assignment_validate()
        return (root.production_id == production and root.quality_assignment_alert_id == self
                and self.production_case_mo_id == production
                and self.production_case_key == 'inspection:%s' % root.id)

    @api.depends('production_case_mo_id.quality_disposition_ids.remaining_qty',
                 'production_case_mo_id.quality_disposition_ids.released_qty',
                 'production_case_mo_id.move_finished_ids.state', 'production_case_mo_id.move_finished_ids.quantity',
                 'production_residual_operation_ids.quantity', 'stage_id', 'is_approved', 'production_d_requested_at',
                 'production_route', 'production_current_decision_id',
                 'production_inspection_check_id.quality_assignment_disposition_id.remaining_qty',
                 'production_inspection_check_id.quality_assignment_disposition_id.released_qty',
                 'production_inspection_check_id.quality_assignment_disposition_id.disposed_qty')
    def _compute_case_status(self):
        super()._compute_case_status()
        for case in self.filtered('production_inspection_check_id'):
            root = case.production_inspection_check_id
            disposition = root.quality_assignment_disposition_id
            case.production_disposition_id = disposition
            case.production_case_produced_qty = root._assignment_quantity()
            case.production_case_released_qty = disposition.released_qty
            case.production_case_disposed_qty = disposition.disposed_qty
            case.production_case_held_qty = (disposition.remaining_qty if disposition
                                             else root._assignment_quantity())

    def _production_residual_scope(self, *, lock=False):
        self.ensure_one()
        root = self.sudo().production_inspection_check_id
        if not root:
            return super()._production_residual_scope(lock=lock)
        if self.production_residual_operation_ids:
            raise UserError(_('Залишок уже оброблено.'))
        disposition = root.quality_assignment_disposition_id
        checks = root._assignment_validate()
        if not disposition or root.quality_assignment_state != 'processed':
            raise UserError(_('Розподіл окремого контролю не підтверджено. Перевірте обов’язкові QC та фактичні складські докази.'))
        moves, lines, sources = root._assignment_sources()
        releases = moves.quality_release_move_ids
        if (disposition.inspection_check_id != root or disposition.production_id
                or set(disposition.check_ids.ids) != set(checks.ids)
                or set(disposition.source_move_ids.ids) != set(moves.ids)
                or set(disposition.release_move_ids.ids) != set(releases.ids)
                or any(move.state not in ('draft', 'done') for move in releases)):
            raise UserError(_('Призначений результат або його складські джерела змінилися.'))
        released = defaultdict(float)
        for move in releases.filtered(lambda item: item.state == 'done'):
            source = lines.filtered(lambda line: line.move_id == move.quality_held_move_id)
            if len(source) != 1:
                raise UserError(_('Випуск має неоднозначне джерело ізоляції.'))
            for line in move.move_line_ids.filtered(lambda item: item.quantity > 0):
                if (line.product_id != root.product_id or line.company_id != root.company_id
                        or line.lot_id != root.lot_id or line.location_id != source.location_dest_id
                        or line.owner_id or line.package_id or line.result_package_id):
                    raise UserError(_('Випуск підмінює джерело призначеного контролю.'))
                released[source.id] += line.product_uom_id._compute_quantity(
                    line.quantity, self.env.ref('uom.product_uom_unit'), round=False)
        try:
            repair = root.quality_c_repair_id
            # _assignment_sources verifies the posted repair self-move. The
            # exact physical quarantine balance is checked below before use.
            single_repair = bool(
                repair.quality_native_alert_id and not repair.quality_c_unit_id
                and repair.quality_native_alert_id.production_case_mo_id == root.production_id
                and not root.production_id.quality_unit_identity_enabled
                and not root.quality_assignment_unit_ids and not lines.quality_unit_ids
                and repair.product_qty == 1 and not releases.filtered(lambda move: move.state == 'done')
            )
            scopes = residual_scope(disposition.snapshot, sources, released, root.product_id.tracking,
                                    single_repair=single_repair)
        except (ValueError, KeyError, TypeError) as error:
            raise UserError(_('Залишок окремого контролю не має повного фізичного доказу: %s', str(error))) from error
        check_residual_stock(self.env, scopes, lock=lock)
        return scopes


class AssignedCaseCheck(models.Model):
    _inherit = 'quality.check'

    def _assignment_ensure_alert(self):
        self.ensure_one()
        checks = self._assignment_checks()
        failures = checks.filtered(lambda check: check.quality_state == 'fail')
        if not failures:
            return self.env['quality.alert']
        alert = self.quality_assignment_alert_id
        evidence = dict(alert.production_case_evidence or {}) if alert else {}
        additions = []
        for check in failures:
            if str(check.id) in evidence:
                continue
            description = check._get_technical_board_failure_description()
            evidence[str(check.id)] = {'check_id': check.id, 'point_id': check.point_id.id,
                'state': check.quality_state, 'lot_id': check.lot_id.id, 'registered_pieces': check.automatic_sample_count,
                'samples': [{'id': row.id, 'number': row.sample_number, 'unit_id': row.unit_id.id,
                    'result': row.sample_result, 'complete': row.is_complete, 'current': row._measurement_snapshot(),
                    'initial_failures': row.initial_failures} for row in check.sample_ids], 'description': str(description)}
            additions.append(Markup('<p>%s</p>') % check.name + Markup(description))
        context = dict(case_context(self.env), **assignment_context(self.env))
        if not alert:
            first = failures[:1]
            model = self.env['quality.alert'].with_context(context)
            values = {
                'name': _('Брак окремого контролю: %(mo)s / %(qc)s', mo=self.production_id.name, qc=self.name),
                'production_case_mo_id': self.production_id.id, 'production_inspection_check_id': self.id,
                'production_case_check_ids': [Command.set(checks.ids)], 'production_case_evidence': evidence,
                'company_id': self.company_id.id, 'product_id': self.product_id.id, 'lot_id': self.lot_id.id,
                'team_id': first.team_id.id, 'check_id': first.id,
                'description': Markup('<p>%s</p>') % self.quality_assignment_reason + Markup('').join(additions)}
            if 'product_tmpl_id' in model._fields:
                values['product_tmpl_id'] = self.product_id.product_tmpl_id.id
            alert = model.create(values)
            self.with_context(context).write({'quality_assignment_alert_id': alert.id})
            self.production_id.invalidate_recordset(['quality_production_case_ids'])
        elif additions:
            alert.with_context(context).write({'production_case_evidence': evidence,
                'description': Markup(alert.description or '') + Markup('').join(additions)})
        return alert

    def _assignment_verify_residual(self, source, scope):
        self.ensure_one()
        disposition = self.quality_assignment_disposition_id
        _moves, lines, sources = self._assignment_sources()
        bad = {key for lot in (disposition.snapshot or {}).get('plan', {}).get('lots', [])
               for key in lot.get('bad_unit_ids', [])}
        expected = sorted(set(source.quality_unit_ids.ids) & bad)
        actual = next((line for line in sources if line['id'] == source.id), {})
        if (not disposition or source not in lines or not expected or not actual.get('unit_stock_proven')
                or actual.get('held_unit_ids') != expected or scope.get('held_unit_ids') != expected
                or scope['quantity'] != len(expected)):
            raise UserError(_('Немає актуального фізичного доказу браку цього призначення.'))
        return True

    def do_alert(self):
        self.ensure_one()
        if not self.quality_assignment_root_id:
            return super().do_alert()
        self.check_access_rights('read')
        self.check_access_rule('read')
        alert = self.quality_assignment_root_id.quality_assignment_alert_id
        if not alert:
            raise UserError(_('Канонічне сповіщення буде створено після підтвердженого FAIL.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'quality.alert', 'res_id': alert.id, 'view_mode': 'form'}
