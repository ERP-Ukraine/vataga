"""Execute only in an isolated licensed Enterprise test database."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import PurchaseApprovalCase


@tagged('post_install', '-at_install', 'vataga_purchase')
class TestPurchaseLinks(PurchaseApprovalCase):
    def assert_orders(self, request, orders):
        self.assertEqual(request.purchase_order_count, len(orders))
        action = request.action_open_purchase_orders()
        self.assertEqual(action['res_model'], 'purchase.order')
        opened = request.env['purchase.order'].search(action['domain'])
        self.assertEqual(set(opened.ids), set(orders.ids))
        self.assertEqual(request.purchase_order_count, len(opened))

    def original(self, two=False):
        self.add_vendor()
        values = [self.line_values()]
        if two:
            product = self.product.copy({'name': 'TEST second supplier product'})
            vendor = self.vendor.copy({'name': 'TEST second supplier'})
            self.add_vendor(product=product, partner=vendor)
            values.append(self.line_values(product_id=product.id, product_uom_id=product.uom_id.id))
        request = self.approve(self.request(values, user=self.catalog_buyer)).with_user(self.catalog_buyer)
        self.assert_orders(request, self.env['purchase.order'].browse())
        request.action_create_purchase_orders()
        orders = request.product_line_ids.purchase_order_line_id.order_id
        self.assertEqual(len(orders), 2 if two else 1)
        return request, orders

    def special(self, order):
        action = order.action_vataga_duplicate_with_approval()
        return order.browse(action['res_id'])

    def test_native_zero_one_two_and_double_source_deduplication(self):
        for two in (False, True):
            request, orders = self.original(two=two)
            self.assertTrue(all(request in order.vataga_origin_approval_ids for order in orders))
            self.assert_orders(request, orders)

    def test_copy_chain_plain_copy_and_delete_invalidate_already_cached_count(self):
        request, orders = self.original(two=True)
        original_links = request.product_line_ids.purchase_order_line_id.ids
        audit = request.read(['vataga_rfq_created', 'vataga_rfq_created_at', 'vataga_rfq_created_by_id'])
        self.assert_orders(request, orders)  # deliberately cache BEFORE copies
        first = self.special(orders[0])
        self.assert_orders(request, orders | first)
        second = self.special(first)
        self.assert_orders(request, orders | first | second)
        plain = second.copy()
        self.assertFalse(plain.vataga_origin_approval_ids)
        self.assert_orders(request, orders | first | second)
        second.button_cancel()  # ERP-UA requires cancellation before deletion
        self.assert_orders(request, orders | first | second)
        second.unlink()  # TEST-only fixture; no manual cache invalidation
        self.assert_orders(request, orders | first)
        first.button_cancel()
        first.unlink()
        self.assert_orders(request, orders)
        self.assertEqual(request.product_line_ids.purchase_order_line_id.ids, original_links)
        self.assertEqual(request.read(['vataga_rfq_created', 'vataga_rfq_created_at', 'vataga_rfq_created_by_id']), audit)
        with self.assertRaises(UserError):
            request.action_create_purchase_orders()

    def test_historical_native_only_links_without_audit_are_included(self):
        request, orders = self.original()
        # Isolated test fixture, simulating pre-install history, never staging.
        request.flush_recordset()
        orders.flush_recordset()
        self.env.cr.execute('DELETE FROM vataga_po_approval_rel WHERE request_id=%s', [request.id])
        self.env.cr.execute('UPDATE approval_request SET vataga_rfq_created=FALSE, vataga_rfq_created_at=NULL, vataga_rfq_created_by_id=NULL WHERE id=%s', [request.id])
        self.env.invalidate_all()
        self.assertFalse(request.vataga_rfq_created)
        self.assert_orders(request, orders)
        self.assertFalse(request.vataga_rfq_created)
        with self.assertRaises(UserError):
            request.action_create_purchase_orders()

    def test_real_record_rule_filters_both_sources_and_action_without_sudo(self):
        request, orders = self.original()
        special = self.special(orders)
        # Isolated DB only: this rule must never be installed on shared staging.
        rule = self.env['ir.rule'].create({
            'name': 'TEST hide special PO',
            'model_id': self.env['ir.model']._get_id('purchase.order'),
            'domain_force': "[('id', '!=', %s)]" % special.id,
        })
        self.env.invalidate_all()
        self.assert_orders(request, orders)
        self.assertNotIn(special.id, request.action_open_purchase_orders()['domain'][0][2])
        rule.domain_force = "[('id', '!=', %s)]" % orders.id
        self.env.invalidate_all()
        self.assert_orders(request, special)
        self.assertNotIn(orders.id, request.action_open_purchase_orders()['domain'][0][2])

    def test_no_purchase_acl_has_zero_count_without_disclosure(self):
        request, _orders = self.original()
        owner = request.with_user(self.approver)
        self.assertFalse(owner.env['purchase.order'].check_access_rights('read', raise_exception=False))
        self.assertEqual(owner.purchase_order_count, 0)
        self.assertFalse(owner._vataga_related_purchase_orders())

    def test_inverse_relation_is_readonly_noncopy_and_cannot_be_forged(self):
        request = self.request()
        field = request._fields['vataga_origin_purchase_order_ids']
        self.assertIn(field, self.env.registry.field_inverses[
            self.env['purchase.order']._fields['vataga_origin_approval_ids']])
        with self.assertRaises(AccessError):
            request.write({'vataga_origin_purchase_order_ids': [Command.clear()]})

    def test_other_approval_types_keep_native_count_and_action(self):
        request, orders = self.original()
        # New isolated fixture only; ordinary requests use the native methods.
        ordinary = self.approve(self.request(category=self.other_category, user=self.catalog_buyer))
        self.assertEqual(ordinary.purchase_order_count, 0)
        self.assertEqual(ordinary.action_open_purchase_orders()['domain'], [('id', 'in', [])])
        ordinary.product_line_ids.write({'purchase_order_line_id': orders.order_line[0].id})
        self.assert_orders(ordinary, orders)
        special = self.special(orders)
        self.assertIn(ordinary, special.vataga_origin_approval_ids)
        self.assert_orders(ordinary, orders)  # native behavior ignores reverse-only copy
        self.assert_orders(request, orders | special)
