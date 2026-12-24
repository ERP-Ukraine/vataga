from odoo import api, fields, models

from ..arrival_intent import EXPLICIT_LINE_DATES


# These four fields share one native compute method.  Keeping a quantity
# dependency on any one of them would still recompute the price and date.
_PURCHASE_TERMS_DEPENDS = (
    'product_id', 'product_uom', 'company_id',
    'order_id.partner_id', 'order_id.currency_id',
)


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # Reuse the native supplier/currency/UoM calculation, but do not trigger it
    # for quantity-only edits.  Explicit field dependencies take precedence
    # over the compute method's @api.depends in Odoo 17, including ORM/import.
    # No new stored fields or backfill of historical orders is required.
    price_unit = fields.Float(depends=_PURCHASE_TERMS_DEPENDS)
    # Native PO.copy() reinitializes destination arrival dates. Excluding the
    # copied value lets that initialization run before the sticky-date hook.
    date_planned = fields.Datetime(depends=_PURCHASE_TERMS_DEPENDS, copy=False)
    name = fields.Text(depends=_PURCHASE_TERMS_DEPENDS)
    discount = fields.Float(depends=_PURCHASE_TERMS_DEPENDS)

    supplier_product_name_for_import = fields.Char()
    supplier_product_code_for_import = fields.Char()

    @api.model
    def _get_date_planned(self, seller, po=False):
        # The native price/name compute also assigns date_planned. Keep its
        # supplier, currency and UoM calculation, but reuse an initialized date
        # instead of deriving a new arrival from those unrelated changes.
        if len(self) == 1 and self.date_planned:
            return self.date_planned
        return super()._get_date_planned(seller, po=po)

    def write(self, values):
        # Imports may repeat the existing product/UoM beside a new quantity.
        # Odoo invalidates depends even for equal values; only a real product
        # or UoM replacement should recalculate the commercial terms. Split
        # mixed batches so other lines still get their actual replacements.
        for field_name in ('product_id', 'product_uom'):
            if field_name in values:
                unchanged = self.filtered(lambda line: line[field_name].id == values[field_name])
                if unchanged:
                    actual_values = dict(values)
                    actual_values.pop(field_name)
                    result = unchanged.write(actual_values)
                    remaining = self - unchanged
                    if remaining:
                        result = remaining.write(values) and result
                    return result
        quantity_only = ('product_qty' in values and not set(values).intersection({
            'product_id', 'product_uom', 'company_id', 'order_id', 'date_planned',
        }) and not self.env.context.get('_purchase_vataga_terms_changed'))
        if quantity_only and 'move_ids' in self._fields:
            # A historical/manual receipt schedule can differ from the line's
            # deadline.  Native quantity increases prepare extra moves from
            # date_planned; a later decrease can cancel the older move and
            # silently change the receipt schedule.  Reuse the open move's
            # dates only for this quantity write, leaving native stock logic
            # responsible for quantities, merging and partial receipts.
            move_dates = {}
            for line in self:
                moves = line.move_ids.filtered(lambda move: (
                    move.state not in ('done', 'cancel')
                    and move.product_id == line.product_id and move.picking_id))
                for move in moves.sorted(lambda move: (move.date, move.id)):
                    key = '%s:%s' % (line.id, move.picking_id.id)
                    move_dates.setdefault(key, (move.date, move.date_deadline))
            if move_dates:
                return super(PurchaseOrderLine, self.with_context(
                    _purchase_vataga_quantity_move_dates=move_dates)).write(values)
        return super().write(values)

    def _prepare_stock_move_vals(self, picking, price_unit, product_uom_qty, product_uom):
        values = super()._prepare_stock_move_vals(
            picking, price_unit, product_uom_qty, product_uom)
        key = '%s:%s' % (self.id, picking.id)
        dates = self.env.context.get('_purchase_vataga_quantity_move_dates', {}).get(key)
        if dates:
            values.update(date=dates[0], date_deadline=dates[1])
        return values

    @api.depends(
        'product_id', 'order_id.partner_id',
        'order_id.project_account_id', 'order_id.budget_account_id',
        'order_id.cash_flow_item_account_id', 'order_id.seller_contract_id'
    )
    def _compute_analytic_distribution(self):
        for line in self:
            set_analytic_accounts = [
                str(account.id) for account in [
                    line.order_id.project_account_id,
                    line.order_id.budget_account_id,
                    line.order_id.cash_flow_item_account_id,
                    line.order_id.seller_contract_id
                ] if account]
            if set_analytic_accounts:
                ids_sts = ','.join(sorted(set_analytic_accounts))
                line.analytic_distribution = {ids_sts: 100}
            else:
                super(PurchaseOrderLine, line)._compute_analytic_distribution()

    # this is not the most effective way, but they do not seem to have large POs and this is easier to change if
    # search priority will become different
    @api.model_create_multi
    def create(self, vals_list):
        order_ids = {vals['order_id'] for vals in vals_list if (
            'supplier_product_name_for_import' in vals or 'supplier_product_code_for_import' in vals) and 'product_id' not in vals}
        if order_ids:
            orders = self.env['purchase.order'].browse(order_ids)
            order_partner_map = {order.id: order.partner_id.id for order in orders}
            for vals in vals_list:
                supplier_product_name_for_import = vals.get('supplier_product_name_for_import')
                supplier_product_code_for_import = vals.get('supplier_product_code_for_import')
                if (supplier_product_name_for_import or supplier_product_code_for_import) and 'product_id' not in vals:
                    partner_id = order_partner_map.get(vals['order_id'])
                    domain = [('partner_id', '=', partner_id),]
                    if supplier_product_name_for_import and supplier_product_code_for_import:
                        domain.extend([
                            '|',
                            ('product_name', '=', supplier_product_name_for_import),
                            ('product_code', '=', supplier_product_code_for_import),
                        ])
                    elif supplier_product_name_for_import:
                        domain.extend([('product_name', '=', supplier_product_name_for_import),])
                    else:
                        domain.extend([('product_code', '=', supplier_product_code_for_import),])

                    product_by_supplier_name = self.env['product.supplierinfo'].search(domain, limit=1)
                    if product_by_supplier_name:
                        vals['product_id'] = product_by_supplier_name.product_id.id or product_by_supplier_name.product_tmpl_id.product_variant_id.id

        # Capture caller intent before native missing-field preparation adds
        # computed dates. Match the returned records using create_multi's
        # input/result order, never by an ambiguous date/product value.
        supplied_dates = ['date_planned' in vals for vals in vals_list]
        lines = super().create(vals_list)
        intent = EXPLICIT_LINE_DATES.get()
        if intent is not None and intent['cursor'] is self.env.cr:
            for line, supplied in zip(lines, supplied_dates):
                if supplied and line.order_id.id in intent['order_ids']:
                    intent['line_ids'].add(line.id)
        return lines
