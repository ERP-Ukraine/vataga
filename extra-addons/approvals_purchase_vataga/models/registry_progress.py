"""Per-reader registry projection. No shared stored accounting summaries."""
from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL
from odoo.tools.float_utils import float_compare

from ..progress_policy import payment_summary, receipt_summary


PROGRESS_FIELDS = (
    'vataga_payment_status', 'vataga_receipt_status',
    'vataga_planned_receipt_date', 'vataga_payment_date',
)


def progress_dependencies(model):
    dependencies = [
        'purchase_order_line_id', 'purchase_order_line_id.order_id.state',
        'purchase_order_line_id.qty_received', 'purchase_order_line_id.product_qty',
        'purchase_order_line_id.date_planned',
        'purchase_order_line_id.invoice_lines.move_id.payment_state',
        'purchase_order_line_id.invoice_lines.move_id.line_ids.matched_debit_ids',
        'purchase_order_line_id.invoice_lines.move_id.line_ids.matched_credit_ids',
        'approval_request_id.vataga_origin_purchase_order_ids',
        'approval_request_id.vataga_origin_purchase_order_ids.order_line.qty_received',
        'approval_request_id.vataga_origin_purchase_order_ids.order_line.product_qty',
        'approval_request_id.vataga_origin_purchase_order_ids.order_line.date_planned',
        'approval_request_id.vataga_origin_purchase_order_ids.order_line.vataga_origin_approval_line_ids',
        'approval_request_id.vataga_origin_purchase_order_ids.order_line.invoice_lines.move_id.payment_state',
        'approval_request_id.vataga_origin_purchase_order_ids.state',
    ]
    # Optional ERP-UA fields are declared only when present in the registry;
    # the module must still install with standard Enterprise approvals.
    fields = model.env['purchase.order']._fields
    if {'advance_move_line_ids', 'advance_total_amount', 'advance_total_converted_amount', 'purchase_advances'} <= fields.keys():
        for prefix in ('purchase_order_line_id.order_id', 'approval_request_id.vataga_origin_purchase_order_ids'):
            for suffix in ('advance_total_amount', 'advance_total_converted_amount', 'purchase_advances',
                           'amount_total', 'currency_id', 'advance_move_line_ids.balance',
                           'advance_move_line_ids.payment_id.state', 'advance_move_line_ids.payment_id.date',
                           'advance_move_line_ids.payment_id.is_matched',
                           'advance_move_line_ids.payment_id.reconciled_statement_line_ids.date',
                           'advance_move_line_ids.statement_line_id.date'):
                dependencies.append(prefix + '.' + suffix)
    return dependencies


