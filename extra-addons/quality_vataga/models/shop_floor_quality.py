"""Navigation to the existing QC form; no new registration or stock workflow."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class QualityCheck(models.Model):
    _inherit = 'quality.check'

    quality_shop_floor_label = fields.Char(compute='_compute_shop_floor_label', compute_sudo=True, string='Призначення перевірки')

    @api.depends('x_control_stage', 'name', 'point_id.name', 'quality_recheck_of_id', 'quality_c_repair_id.name', 'quality_c_repair_id.move_ids')
    def _compute_shop_floor_label(self):
        for check in self:
            repair = check.quality_c_repair_id
            purpose = (_('Повторний контроль після ремонту') if repair.move_ids else _('Повторний контроль після доопрацювання')) if repair else (
                _('Повторний контроль') if check.quality_recheck_of_id else _('Первинний контроль'))
            if check.x_control_stage == 'final':
                purpose = _('Повторний фінальний контроль') if check.quality_recheck_of_id else _('Фінальний контроль')
            check.quality_shop_floor_label = '%s · %s%s' % (purpose, check.name or check.id,
                (' · ' + repair.name) if repair else (' · ' + check.point_id.name) if check.point_id.name else '')

    def action_open_shop_floor_matrix(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self.production_id or self.x_control_stage not in ('in_process', 'final') or not self.measurement_matrix_required:
            raise UserError(_('Показники з цеху доступні для матричної перевірки виробництва.'))
        self.production_id.check_access_rights('read')
        self.production_id.check_access_rule('read')
        completed = self.quality_state != 'none'
        view = self.env.ref('quality_vataga.quality_check_shop_floor_matrix_readonly_form' if completed
                            else 'quality_vataga.quality_check_shop_floor_matrix_form')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Показники — %s', self.display_name),
            'res_model': self._name,
            'res_id': self.id,
            'views': [(view.id, 'form')],
            'view_mode': 'form',
            'target': 'new',
            'context': dict(self.env.context, form_view_initial_mode='view' if completed else 'edit'),
        }
