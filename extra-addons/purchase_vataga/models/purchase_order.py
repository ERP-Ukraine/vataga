from odoo import api, fields, models

from ..arrival_intent import EXPLICIT_LINE_DATES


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
    # Distinguish an intentionally cleared header from one not filled yet.
    # Existing nonempty dates need no backfill or rewrite of this flag.
    vataga_arrival_initialized = fields.Boolean(default=False, copy=False, readonly=True)

    @api.depends('order_line.date_planned')
    def _compute_date_planned(self):
        # The header is initialized from the first available line dates, then
        # becomes independent of additions, deletions and edits to the lines.
        # Keep the native initialization, including any ERP-UA inheritance.
        unfilled = self.filtered(lambda order: not order.date_planned and not order.vataga_arrival_initialized)
        if unfilled:
            super(PurchaseOrder, unfilled.with_context(
                _purchase_vataga_initial_arrival=True))._compute_date_planned()

    @api.onchange('date_planned')
    def onchange_date_planned(self):
        # A form/import may resend the current header alongside other edits.
        # Only an actual date replacement is an instruction to reschedule.
        changed = self.filtered(lambda order: (
            not order._origin or order.date_planned != order._origin.date_planned))
        result = super(PurchaseOrder, changed).onchange_date_planned() if changed else None
        for order in changed:
            # Carry initialization through successive unsaved UI onchanges,
            # including an explicit clear of a legacy header with flag=False.
            if order.date_planned or order.vataga_arrival_initialized or order._origin.date_planned:
                order.vataga_arrival_initialized = True
        return result

    def write(self, values):
        for field_name in ('date_planned', 'partner_id', 'currency_id', 'company_id', 'date_order'):
            if field_name in values:
                value = (fields.Datetime.to_datetime(values[field_name]) if field_name in ('date_order', 'date_planned')
                         else values[field_name])
                unchanged = self.filtered(lambda order: (
                    order[field_name] if field_name in ('date_order', 'date_planned') else order[field_name].id) == value)
                if unchanged:
                    actual_values = dict(values)
                    actual_values.pop(field_name)
                    result = unchanged.write(actual_values)
                    remaining = self - unchanged
                    if remaining:
                        result = remaining.write(values) and result
                    return result
        if ('date_planned' in values and (values['date_planned']
                or not self.env.context.get('_purchase_vataga_initial_arrival'))):
            values = dict(values, vataga_arrival_initialized=True)
        if set(values).intersection({'partner_id', 'currency_id', 'company_id', 'date_order'}):
            self = self.with_context(_purchase_vataga_terms_changed=True)
        explicit_line_ids = set()
        if values.get('date_planned'):
            for command in values.get('order_line', []):
                if command[0] == 1 and 'date_planned' in command[2]:
                    explicit_line_ids.add(command[1])
        intent = {'cursor': self.env.cr, 'order_ids': frozenset(self.ids),
                  'line_ids': explicit_line_ids}
        token = EXPLICIT_LINE_DATES.set(intent) if values.get('date_planned') else None
        try:
            result = super(PurchaseOrder, self).write(values)
        finally:
            if token is not None:
                EXPLICIT_LINE_DATES.reset(token)
        # Native onchange_date_planned already does this in the UI. Apply the
        # same explicit header edit through import/ORM, without propagating an
        # automatically initialized header into lines with different dates.
        if values.get('date_planned') and not self.env.context.get('_purchase_vataga_initial_arrival'):
            planned = fields.Datetime.to_datetime(values['date_planned'])
            # The client also sends an automatically initialized header with
            # its new lines. Do not overwrite dates explicitly supplied in
            # those commands (or an individual line edit in the same save).
            lines = self.order_line.filtered(lambda line: (
                not line.display_type and line.date_planned != planned
                and line.id not in explicit_line_ids))
            if lines:
                lines.write({'date_planned': planned})
        return result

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
