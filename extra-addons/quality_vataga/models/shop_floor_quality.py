"""Navigation to the existing QC form; no new registration or stock workflow."""
from odoo import _, models
from odoo.exceptions import UserError


class QualityCheck(models.Model):
    _inherit = 'quality.check'

    def action_open_shop_floor_matrix(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self.production_id or self.x_control_stage != 'in_process' or not self.measurement_matrix_required:
            raise UserError(_('Показники з цеху доступні для матричної перевірки виробництва.'))
        self.production_id.check_access_rights('read')
        self.production_id.check_access_rule('read')
        view = self.env.ref('quality_vataga.quality_check_shop_floor_matrix_form')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Показники — %s', self.display_name),
            'res_model': self._name,
            'res_id': self.id,
            'views': [(view.id, 'form')],
            'view_mode': 'form',
            'target': 'new',
            'context': dict(self.env.context, form_view_initial_mode='edit'),
        }
