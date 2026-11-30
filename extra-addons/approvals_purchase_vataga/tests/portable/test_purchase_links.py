"""Actual addon helper and Odoo17 field contracts; not Enterprise ORM UAT."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from test_odoo_contracts import request_module
from test_v8_contracts import order_module


class TestPurchaseLinkContracts(unittest.TestCase):
    def record(self, can_read=True):
        orders = SimpleNamespace(check_access_rights=Mock(return_value=can_read),
                                 search=Mock(return_value='visible orders'), browse=Mock(return_value='empty'))
        class Env(dict):
            companies = SimpleNamespace(ids=[37])
        record = SimpleNamespace(ensure_one=Mock(), _vataga_check_access=Mock(), ids=[82],
            env=Env({'purchase.order': orders}),
            product_line_ids=SimpleNamespace(purchase_order_line_id=SimpleNamespace(ids=[12, 15])))
        return record, orders

    def test_one_search_unions_evidence_inside_active_company_and_native_rules(self):
        record, orders = self.record()
        result = request_module.ApprovalRequest._vataga_related_purchase_orders(record)
        self.assertEqual(result, 'visible orders')
        record._vataga_check_access.assert_called_once_with()
        orders.search.assert_called_once_with([
            ('company_id', 'in', [37]), '|', ('order_line', 'in', [12, 15]),
            ('vataga_origin_approval_ids', 'in', [82])])

    def test_no_purchase_acl_returns_empty_before_native_links_are_read(self):
        record, orders = self.record(can_read=False)
        del record.product_line_ids
        self.assertEqual(request_module.ApprovalRequest._vataga_related_purchase_orders(record), 'empty')
        orders.search.assert_not_called()

    def test_no_native_links_still_queries_reverse_sources(self):
        record, orders = self.record()
        record.product_line_ids.purchase_order_line_id.ids = []
        request_module.ApprovalRequest._vataga_related_purchase_orders(record)
        self.assertIn(('vataga_origin_approval_ids', 'in', [82]), orders.search.call_args.args[0])

    def test_relation_reuses_existing_table_with_reversed_columns(self):
        inverse = request_module.ApprovalRequest.vataga_origin_purchase_order_ids
        forward = order_module.PurchaseOrder.vataga_origin_approval_ids
        self.assertEqual((inverse.relation, inverse.column1, inverse.column2),
                         (forward.relation, forward.column2, forward.column1))
        self.assertTrue(inverse.readonly)
        self.assertFalse(inverse.copy)
        count = request_module.ApprovalRequest.purchase_order_count
        self.assertFalse(count.store)
        self.assertFalse(count.compute_sudo)

    def test_dependencies_cover_native_and_inverse_links_and_visibility_context(self):
        method = request_module.ApprovalRequest._compute_purchase_order_count
        self.assertIn('vataga_origin_purchase_order_ids', method._depends)
        self.assertIn('product_line_ids.purchase_order_line_id.order_id', method._depends)
        self.assertEqual(set(method._depends_context), {'uid', 'company', 'allowed_company_ids'})
