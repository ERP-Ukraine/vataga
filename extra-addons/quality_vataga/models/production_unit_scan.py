"""Standard Odoo barcode handler; no additional scanner implementation."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProductionUnitScan(models.TransientModel):
    _name = 'quality.production.unit.scan'
    _inherit = 'barcodes.barcode_events_mixin'
    _description = 'Сканування фізичного виробу ВТК'

    check_id = fields.Many2one('quality.check', string='Поточна перевірка')
    move_id = fields.Many2one('stock.move', string='Складський рух')
    output_unit_id = fields.Many2one('quality.production.unit', string='Новий виріб')
    operation = fields.Selection([('reserve', 'Зарезервувати'), ('pick', 'Відібрати для проведення'),
                                  ('unreserve', 'Зняти резерв')], default='pick', required=True, string='Дія підбору')
    code = fields.Char(string='Код етикетки')
    quick_pass = fields.Boolean(string='Quick Pass: візуально придатний', default=True)
    last_result = fields.Char(string='Останній результат', readonly=True)
    scan_progress = fields.Char(string='Ідентифікація виробів', compute='_compute_scan_progress')
    scanned_count = fields.Integer(compute='_compute_scan_progress')
    scan_total = fields.Integer(compute='_compute_scan_progress')

    @api.depends('check_id', 'check_id.automatic_sample_count', 'check_id.sample_ids.unit_id')
    def _compute_scan_progress(self):
        for wizard in self:
            # _for_check also serializes allocation by touching MO and lot.
            # Presentation must only read bindings already validated by scan.
            scanned = wizard.check_id.sample_ids.unit_id
            total = wizard.check_id.automatic_sample_count if wizard.check_id else 0
            wizard.scanned_count = len(scanned)
            wizard.scan_total = total
            wizard.scan_progress = (_('Усі вироби відскановано (%s). Контроль якості підтверджується окремо.', total)
                if total and len(scanned) == total else _('Відскановано %(count)s з %(total)s виробів', count=len(scanned), total=total)) if wizard.check_id else False

    def action_finish_scanning(self):
        self.ensure_one()
        # Closing identification is deliberately not do_pass / Quick Pass.
        return {'type': 'ir.actions.act_window_close'}

    def _scan(self, code):
        self.ensure_one()
        if sum(bool(scope) for scope in (self.check_id, self.move_id, self.output_unit_id)) != 1:
            raise UserError(_('Сканування повинно мати одне поточне призначення.'))
        if self.move_id:
            result = self.move_id.select_physical_unit(code, operation=self.operation)
        elif self.output_unit_id:
            result = self.output_unit_id.bind_consumed_parent(code)
        else:
            result = self.check_id.bind_production_unit(code, quick_pass=self.quick_pass)
        self.code = False
        self.last_result = _('%(unit)s — %(result)s', unit=result['name'], result=result['result'])
        if self.check_id:
            self.last_result += _('. Обов’язкові вимірювання заповнюються в матриці.')

    def on_barcode_scanned(self, barcode):
        self._scan(barcode)

    def action_scan(self):
        self._scan(self.code)
        title = (_('Ідентифікований підбір виробів') if self.move_id else
                 _('Фактично використані деталі') if self.output_unit_id else _('Сканування виробів поточної операції'))
        return {'type': 'ir.actions.act_window', 'name': title,
                'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}


class QualityCheckScanner(models.Model):
    _inherit = 'quality.check'

    def action_scan_production_unit(self):
        self._ensure_unit_inspector()
        # Prepare the same automatic matrix as the Indicators tab. Opening
        # the scanner must not depend on which tab the inspector visited first.
        message = self._prepare_automatic_measurement_samples()
        if message:
            raise UserError(message)
        if not self.env['quality.production.unit']._for_check(self):
            raise UserError(_('Спочатку створіть та нанесіть індивідуальні етикетки виробів.'))
        wizard = self.env['quality.production.unit.scan'].create({'check_id': self.id})
        return {'type': 'ir.actions.act_window', 'name': _('Сканування виробів поточної операції'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}
