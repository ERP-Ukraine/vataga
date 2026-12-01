"""Standard Odoo barcode handler; no additional scanner implementation."""
from odoo import _, fields, models
from odoo.exceptions import UserError


class ProductionUnitScan(models.TransientModel):
    _name = 'quality.production.unit.scan'
    _inherit = 'barcodes.barcode_events_mixin'
    _description = 'Сканування фізичного виробу ВТК'

    check_id = fields.Many2one('quality.check', string='Поточна перевірка', required=True)
    code = fields.Char(string='Код етикетки')
    quick_pass = fields.Boolean(string='Quick Pass: візуально придатний', default=True)
    last_result = fields.Char(string='Останній результат', readonly=True)

    def _scan(self, code):
        self.ensure_one()
        result = self.check_id.bind_production_unit(code, quick_pass=self.quick_pass)
        self.code = False
        self.last_result = _('%(unit)s — %(result)s. Обов’язкові вимірювання заповнюються в матриці.',
                             unit=result['name'], result=result['result'])

    def on_barcode_scanned(self, barcode):
        self._scan(barcode)

    def action_scan(self):
        self._scan(self.code)
        return {'type': 'ir.actions.act_window', 'name': _('Сканування виробів поточної операції'),
                'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}


class QualityCheckScanner(models.Model):
    _inherit = 'quality.check'

    def action_scan_production_unit(self):
        self._ensure_unit_inspector()
        if not self.env['quality.production.unit']._for_check(self):
            raise UserError(_('Спочатку створіть та нанесіть індивідуальні етикетки виробів.'))
        wizard = self.env['quality.production.unit.scan'].create({'check_id': self.id})
        return {'type': 'ir.actions.act_window', 'name': _('Сканування виробів поточної операції'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}
