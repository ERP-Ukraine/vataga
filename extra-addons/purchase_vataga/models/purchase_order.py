from odoo import api, fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    project_account_id = fields.Many2one(
        'account.analytic.account', domain="[('is_plan_project', '=', True)]"
    )
    budget_account_id = fields.Many2one(
        'account.analytic.account', domain="[('is_plan_budget', '=', True)]"
    )
    cash_flow_item_account_id = fields.Many2one(
        'account.analytic.account', domain="[('is_plan_cash_flow_item', '=', True)]"
    )
    seller_contract_id = fields.Many2one(
        'account.analytic.account', domain="[('is_plan_seller_contract', '=', True)]"
    )

    def write(self, values):
        for field_name in ('partner_id', 'currency_id', 'company_id', 'date_order'):
            if field_name in values:
                value = (fields.Datetime.to_datetime(values[field_name]) if field_name == 'date_order'
                         else values[field_name])
                unchanged = self.filtered(lambda order: (
                    order[field_name] if field_name == 'date_order' else order[field_name].id) == value)
                if unchanged:
                    actual_values = dict(values)
                    actual_values.pop(field_name)
                    result = unchanged.write(actual_values)
                    remaining = self - unchanged
                    if remaining:
                        result = remaining.write(values) and result
                    return result
        if set(values).intersection({'partner_id', 'currency_id', 'company_id', 'date_order'}):
            self = self.with_context(_purchase_vataga_terms_changed=True)
        return super(PurchaseOrder, self).write(values)

    def _prepare_invoice(self):
        self.ensure_one()
        vals = super()._prepare_invoice()
        self = self.sudo()
        if self.project_account_id:
            vals['project_account_id'] = self.project_account_id.id
        if self.budget_account_id:
            vals['budget_account_id'] = self.budget_account_id.id
        if self.cash_flow_item_account_id:
            vals['cash_flow_item_account_id'] = self.cash_flow_item_account_id.id
        if self.seller_contract_id:
            vals['seller_contract_id'] = self.seller_contract_id.id

        return vals
