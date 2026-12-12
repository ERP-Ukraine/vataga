from odoo import _, models
from odoo.exceptions import UserError


class CompleteMeasurementMatrix(models.Model):
    _inherit = 'quality.check'

    def action_complete_measurement_matrix(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        self._lock_measurement_checks()
        if self.quality_state in ('pass', 'fail'):
            return True
        self._ensure_measurement_editable()
        if (not self.measurement_matrix_required or not self.sample_ids
                or not self.measurement_matrix_complete or not self.equipment_selection_complete):
            raise UserError(_('Заповніть усі зразки, показники та необхідне обладнання перед завершенням контролю.'))
        self._validate_measurement_sample_structure()
        # Native completion remains authoritative, including assignment, MRB,
        # equipment, recheck and quarantine guards in the existing overrides.
        return self.do_fail() if self.measurement_matrix_has_failure else self.do_pass()
