from odoo import api, fields, models


class DemandAllocationMixin(models.AbstractModel):
    _name = 'demand.allocation.mixin'
    _description = 'Contract allocation for demand report quantities'

    def _get_demand_contract_shares(self):
        self.ensure_one()
        distribution = self.analytic_distribution or {}
        if distribution:
            # Keys can combine accounts from independent analytic plans.
            # A contract appearing in several keys receives their summed share.
            shares = {}
            for key, percentage in distribution.items():
                for account_id in set(str(key).split(',')):
                    account_id = account_id.strip()
                    if account_id.isdigit():
                        identifier = int(account_id)
                        shares[identifier] = shares.get(identifier, 0) + percentage / 100
            return shares
        contract = self.seller_contract_id
        parent = self.move_id if self._name == 'account.move.line' else self.order_id
        if not contract and 'seller_contract_id' in parent._fields:
            contract = parent.seller_contract_id
        return {contract.id: 1.0} if contract else {}

    def _get_demand_contract_share(self, contract):
        self.ensure_one()
        return self._get_demand_contract_shares().get(contract.id, 0.0)

    def _compute_demand_contract_ids(self):
        Account = self.env['account.analytic.account']
        shares_by_line = {line.id: line._get_demand_contract_shares() for line in self}
        # One existence query per ORM batch, rather than one per accounting line.
        valid_ids = set(Account.browse({
            account_id for shares in shares_by_line.values()
            for account_id, share in shares.items() if share
        }).exists().ids)
        for line in self:
            shares = shares_by_line[line.id]
            line.demand_contract_ids = Account.browse([
                account_id for account_id, share in shares.items() if share and account_id in valid_ids
            ])


class AccountMoveLine(models.Model):
    _name = 'account.move.line'
    _inherit = ['account.move.line', 'demand.allocation.mixin']

    demand_contract_ids = fields.Many2many(
        'account.analytic.account', 'demand_invoice_contract_rel',
        'line_id', 'contract_id', compute='_compute_demand_contract_ids', store=True,
    )

    @api.depends('analytic_distribution', 'seller_contract_id', 'move_id.seller_contract_id')
    def _compute_demand_contract_ids(self):
        super()._compute_demand_contract_ids()


class AccountAnalyticAccount(models.Model):
    _inherit = 'account.analytic.account'

    demand_move_line_ids = fields.Many2many(
        'account.move.line', 'demand_invoice_contract_rel', 'contract_id', 'line_id',
    )
