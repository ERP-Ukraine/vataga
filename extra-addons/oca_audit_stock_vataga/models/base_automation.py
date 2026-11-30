from odoo import models


class BaseAutomation(models.Model):
    _inherit = 'base.automation'

    def _register_hook(self):
        result = super()._register_hook()
        # Core's _unregister_hook deletes CRUD patches for ALL registry models.
        # Reapply audit AFTER automation has rebuilt its own wrappers. No extra
        # registry notification: the caller already handles signaling workers.
        self.env['auditlog.rule']._register_hook()
        return result
