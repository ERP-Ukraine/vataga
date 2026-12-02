"""Separate licensed Enterprise/ERP-UA database ONLY; never shared staging."""
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import PurchaseApprovalCase
from ..project_contract import project_spec


@tagged('post_install', '-at_install', 'vataga_purchase')
class TestPurchaseV10(PurchaseApprovalCase):
    def original(self, values=None):
        self.add_vendor()
        request = self.approve(self.request(values, user=self.catalog_buyer)).with_user(self.catalog_buyer)
        request.action_create_purchase_orders()
        return request, request.product_line_ids.purchase_order_line_id.order_id

    def special(self, order):
        return order.browse(order.action_vataga_duplicate_with_approval()['res_id'])

    def ids(self, line):
        line.invalidate_recordset(['vataga_purchase_documents','vataga_purchase_order_numbers'])
        return {doc['id'] for doc in line.vataga_purchase_documents}

    def test_exact_new_copy_multiple_orders_plain_copy_and_deleted_native_item(self):
        request, order = self.original()
        line = request.product_line_ids
        before = line.read(['product_id','quantity','vataga_approved_quantity','vataga_approved_product_id'])
        native_id = line.purchase_order_line_id.id
        special = self.special(order)
        self.assertTrue(special.vataga_lineage_tracked)
        self.assertEqual(special.order_line.vataga_origin_approval_line_ids, line)
        self.assertEqual(self.ids(line), {order.id,special.id})
        self.assertEqual(line.purchase_order_line_id.id, native_id)
        plain = special.copy()
        self.assertFalse(plain.order_line.vataga_origin_approval_line_ids)
        self.assertNotIn(plain.id,self.ids(line))
        order.order_line.unlink()  # TEST fixture only: genuine purchase edit
        self.assertEqual(self.ids(line), {special.id})
        self.assertEqual(line.read(['product_id','quantity','vataga_approved_quantity','vataga_approved_product_id']), before)
        with self.assertRaises(UserError):
            request.action_create_purchase_orders()

    def test_new_copy_added_or_changed_product_never_infers_a_different_origin(self):
        request, order = self.original()
        special = self.special(order)
        another = self.product.copy({'name':'TEST unrelated product'})
        special.order_line.product_id = another
        self.assertNotIn(special.id,self.ids(request.product_line_ids))
        self.env['purchase.order.line'].create({'order_id':special.id,'product_id':self.product.id,
            'name':'TEST manually added matching product','product_qty':1,'product_uom':self.product.uom_id.id,'price_unit':1})
        self.assertIn(special.id,self.ids(request.product_line_ids))

    def test_recreated_unique_item_keeps_factual_link_without_native_rewiring(self):
        request, order = self.original()
        line = request.product_line_ids
        native = line.purchase_order_line_id
        special = self.special(order)
        special.order_line.unlink()
        self.env['purchase.order.line'].create({'order_id':special.id,'product_id':self.product.id,
            'name':'TEST recreated requested product','product_qty':3,'product_uom':self.product.uom_id.id,'price_unit':1})
        self.assertIn(special.id,self.ids(line))
        self.assertEqual(line.purchase_order_line_id,native)
        self.assertEqual(line.quantity,line.vataga_approved_quantity)

    def test_same_product_duplicates_use_exact_native_provenance_not_guess(self):
        request, order = self.original([self.line_values(),self.line_values()])
        special = self.special(order)
        for line in request.product_line_ids:
            self.assertIn(line,special.order_line.vataga_origin_approval_line_ids)
            self.assertIn(special.id,self.ids(line))
        # Simulate a pre-.10 special copy in this isolated test database only.
        self.env.flush_all()
        self.env.cr.execute('UPDATE purchase_order SET vataga_lineage_tracked=FALSE WHERE id=%s',[special.id])
        self.env.cr.execute('DELETE FROM vataga_pol_approval_line_rel WHERE purchase_line_id IN %s',[tuple(special.order_line.ids)])
        self.env.invalidate_all()
        for line in request.product_line_ids:
            self.assertNotIn(special.id,self.ids(line))

    def test_number_set_search_group_export_and_individual_open_are_consistent(self):
        request, order = self.original()
        line = request.product_line_ids
        special = self.special(order)
        number_set = ', '.join(sorted([order.name,special.name]))
        self.assertEqual(line.vataga_purchase_order_numbers, number_set)
        self.assertEqual(line.export_data(['vataga_purchase_order_numbers'])['datas'], [[number_set]])
        domain=[('approval_request_id','=',request.id)]
        self.assertEqual(self.env['approval.product.line'].search(domain+[('vataga_purchase_order_numbers','ilike',special.name)]),line)
        groups=self.env['approval.product.line'].read_group(domain,['quantity:sum'],['vataga_purchase_order_numbers'])
        self.assertEqual(len(groups),1)
        self.assertEqual(groups[0]['quantity'],line.quantity)
        self.assertEqual(self.env['approval.product.line'].search(groups[0]['__domain']),line)
        for po in (order,special):
            self.assertEqual(line.action_vataga_open_purchase_document(po.id)['res_id'],po.id)
        plain=order.copy()
        with self.assertRaises(AccessError):
            line.action_vataga_open_purchase_document(plain.id)

    def test_origin_metadata_cannot_be_forged_by_rpc_or_defaults(self):
        request,order=self.original()
        with self.assertRaises(AccessError):
            order.order_line.write({'vataga_origin_approval_line_ids':[Command.set(request.product_line_ids.ids)]})
        with self.assertRaises(AccessError):
            self.env['purchase.order.line'].with_context(default_vataga_origin_approval_line_ids=[Command.set(request.product_line_ids.ids)]).create({'order_id':order.id,'name':'TEST forged'})
        with self.assertRaises(AccessError):
            order.write({'vataga_lineage_tracked':True})

    def test_purchase_rename_refreshes_cached_links_export_and_group_without_manual_invalidation(self):
        request, original = self.original()
        line = request.product_line_ids
        special = self.special(original)
        for order in (original, special):
            old_numbers = line.vataga_purchase_order_numbers
            self.assertIn(order.name, old_numbers)
            order.write({'name': 'TEST renamed purchase %s' % order.id})
            expected = ', '.join(sorted([original.name, special.name]))
            self.assertEqual(line.vataga_purchase_order_numbers, expected)
            self.assertEqual([d['name'] for d in line.vataga_purchase_documents], sorted([original.name, special.name]))
            self.assertEqual(line.export_data(['vataga_purchase_order_numbers'])['datas'], [[expected]])
            groups = self.env['approval.product.line'].read_group(
                [('id', '=', line.id)], ['quantity:sum'], ['vataga_purchase_order_numbers'])
            self.assertEqual(groups[0]['vataga_purchase_order_numbers'], expected)
            self.assertEqual(groups[0]['quantity'], line.quantity)

    def project_request(self, multi=False):
        if not project_spec(self.env):
            self.skipTest('ERP-UA project contract unavailable in isolated environment')
        buyer = new_test_user(self.env, login='vataga_project_buyer_%s_%s' % (self._testMethodName, multi),
            groups='base.group_user,purchase.group_purchase_manager,analytic.group_analytic_accounting')
        project=self.env['account.analytic.account'].create({'name':'TEST request project',
            'company_id':self.company.id,'plan_id':self.env.ref('analytic_vataga.account_analytic_plan_project').id})
        self.add_vendor()
        values=[self.line_values()]
        if multi:
            product=self.product.copy({'name':'TEST second project supplier product'})
            vendor=self.vendor.copy({'name':'TEST second project supplier'})
            self.add_vendor(product=product,partner=vendor)
            values.append(self.line_values(product_id=product.id,product_uom_id=product.uom_id.id))
        request=self.request(values,user=buyer,vataga_project_account_id=project.id)
        return request,project,buyer

    def test_project_draft_lock_and_creation_all_suppliers_copy_preserves_project(self):
        for multi in (False,True):
            request,project,buyer=self.project_request(multi)
            self.assertEqual(request.vataga_project_account_id,project)
            self.approve(request)
            with self.assertRaises(UserError):
                request.write({'vataga_project_account_id':False})
            request.with_user(buyer).action_create_purchase_orders()
            orders=request.product_line_ids.purchase_order_line_id.order_id
            self.assertEqual(len(orders),2 if multi else 1)
            self.assertTrue(all(po.project_account_id==project for po in orders))
            self.assertEqual(self.special(orders[0]).project_account_id,project)
            self.assertEqual(orders[0].copy().project_account_id,project)

    def test_project_wrong_company_and_nonproject_account_are_rejected(self):
        request,project,_buyer=self.project_request()
        other=self.env['res.company'].create({'name':'TEST unrelated project company'})
        wrong=project.copy({'company_id':other.id})
        with self.assertRaises((ValidationError,AccessError)):
            request.write({'vataga_project_account_id':wrong.id})
        invalid=project.copy({'plan_id':self.env.ref('analytic_vataga.account_analytic_plan_budget').id})
        with self.assertRaises(ValidationError):
            request.write({'vataga_project_account_id':invalid.id})

    def test_without_project_and_other_approval_types_keep_native_preparation(self):
        request,order=self.original()
        if 'project_account_id' in order._fields:
            self.assertFalse(order.project_account_id)
        self.assertFalse(request.vataga_project_account_id)
