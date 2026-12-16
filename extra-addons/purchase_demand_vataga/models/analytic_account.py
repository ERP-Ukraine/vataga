from odoo import fields, models


class AccountAnalyticAccount(models.Model):
    _inherit = 'account.analytic.account'

    seller_purchase_line_ids = fields.One2many('purchase.order.line', 'seller_contract_id')

    demand_purchase_line_ids = fields.Many2many(
        'purchase.order.line', 'demand_purchase_contract_rel', 'contract_id', 'line_id',
    )
