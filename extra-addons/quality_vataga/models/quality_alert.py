from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


APPROVAL_GROUP = 'quality_vataga.group_quality_board_approval'
AUDIT_FIELDS = frozenset({'is_approved', 'approved_by_id', 'approved_at'})
QUARANTINE_AUDIT_FIELDS = frozenset({
    'quality_failure_snapshot', 'board_receipt_id', 'board_lot_id', 'board_quantity',
    'board_executed_at', 'board_transfer_id', 'board_scrap_id', 'board_unbuild_id',
})
BOARD_STAGE_XMLIDS = (
    'quality_vataga.quality_alert_stage_board_analysis',
    'quality_vataga.quality_alert_stage_board_approval',
    'quality_vataga.quality_alert_stage_board_execution',
)


class QualityAlert(models.Model):
    _inherit = 'quality.alert'

    stage_id = fields.Many2one(
        default=lambda self: self.env.ref(BOARD_STAGE_XMLIDS[0]),
        domain=lambda self: [('id', 'in', self._board_stages().ids)],
        group_expand='_expand_board_stages',
    )

    @api.model
    def _board_stages(self):
        return self.env['quality.alert.stage'].browse([
            self.env.ref(xmlid).id for xmlid in BOARD_STAGE_XMLIDS
        ])

    @api.model
    def _expand_board_stages(self, stages, domain, order):
        return self.env['quality.alert.stage'].search(
            [('id', 'in', self._board_stages().ids)], order=order,
        )

    def _read_group_fill_results(self, domain, groupby, annoted_aggregates,
                                 read_group_result, read_group_order=None):
        result = super()._read_group_fill_results(
            domain, groupby, annoted_aggregates, read_group_result, read_group_order,
        )
        if groupby == 'stage_id':
            # Odoo appends populated legacy groups even when group_expand
            # excludes them. Keep historical cards untouched, but hide those
            # columns in this workflow (cards remain accessible in list views).
            board_ids = set(self._board_stages().ids)
            result = [row for row in result
                      if row[groupby] and row[groupby].id in board_ids]
        return result

    decision_type = fields.Selection([
        ('accept_as_is', 'Прийняти як є'),
        ('full_control', 'Суцільний контроль'),
        ('return_supplier', 'Повернути постачальнику'),
        ('scrap', 'Брак'),
        ('unbuild', 'Розбирання'),
    ], string='Рішення Технічної ради', tracking=True, copy=False)
    approval_user_id = fields.Many2one(
        'res.users', string='Затверджуючий', tracking=True, copy=False,
        domain=lambda self: [('groups_id', 'in', self.env.ref(APPROVAL_GROUP).ids)],
    )
    is_approved = fields.Boolean(string='Затверджено', readonly=True, copy=False)
    approved_by_id = fields.Many2one(
        'res.users', string='Затвердив', readonly=True, copy=False,
    )
    approved_at = fields.Datetime(string='Дата затвердження', readonly=True, copy=False)
    is_board_approval_stage = fields.Boolean(compute='_compute_board_approval_stage')
    is_board_analysis_stage = fields.Boolean(compute='_compute_board_approval_stage')
    full_control_line_ids = fields.One2many(
        'quality.alert.full.control.line', 'alert_id', string='Суцільний контроль',
        copy=False,
    )
    full_control_checked_qty = fields.Float(
        string='Всього перевірено', compute='_compute_full_control_totals',
        digits='Product Unit of Measure',
    )
    full_control_good_qty = fields.Float(
        string='Всього придатних', compute='_compute_full_control_totals',
        digits='Product Unit of Measure',
    )
    full_control_bad_qty = fields.Float(
        string='Всього браку', compute='_compute_full_control_totals',
        digits='Product Unit of Measure',
    )

    @api.depends('stage_id')
    def _compute_board_approval_stage(self):
        stage = self.env.ref('quality_vataga.quality_alert_stage_board_approval')
        analysis = self.env.ref('quality_vataga.quality_alert_stage_board_analysis')
        for alert in self:
            alert.is_board_approval_stage = bool(stage and alert.stage_id == stage)
            alert.is_board_analysis_stage = alert.stage_id == analysis

    @api.depends('full_control_line_ids.checked_qty', 'full_control_line_ids.good_qty',
                 'full_control_line_ids.bad_qty')
    def _compute_full_control_totals(self):
        for alert in self:
            alert.full_control_checked_qty = sum(alert.full_control_line_ids.mapped('checked_qty'))
            alert.full_control_good_qty = sum(alert.full_control_line_ids.mapped('good_qty'))
            alert.full_control_bad_qty = sum(alert.full_control_line_ids.mapped('bad_qty'))

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        execution = self.env.ref('quality_vataga.quality_alert_stage_board_execution', False)
        approval = self.env.ref('quality_vataga.quality_alert_stage_board_approval', False)
        missing = [name for name in ('stage_id', 'check_id', 'description', 'product_id', 'company_id',
                                    'lot_id', 'workcenter_id', 'team_id', 'production_id',
                                    'workorder_id', 'picking_id', 'product_tmpl_id') if name in self._fields
                   if any(name not in vals for vals in vals_list)]
        defaults = self.default_get(missing) if missing else {}
        for vals in vals_list:
            if any(vals.get(name) for name in AUDIT_FIELDS | QUARANTINE_AUDIT_FIELDS):
                raise AccessError(_('Затвердження можливе лише кнопкою «Затвердити рішення».'))
            values = dict(vals, is_approved=False, approved_by_id=False, approved_at=False)
            values.update(dict.fromkeys(QUARANTINE_AUDIT_FIELDS, False))
            stage_id = values.get('stage_id', defaults.get('stage_id'))
            if stage_id and stage_id in (execution.id if execution else False,
                                         approval.id if approval else False):
                raise UserError(_('Створіть сповіщення на стадії «Аналіз та обговорення».'))
            check_id = values.get('check_id', defaults.get('check_id'))
            if check_id:
                check = self.env['quality.check'].browse(check_id)
                values = self._quality_complete_production_source(values, defaults, check)
                if check.quality_state == 'fail':
                    failures = check._get_technical_board_failure_description()
                    values['quality_failure_snapshot'] = failures or False
                    description = values.get('description', defaults.get('description')) or ''
                    if failures and str(failures) not in description:
                        # Prepare before creation: create permission must not
                        # implicitly require write permission on the new alert.
                        values['description'] = Markup(description) + failures
            prepared.append(values)
        return super().create(prepared)

    @api.model
    def _quality_complete_production_source(self, values, defaults, check):
        """Fill missing evidence links, without rewriting existing alerts or chosen sources."""
        production = check.production_id
        if not production or check.x_control_stage != 'in_process':
            return values
        product = check.product_id or production.product_id
        if (product != production.product_id or check.company_id != production.company_id
                or values.get('product_id', defaults.get('product_id', product.id)) not in (False, product.id)
                or values.get('product_tmpl_id', defaults.get('product_tmpl_id', product.product_tmpl_id.id)) not in (False, product.product_tmpl_id.id)
                or values.get('company_id', defaults.get('company_id', check.company_id.id)) not in (False, check.company_id.id)):
            return values
        workorder = check.workorder_id.filtered(lambda wo: wo.production_id == production)
        # A work centre is evidence of the actual operation, never the first MO operation.
        if not workorder and 'operation_id' in check.point_id._fields:
            operation = check.point_id.operation_id
            workorder = production.workorder_ids.filtered(lambda wo: operation and wo.operation_id == operation)
        lot = check.automatic_sample_lot_id or check.lot_id
        source = {'product_id': product.id, 'company_id': check.company_id.id,
                  'team_id': check.team_id.id, 'production_id': production.id}
        if check.picking_id and check.picking_id.company_id == production.company_id:
            source['picking_id'] = check.picking_id.id
        if lot and lot.product_id == product and lot.company_id == production.company_id:
            source['lot_id'] = lot.id
        if len(workorder) == 1:
            source['workcenter_id'] = workorder.workcenter_id.id
            source['workorder_id'] = workorder.id
        if 'product_tmpl_id' in self._fields:
            source['product_tmpl_id'] = product.product_tmpl_id.id
        for name, value in source.items():
            if name in self._fields and value and not values.get(name, defaults.get(name)):
                values[name] = value
        return values

    @api.ondelete(at_uninstall=False)
    def _keep_failed_production_alert(self):
        if any(alert.check_id.production_id and alert.check_id.x_control_stage == 'in_process'
               and (alert.quality_failure_snapshot or alert.check_id.quality_state == 'fail') for alert in self):
            raise UserError(_('Сповіщення про виробничу невідповідність зберігається в реєстрі незалежно від рішення щодо виробу.'))

    def _lock_board_records(self):
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.flush_recordset()
        if self.ids:
            self.env.cr.execute(
                'SELECT id FROM quality_alert WHERE id IN %s ORDER BY id FOR UPDATE',
                [tuple(self.ids)],
            )
            self.invalidate_recordset()

    def write(self, vals):
        if (AUDIT_FIELDS | QUARANTINE_AUDIT_FIELDS).intersection(vals):
            raise AccessError(_('Поля затвердження не можна змінювати вручну.'))
        scope_fields = {'check_id', 'product_id', 'company_id', 'decision_reason'}
        if ({'decision_type', 'approval_user_id', 'stage_id'} | scope_fields).intersection(vals):
            self._lock_board_records()
            if 'stage_id' in vals and any(
                alert.stage_id.id != vals['stage_id'] for alert in self
            ):
                raise UserError(_(
                    'Стадію можна змінити лише діями «Передати на затвердження» '
                    'та «Затвердити рішення».',
                ))
            for alert in self:
                if (
                    alert.is_board_approval_stage and alert._is_quarantine_board_case()
                    and (scope_fields | {'decision_type', 'approval_user_id'}) & vals.keys()
                ):
                    raise UserError(_('Передане на затвердження карантинне рішення вже не можна змінювати.'))
                if alert.quality_failure_snapshot and 'check_id' in vals and vals['check_id'] != alert.check_id.id:
                    raise UserError(_('Сповіщення з невідповідностями зберігає посилання на початкову перевірку.'))
                if alert.is_approved and scope_fields & vals.keys():
                    raise UserError(_('Обсяг та підставу затвердженого рішення не можна змінювати.'))
                if alert.is_approved and (
                    ('decision_type' in vals and vals['decision_type'] != alert.decision_type)
                    or ('approval_user_id' in vals and vals['approval_user_id'] != alert.approval_user_id.id)
                ):
                    raise UserError(_('Затверджене рішення та затверджуючого не можна змінювати.'))
        result = super().write(vals)
        if {'check_id', 'decision_type', 'full_control_line_ids'} & vals.keys():
            self._validate_quarantine_full_control()
        return result

    def action_send_for_board_approval(self):
        self.ensure_one()
        self._lock_board_records()
        if self.is_approved or self.stage_id != self.env.ref(BOARD_STAGE_XMLIDS[0]):
            raise UserError(_('Передати на затвердження можна лише зі стадії «Аналіз та обговорення».'))
        if not self.decision_type:
            raise UserError(_('Оберіть рішення Технічної ради.'))
        if not self.approval_user_id:
            raise UserError(_('Оберіть користувача, який має затвердити рішення.'))
        if self._is_quarantine_board_case():
            if not self.approval_user_id.has_group(APPROVAL_GROUP):
                raise AccessError(_('Призначений користувач не має прав затверджувати рішення.'))
            self._prepare_board_quarantine_approval()
        # Bypass our public stage guard only; the ORM still enforces access.
        super(QualityAlert, self).write({
            'stage_id': self.env.ref(BOARD_STAGE_XMLIDS[1]).id,
        })
        return True

    def action_approve_technical_board(self):
        self.ensure_one()
        if not self.env.user.has_group(APPROVAL_GROUP):
            raise AccessError(_('У вас немає прав для затвердження рішення Технічної ради.'))
        self._lock_board_records()
        if not self.approval_user_id:
            raise UserError(_('Оберіть затверджуючого рішення Технічної ради.'))
        if self.approval_user_id != self.env.user:
            raise AccessError(_('Затвердити рішення може лише призначений затверджуючий.'))
        if self.is_approved:
            return True
        if not self.decision_type:
            raise UserError(_('Оберіть рішення Технічної ради.'))
        if self.stage_id != self.env.ref('quality_vataga.quality_alert_stage_board_approval'):
            raise UserError(_('Рішення можна затвердити лише на стадії «На затвердженні».'))
        execution = self.env.ref('quality_vataga.quality_alert_stage_board_execution')
        scope = self._prepare_board_quarantine_approval()
        # Bypass only our public write guard, never ACLs or record rules.
        super(QualityAlert, self).write({
            'is_approved': True,
            'approved_by_id': self.env.uid,
            'approved_at': fields.Datetime.now(),
            'stage_id': execution.id,
            **scope,
        })
        self.message_post(body=_(
            'Рішення Технічної ради затверджено користувачем %(user)s.',
            user=self.env.user.display_name,
        ))
        return True

    def _record_board_quarantine_execution(self, values):
        self.ensure_one()
        return super(QualityAlert, self).write(dict(values, board_executed_at=fields.Datetime.now()))
