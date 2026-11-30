"""Visible line-level purchasing evidence, never an approval of copied terms."""
from odoo import api, fields, models, _
from odoo.exceptions import AccessError
from odoo.tools import SQL


class ApprovalProductLine(models.Model):
    _inherit = 'approval.product.line'

    vataga_purchase_documents = fields.Json(
        compute='_compute_vataga_purchase_documents', compute_sudo=False, exportable=False)
    vataga_purchase_order_numbers = fields.Char(
        string='ЗНКП', compute='_compute_vataga_purchase_documents',
        search='_search_vataga_purchase_numbers', compute_sudo=False)

    @api.model
    def _vataga_purchase_matches_sql(self, line_ids=None):
        """Unique (approval line, POL, PO) tuples under all native read rules.

        The anonymous sibling count deliberately includes hidden duplicates:
        hiding a sibling must never make an ambiguous historical match unique.
        No business data from that sibling is selected or returned.
        """
        visible = self._vataga_readable_purchase_lines()
        if visible is None or not self.check_access_rights('read', raise_exception=False):
            return None
        try:
            self.check_field_access_rights('read', ['product_id', 'approval_request_id'])
            self.env['purchase.order.line'].check_field_access_rights('read', ['product_id'])
        except AccessError:
            return None
        domain = [('vataga_approval_type', '=', 'purchase')]
        if line_ids is not None:
            domain.append(('id', 'in', line_ids))
        sources = self._search(domain, order='id')
        self.flush_model(['approval_request_id', 'product_id', 'purchase_order_line_id'])
        self.env['purchase.order.line'].flush_model(['order_id', 'product_id', 'vataga_origin_approval_line_ids'])
        self.env['purchase.order'].flush_model(['name', 'vataga_origin_approval_ids', 'vataga_lineage_tracked'])
        return SQL('''
            SELECT DISTINCT a.id, p.id AS purchase_line_id,
                            o.id AS order_id, o.name AS order_name
              FROM approval_product_line a
              JOIN purchase_order_line p ON p.product_id = a.product_id
              JOIN purchase_order o ON o.id = p.order_id
             WHERE a.id IN %s AND p.id IN %s
               AND (a.purchase_order_line_id = p.id OR (
                   EXISTS (SELECT 1 FROM vataga_po_approval_rel r
                            WHERE r.order_id = o.id AND r.request_id = a.approval_request_id)
                   AND (EXISTS (SELECT 1 FROM vataga_pol_approval_line_rel e
                                 WHERE e.purchase_line_id = p.id AND e.approval_line_id = a.id)
                        OR (NOT COALESCE(o.vataga_lineage_tracked, FALSE)
                            AND NOT EXISTS (SELECT 1 FROM vataga_pol_approval_line_rel e
                                             WHERE e.purchase_line_id = p.id)
                            AND (SELECT COUNT(*) FROM approval_product_line sibling
                                  WHERE sibling.approval_request_id = a.approval_request_id
                                    AND sibling.product_id = a.product_id) = 1))))
        ''', sources.subselect(), visible.subselect())

    @api.depends('product_id', 'purchase_order_line_id.product_id',
                 'purchase_order_line_id.order_id',
                 'approval_request_id.product_line_ids.product_id',
                 'approval_request_id.vataga_origin_purchase_order_ids.order_line.product_id',
                 'approval_request_id.vataga_origin_purchase_order_ids.order_line.vataga_origin_approval_line_ids',
                 'approval_request_id.vataga_origin_purchase_order_ids.vataga_lineage_tracked')
    @api.depends_context('uid', 'company', 'allowed_company_ids', 'vataga_purchase_registry')
    def _compute_vataga_purchase_documents(self):
        documents = {line.id: {} for line in self}
        matches = self._vataga_purchase_matches_sql(self.ids) if self.ids else None
        if matches is not None:
            self.env.cr.execute(matches)
            for line_id, _purchase_line_id, order_id, name in self.env.cr.fetchall():
                documents[line_id][order_id] = name
        for line in self:
            values = sorted(documents[line.id].items(), key=lambda item: (item[1] or '', item[0]))
            line.vataga_purchase_documents = [{'id': order_id, 'name': name} for order_id, name in values]
            line.vataga_purchase_order_numbers = ', '.join(name or '' for _order_id, name in values) or False

    def _field_to_sql(self, alias, fname, query=None):
        if fname != 'vataga_purchase_order_numbers':
            return super()._field_to_sql(alias, fname, query)
        matches = self._vataga_purchase_matches_sql()
        if matches is None:
            return SQL('NULL::varchar')
        # Aggregate BEFORE joining: one registry row and one quantity per
        # visible number-set, even when several POLs refer to the same PO.
        groups = SQL('''SELECT m.id,
                       string_agg(m.order_name, ', ' ORDER BY m.order_name COLLATE "C", m.order_id) AS numbers
                         FROM (SELECT DISTINCT id, order_id, order_name FROM (%s) evidence) m
                        GROUP BY m.id''', matches)
        group_alias = query.make_alias(alias, 'vataga_purchase_number_set')
        query.add_join('LEFT JOIN', group_alias, SQL('(%s)', groups), SQL(
            '%s = %s', SQL.identifier(alias, 'id'), SQL.identifier(group_alias, 'id')))
        return SQL.identifier(group_alias, 'numbers')

    @api.model
    def _search_vataga_purchase_numbers(self, operator, value):
        negative = operator in ('!=', 'not in', 'not like', 'not ilike')
        positive = {'!=': '=', 'not in': 'in', 'not like': 'like', 'not ilike': 'ilike'}.get(operator, operator)
        query = self._search([], order='id')
        column = self._field_to_sql(self._table, 'vataga_purchase_order_numbers', query)
        if positive == '=' and (value is False or value is None):
            condition = SQL('%s IS NULL', column)
        elif positive == 'in':
            actual = [item for item in value if item is not False and item is not None]
            condition = SQL('%s IN %s', column, tuple(actual)) if actual else SQL('FALSE')
            if any(item is False or item is None for item in value):
                condition = SQL('(%s OR %s IS NULL)', condition, column)
        elif positive in ('like', 'ilike', '=like', '=ilike'):
            pattern = str(value or '') if positive.startswith('=') else '%%%s%%' % (value or '')
            condition = SQL('%s %s %s', column, SQL('ILIKE' if 'ilike' in positive else 'LIKE'), pattern)
        elif positive in ('=', '<', '<=', '>', '>='):
            condition = SQL('%s %s %s', column, SQL(positive), value)
        else:
            raise ValueError('Unsupported purchase number operator: %s' % operator)
        condition = SQL('COALESCE((%s), FALSE)', condition)
        query.add_where(SQL('NOT (%s)', condition) if negative else condition)
        return [('id', 'in', query)]

    def _order_field_to_sql(self, alias, field_name, direction, nulls, query):
        if field_name == 'vataga_purchase_order_numbers':
            return SQL('%s %s %s', self._field_to_sql(alias, field_name, query), direction, nulls)
        return super()._order_field_to_sql(alias, field_name, direction, nulls, query)

    def action_vataga_open_purchase_document(self, order_id):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.approval_request_id._vataga_check_access()
        self.invalidate_recordset(['vataga_purchase_documents', 'vataga_purchase_order_numbers'])
        if order_id not in [document['id'] for document in self.vataga_purchase_documents]:
            raise AccessError(_('ЗНКП недоступний або не пов’язаний із цією позицією.'))
        order = self.env['purchase.order'].browse(order_id)
        order._vataga_check_approval_access()
        return {'type': 'ir.actions.act_window', 'res_model': 'purchase.order', 'res_id': order.id,
                'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current'}