class ApprovalProductLine(models.Model):
    _inherit = 'approval.product.line'

    vataga_payment_status = fields.Selection('_selection_vataga_payment_status',
        string='Статус оплати', compute='_compute_vataga_progress',
        search='_search_vataga_payment_status', compute_sudo=False)
    vataga_receipt_status = fields.Selection([
        ('pending', 'Не отримано'), ('partial', 'Частково отримано'),
        ('full', 'Отримано'), ('cancel', 'Скасовано'),
    ], string='Статус отримання', compute='_compute_vataga_progress',
        search='_search_vataga_receipt_status', compute_sudo=False)
    vataga_planned_receipt_date = fields.Datetime(
        string='Планова дата отримання', compute='_compute_vataga_progress',
        search='_search_vataga_planned_receipt_date', compute_sudo=False)
    vataga_payment_date = fields.Date(
        string='Дата оплати', compute='_compute_vataga_progress',
        search='_search_vataga_payment_date', compute_sudo=False)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        result = super().fields_get(allfields, attributes)
        # Odoo marks non-stored fields unsortable by default. These four have
        # an ACL-aware SQL ordering projection, but the native list renderer
        # also needs the metadata flag before it will send an order request.
        # Native view_service strips custom action context from get_views, so
        # this description cannot depend on vataga_purchase_registry. Only
        # our four fields change; their server projection always checks ACLs.
        if not attributes or 'sortable' in attributes:
            for name in PROGRESS_FIELDS:
                if name in result:
                    result[name]['sortable'] = True
        return result

    @api.model
    def _selection_vataga_payment_status(self):
        return [('not_invoiced', 'Немає проведеного рахунку'), ('cancel', 'Скасовано')] + [
            item for item in self.env['account.move']._fields['payment_state']._description_selection(self.env)
            if item[0] not in ('not_invoiced', 'cancel')]

    @api.model
    def _vataga_visible_financials(self, purchases):
        """Use native reconciliations; never fall back to an invoice date.

        The source invoice/payment/statement searches apply native rules and
        selected companies. No accounting ACL is added. An inaccessible chain
        yields a blank date, rather than an invented date or elevated reads.
        """
        invoices = self.env['account.move']
        invoice_lines = self.env['account.move.line']
        if not all(m.check_access_rights('read', raise_exception=False) for m in (invoices, invoice_lines)):
            return None, {}
        try:
            invoices.check_field_access_rights('read', ['payment_state', 'state'])
            invoice_lines.check_field_access_rights('read', ['purchase_line_id', 'move_id'])
            all_links = invoice_lines.search([('purchase_line_id', 'in', purchases.ids),
                                             ('company_id', 'in', self.env.companies.ids)])
            # Do not declare "paid" from a readable subset when another bill
            # is hidden. Relation IDs are used only as a denial signal.
            if set(all_links.ids) != set(purchases.invoice_lines.ids):
                return None, {}
            readable_bills = invoices.search([('id', 'in', all_links.move_id.ids),
                                              ('company_id', 'in', self.env.companies.ids)])
            if set(readable_bills.ids) != set(all_links.move_id.ids):
                return None, {}
            bills = readable_bills.filtered(lambda m: m.state == 'posted' and m.move_type in ('in_invoice', 'in_refund'))
            links = all_links.filtered(lambda l: l.move_id in bills)
            by_purchase = {}
            for link in links:
                by_purchase.setdefault(link.purchase_line_id.id, invoices.browse())
                by_purchase[link.purchase_line_id.id] |= link.move_id
            return by_purchase, self._vataga_visible_payment_dates(bills)
        except AccessError:
            return None, {}

    @api.model
    def _vataga_visible_payment_dates(self, bills):
        dates = {bill.id: False for bill in bills}
        payments_model = self.env['account.payment']
        statement_model = self.env['account.bank.statement.line']
        try:
            # Native helpers on the entire batch prefetch the reconciliation
            # graph once. Searches below are per model, never per registry row.
            linked_payments = bills._get_reconciled_payments()
            if linked_payments and not payments_model.check_access_rights('read', raise_exception=False):
                return dates
            payments = payments_model.search([
                ('id', 'in', linked_payments.ids), ('state', '=', 'posted'),
                ('company_id', 'in', self.env.companies.ids)]) if linked_payments else payments_model.browse()
            statement_ids = set(payments.reconciled_statement_line_ids.ids)
            statement_ids.update(bills._get_reconciled_statement_lines().ids)
            statements = statement_model.browse()
            if statement_ids and statement_model.check_access_rights('read', raise_exception=False):
                statements = statement_model.search([
                    ('id', 'in', list(statement_ids)), ('company_id', 'in', self.env.companies.ids)])
            by_payment = {}
            by_statement = {line.id: line.date for line in statements}
            for payment in payments:
                linked = payment.reconciled_statement_line_ids.ids
                if linked and any(pk not in by_statement for pk in linked):
                    by_payment[payment.id] = False
                else:
                    by_payment[payment.id] = max((by_statement[pk] for pk in linked), default=payment.date)
            for bill in bills:
                payment_ids = bill._get_reconciled_payments().ids
                direct_ids = bill._get_reconciled_statement_lines().ids
                if (any(not by_payment.get(pk) for pk in payment_ids)
                        or any(pk not in by_statement for pk in direct_ids)):
                    dates[bill.id] = None
                    continue
                actual = [by_payment[pk] for pk in payment_ids] + [by_statement[pk] for pk in direct_ids]
                dates[bill.id] = max(filter(None, actual), default=False)
        except AccessError:
            return {bill.id: None for bill in bills}
        return dates

    @api.model
    def _vataga_visible_prebill_advances(self, orders):
        """Posted ERP-UA advances before a bill, never text-origin matches.

        Native ERP-UA totals supply the company/PO currency conversion. The
        readable native ledger must account for the complete company total;
        manual purchase.advance rows alone do not prove a posted payment.
        None is an unknown/hidden chain, an absent key means no advance.
        """
        required = {'advance_move_line_ids', 'advance_total_amount',
                    'advance_total_converted_amount', 'purchase_advances'}
        if not orders or not required <= orders._fields.keys():
            return {}
        unknown = dict.fromkeys(orders.ids)
        aml = self.env['account.move.line']
        payments_model = self.env['account.payment']
        statements_model = self.env['account.bank.statement.line']
        try:
            orders.check_field_access_rights('read', list(required) + ['amount_total', 'currency_id'])
            if not aml.check_access_rights('read', raise_exception=False):
                return unknown
            aml.check_field_access_rights('read', [
                'balance', 'payment_id', 'statement_line_id', 'parent_state', 'linked_purchase_order_id'])
            native_ids = set(orders.advance_move_line_ids.ids)
            lines = aml.search([('id', 'in', list(native_ids)), ('parent_state', '=', 'posted'),
                                ('company_id', 'in', self.env.companies.ids)])
            if set(lines.ids) != native_ids:
                return unknown
            payment_ids = set(lines.payment_id.ids)
            if payment_ids and not payments_model.check_access_rights('read', raise_exception=False):
                return unknown
            if payment_ids:
                payments_model.check_field_access_rights('read', [
                    'state', 'date', 'is_matched', 'reconciled_statement_line_ids'])
            payments = payments_model.search([
                ('id', 'in', list(payment_ids)), ('state', '=', 'posted'),
                ('company_id', 'in', self.env.companies.ids)]) if payment_ids else payments_model.browse()
            if set(payments.ids) != payment_ids:
                return unknown
            statement_ids = set(lines.statement_line_id.ids) | set(payments.reconciled_statement_line_ids.ids)
            if statement_ids and not statements_model.check_access_rights('read', raise_exception=False):
                return unknown
            if statement_ids:
                statements_model.check_field_access_rights('read', ['date', 'move_id'])
            statements = statements_model.search([
                ('id', 'in', list(statement_ids)), ('move_id.state', '=', 'posted'),
                ('company_id', 'in', self.env.companies.ids)]) if statement_ids else statements_model.browse()
            if set(statements.ids) != statement_ids:
                return unknown
            statement_dates = {item.id: item.date for item in statements}
            payment_dates = {}
            for payment in payments:
                payment_dates[payment.id] = max(
                    (statement_dates[pk] for pk in payment.reconciled_statement_line_ids.ids),
                    default=payment.date)
            result = {}
            for order in orders:
                native = set(order.advance_move_line_ids.ids)
                visible = lines.filtered(lambda item: item.id in native)
                currency = order.company_id.currency_id
                # A hidden/manual amount must never turn a readable subset
                # into "paid". Native monetary precision and totals are used.
                if (order.purchase_advances or native != set(visible.ids)
                        or float_compare(sum(visible.mapped('balance')), order.advance_total_amount,
                                         precision_rounding=currency.rounding)):
                    result[order.id] = None
                    continue
                if not visible:
                    continue
                if (any(not (item.payment_id or item.statement_line_id) for item in visible)
                        or order.currency_id.compare_amounts(order.amount_total, 0) <= 0
                        or order.currency_id.compare_amounts(order.advance_total_converted_amount, 0) <= 0):
                    result[order.id] = None
                    continue
                actual_dates = ([payment_dates[pk] for pk in visible.payment_id.ids]
                                + [statement_dates[pk] for pk in visible.statement_line_id.ids])
                if not all(actual_dates):
                    result[order.id] = None
                    continue
                full = order.currency_id.compare_amounts(order.advance_total_converted_amount, order.amount_total) >= 0
                matched = all(payment.is_matched for payment in visible.payment_id)
                result[order.id] = ('paid' if full and matched else 'in_payment' if full else 'partial',
                                    max(actual_dates))
            return result
        except AccessError:
            return unknown

    @api.model
    def _vataga_progress_rows(self, line_ids=None):
        matches = self._vataga_purchase_matches_sql(line_ids)
        if matches is None:
            return {}
        self.env.cr.execute(matches)
        evidence = self.env.cr.fetchall()
        purchase_ids = list({row[1] for row in evidence})
        if not purchase_ids:
            return {}
        purchases = self.env['purchase.order.line'].search([
            ('id', 'in', purchase_ids), ('company_id', 'in', self.env.companies.ids)])
        purchases.check_field_access_rights('read', [
            'qty_received', 'product_qty', 'product_uom', 'date_planned', 'order_id'])
        financials, payment_dates = self._vataga_visible_financials(purchases)
        advances = self._vataga_visible_prebill_advances(purchases.order_id) if financials is not None else {}
        by_id = {line.id: line for line in purchases}
        grouped = {}
        for line_id, purchase_id, _order_id, _order_name in evidence:
            if purchase_id in by_id:
                grouped.setdefault(line_id, set()).add(purchase_id)
        result = {}
        for line_id, ids in grouped.items():
            lines = [by_id[pk] for pk in ids]
            received = [(line.order_id.state,
                         float_compare(line.qty_received, 0, precision_rounding=line.product_uom.rounding),
                         float_compare(line.qty_received, line.product_qty, precision_rounding=line.product_uom.rounding))
                        for line in lines]
            bills = self.env['account.move'].browse()
            states = []
            advance_dates = []
            unknown_advance = False
            if financials is not None:
                for pk in ids:
                    bills |= financials.get(pk, bills.browse())
                    if not financials.get(pk):
                        order_id = by_id[pk].order_id.id
                        if order_id in advances and advances[order_id] is None:
                            unknown_advance = True
                        elif advances.get(order_id):
                            state, actual_date = advances[order_id]
                            states.append(state)
                            advance_dates.append(actual_date)
                        elif by_id[pk].order_id.state != 'cancel':
                            states.append('not_invoiced')
                states += bills.mapped('payment_state')
            result[line_id] = (
                payment_summary(states, has_orders=True,
                                all_cancelled=all(line.order_id.state == 'cancel' for line in lines))
                if financials is not None and not unknown_advance else False,
                receipt_summary(received),
                max((line.date_planned for line in lines if line.order_id.state != 'cancel' and line.date_planned), default=False),
                (False if unknown_advance or any(payment_dates.get(bill.id) is None for bill in bills) else
                 max(advance_dates + [payment_dates[bill.id] for bill in bills if payment_dates.get(bill.id)], default=False)),
            )
        return result

    @api.depends(progress_dependencies)
    @api.depends_context('uid', 'company', 'allowed_company_ids', 'vataga_purchase_registry')
    def _compute_vataga_progress(self):
        # Archiving changes list membership, not the financial/receipt facts
        # of an explicitly read, accessible line. Normalize this lookup while
        # retaining user/company ACLs. Odoo17's special active_test cache key
        # assumes a relational field.context and crashes on scalar fields.
        values = self.with_context(active_test=False)._vataga_progress_rows(self.ids)
        for line in self:
            for name, value in zip(PROGRESS_FIELDS, values.get(line.id, (False,) * 4)):
                line[name] = value

    def _field_to_sql(self, alias, fname, query=None):
        if fname not in PROGRESS_FIELDS:
            return super()._field_to_sql(alias, fname, query)
        group_alias = query.make_alias(alias, 'vataga_progress')
        if group_alias not in query._joins:
            values = self._vataga_progress_rows()
            rows = [SQL('(%s::integer,%s::varchar,%s::varchar,%s::timestamp,%s::date)',
                        pk, *(value if value is not False else None for value in row))
                    for pk, row in values.items()]
            projection = (SQL('(VALUES %s) AS v(id,%s)', SQL(',').join(rows),
                              SQL(',').join(SQL.identifier(name) for name in PROGRESS_FIELDS))
                          if rows else SQL('(SELECT NULL::integer AS id, NULL::varchar AS vataga_payment_status, '
                                           'NULL::varchar AS vataga_receipt_status, '
                                           'NULL::timestamp AS vataga_planned_receipt_date, NULL::date AS vataga_payment_date) AS v'))
            query.add_join('LEFT JOIN', group_alias, SQL('(SELECT * FROM %s)', projection), SQL(
                '%s = %s', SQL.identifier(alias, 'id'), SQL.identifier(group_alias, 'id')))
        return SQL.identifier(group_alias, fname)

    def _order_field_to_sql(self, alias, field_name, direction, nulls, query):
        if field_name in PROGRESS_FIELDS:
            return SQL('%s %s %s', self._field_to_sql(alias, field_name, query), direction, nulls)
        return super()._order_field_to_sql(alias, field_name, direction, nulls, query)

    @api.model
    def _search_vataga_progress(self, field, operator, value):
        negative = operator in ('!=', 'not in')
        positive = {'!=': '=', 'not in': 'in'}.get(operator, operator)
        query = self._search([], order='id')
        column = self._field_to_sql(self._table, field, query)
        if positive == '=' and (value is False or value is None):
            condition = SQL('%s IS NULL', column)
        elif positive == 'in':
            actual = [item for item in value if item is not False and item is not None]
            condition = SQL('%s IN %s', column, tuple(actual)) if actual else SQL('FALSE')
            if any(item is False or item is None for item in value):
                condition = SQL('(%s OR %s IS NULL)', condition, column)
        elif positive in ('=', '<', '<=', '>', '>='):
            condition = SQL('%s %s %s', column, SQL(positive), value)
        else:
            raise ValueError('Unsupported progress operator: %s' % operator)
        condition = SQL('COALESCE((%s), FALSE)', condition)
        query.add_where(SQL('NOT (%s)', condition) if negative else condition)
        return [('id', 'in', query)]

    def _search_vataga_payment_status(self, operator, value):
        return self._search_vataga_progress('vataga_payment_status', operator, value)

    def _search_vataga_receipt_status(self, operator, value):
        return self._search_vataga_progress('vataga_receipt_status', operator, value)

    def _search_vataga_planned_receipt_date(self, operator, value):
        return self._search_vataga_progress('vataga_planned_receipt_date', operator, value)

    def _search_vataga_payment_date(self, operator, value):
        return self._search_vataga_progress('vataga_payment_date', operator, value)
