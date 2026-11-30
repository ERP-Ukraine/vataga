import re

from odoo import models


SECRET_FIELD = re.compile(r'password|passwd|token|secret|api_?key|private_?key|credential', re.I)


def contains_audit_wrapper(method):
    """Inspect live wrappers, rather than auditlog's stale class marker (#3702)."""
    seen = set()
    while method and id(method) not in seen:
        seen.add(id(method))
        function = getattr(method, '__func__', method)
        if function.__module__ == 'odoo.addons.auditlog.models.rule':
            return True
        method = getattr(function, 'origin', None)
    return False


class AuditlogRule(models.Model):
    _inherit = 'auditlog.rule'

    def _patch_methods(self):
        for rule in self:
            model_name = rule.model_id.model or rule.model_model
            if rule.state != 'subscribed' or model_name not in self.env.registry:
                continue
            model_class = self.env.registry[model_name]
            for method in ('create', 'read', 'write', 'unlink'):
                marker = 'auditlog_ruled_' + method
                if marker in model_class.__dict__ and not contains_audit_wrapper(getattr(model_class, method)):
                    delattr(model_class, marker)
        return super()._patch_methods()

    def get_auditlog_fields(self, model):
        return [name for name in super().get_auditlog_fields(model)
                if not SECRET_FIELD.search(name) and model._fields[name].type != 'binary']

    def _get_field(self, model_id, field_name):
        # Also protect fast log mode, which uses the incoming vals directly.
        if SECRET_FIELD.search(field_name):
            return False
        result = super()._get_field(model_id, field_name)
        return False if result and result['ttype'] == 'binary' else result
