"""Explicit ERP-UA binding; never guess a similarly labelled Studio field."""
from odoo.tools.safe_eval import safe_eval

PROJECT_FIELD = 'project_account_id'


def project_spec(env):
    orders = env['purchase.order']
    field = orders._fields.get(PROJECT_FIELD)
    if not (field and field.type == 'many2one' and field.comodel_name == 'account.analytic.account'
            and field.store and not field.compute and not field.readonly):
        return None
    domain = field.domain(orders) if callable(field.domain) else field.domain
    if isinstance(domain, str):
        try:
            domain = safe_eval(domain, {'uid': env.uid, 'context': dict(env.context)})
        except (ValueError, NameError, TypeError):
            return None
    if not isinstance(domain, (list, tuple)) or not isinstance(field.context, dict):
        return None
    # The proven ERP-UA domain uses a custom analytic-plan flag. Do not expose
    # an unfiltered account chooser when that prerequisite is absent.
    if 'is_plan_project' not in env['account.analytic.account']._fields:
        return None
    return {'field': field, 'domain': list(domain), 'context': dict(field.context)}
