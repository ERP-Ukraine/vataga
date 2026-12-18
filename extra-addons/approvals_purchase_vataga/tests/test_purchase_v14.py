"""Execute only on an isolated licensed Enterprise/ERP-UA test database."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged, new_test_user

from .common import PurchaseApprovalCase


@tagged('post_install', '-at_install', 'vataga_purchase')
class TestPurchaseV14(PurchaseApprovalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.approval_admin = new_test_user(cls.env, login='vataga_v14_admin',
                                          groups='base.group_user,approvals.group_approval_manager')

    def test_registry_progress_sorting_is_advertised_to_native_list(self):
        names = ['vataga_payment_status', 'vataga_receipt_status',
                 'vataga_planned_receipt_date', 'vataga_payment_date']
        lines = self.env['approval.product.line'].with_user(self.buyer)
        self.assertTrue(all(item['sortable'] for item in lines.with_context(
            vataga_purchase_registry=True).fields_get(names, ['sortable']).values()))
        # Native JS view_service passes only lang/*_view_ref to get_views.
        self.assertTrue(all(item['sortable'] for item in lines.fields_get(names, ['sortable']).values()))

    def test_erpu_posted_prebill_advance_and_latest_actual_payment_date(self):
        orders = self.env['purchase.order']
        if 'advance_move_line_ids' not in orders._fields:
            self.skipTest('Requires actual ERP-UA advance addon; standard Enterprise is insufficient')
        self.add_vendor()
        request = self.approve(self.request())
        request.with_user(self.buyer).action_create_purchase_orders()
        line = request.product_line_ids
        order = line.purchase_order_line_id.order_id
        company = order.company_id
        bank_account = self.env['account.account'].create({
            'name': 'TEST V14 advance bank', 'code': 'V14ADV01',
            'account_type': 'asset_cash', 'company_id': company.id})
        outstanding = self.env['account.account'].create({
            'name': 'TEST V14 outstanding advance', 'code': 'V14ADV02',
            'account_type': 'asset_current', 'reconcile': True, 'company_id': company.id})
        bank = self.env['account.journal'].create({
            'name': 'TEST V14 advances', 'code': 'V14AD', 'type': 'bank',
            'company_id': company.id, 'default_account_id': bank_account.id})
        method = bank.outbound_payment_method_line_ids.filtered(lambda m: m.code == 'manual')[:1]
        method.payment_account_id = outstanding
        for fraction, day, expected in [(0.25, '2026-12-17', 'partial'), (0.75, '2026-12-18', 'in_payment')]:
            payment = self.env['account.payment'].create({
                'payment_type': 'outbound', 'partner_type': 'supplier',
                'partner_id': order.partner_id.id, 'amount': order.amount_total * fraction,
                'date': day, 'currency_id': order.currency_id.id, 'journal_id': bank.id,
                'payment_method_line_id': method.id, 'ref': 'TEST V14 prebill advance',
            })
            counterpart = payment.move_id.line_ids.filtered(lambda item: item.account_id == payment.destination_account_id)
            counterpart.write({'linked_purchase_order_id': order.id})
            payment.action_post()
            self.env.flush_all()
            order.invalidate_recordset(['advance_move_line_ids'])
            line.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
            self.assertFalse(order.invoice_ids)
            self.assertEqual(line.vataga_payment_status, expected)
            self.assertEqual(str(line.vataga_payment_date), day)
        # The same optional chain must never grant accounting read access.
        hidden = line.with_user(self.owner)
        hidden.invalidate_recordset(['vataga_payment_status', 'vataga_payment_date'])
        self.assertFalse(hidden.vataga_payment_status)
        self.assertFalse(hidden.vataga_payment_date)

    def test_archive_preserves_approved_history_lines_and_purchase_links(self):
        self.add_vendor()
        request = self.approve(self.request())
        request.with_user(self.buyer).action_create_purchase_orders()
        line = request.product_line_ids
        purchase = line.purchase_order_line_id
        request.with_user(self.approval_admin).action_archive()
        self.assertFalse(request.active)
        self.assertEqual(request.product_line_ids, line)
        self.assertEqual(line.purchase_order_line_id, purchase)
        self.assertTrue(request.vataga_rfq_created)
        self.assertFalse(self.env['approval.request'].search([('id', '=', request.id)]))
        registry = self.env['approval.product.line'].with_context(vataga_purchase_registry=True)
        self.assertFalse(registry.search([('id', '=', line.id)]))
        self.assertEqual(registry.with_context(active_test=False).search([('id', '=', line.id)]), line)
        names = ['vataga_payment_status', 'vataga_receipt_status', 'vataga_planned_receipt_date', 'vataga_payment_date']
        line.invalidate_recordset(names)
        visible_history = line.with_context(vataga_purchase_registry=True, active_test=False).read(names)
        line.invalidate_recordset(names)
        self.assertEqual(line.with_context(vataga_purchase_registry=True, active_test=True).read(names), visible_history)
        purchase.order_id.invalidate_recordset(['vataga_approval_request_ids'])
        self.assertIn(request, purchase.order_id.vataga_approval_request_ids)
        request.with_user(self.approval_admin).action_unarchive()
        self.assertTrue(request.active)
        with self.assertRaises(UserError):
            request.with_user(self.buyer).action_create_purchase_orders()
        with self.assertRaises(UserError):
            line.with_user(self.approval_admin).unlink()

    def test_owner_and_buyer_cannot_archive_even_their_draft(self):
        for user in (self.owner, self.catalog_buyer):
            request = self.request(user=user)
            with self.assertRaises(AccessError):
                request.with_user(user).action_archive()

    def test_inline_new_row_accepts_empty_computed_supplier_and_audits_comment(self):
        request = self.request(product_line_ids=[])
        request.with_user(self.owner).write({'product_line_ids': [Command.create({
            **self.line_values(), 'vataga_supplier_id': False,
            'vataga_comment': 'TEST inline comment',
        })]})
        self.assertEqual(request.product_line_ids.vataga_comment, 'TEST inline comment')
        self.assertFalse(request.product_line_ids.vataga_selected_supplier_id)
        self.assertTrue(request.message_ids.filtered(lambda m: 'TEST inline comment' in str(m.body)))
        with self.assertRaises(AccessError):
            request.with_user(self.owner).write({'product_line_ids': [Command.create({
                **self.line_values(), 'vataga_supplier_id': self.vendor.id,
            })]})

    def test_comment_add_edit_clear_audit_any_status_without_unlocking_terms(self):
        self.add_vendor()
        request = self.approve(self.request())
        request.with_user(self.buyer).action_create_purchase_orders()
        line = request.product_line_ids
        before = request.message_ids
        for user, text in [(self.owner, 'TEST owner comment'),
                           (self.catalog_buyer, 'TEST buyer comment'), (self.approval_admin, False)]:
            line.with_user(user).write({'vataga_comment': text})
            self.assertEqual(line.vataga_comment, text)
        notes = request.message_ids - before
        self.assertEqual(len(notes), 3)
        self.assertEqual(set(notes.author_id.ids), {self.owner.partner_id.id,
                         self.catalog_buyer.partner_id.id, self.approval_admin.partner_id.id})
        with self.assertRaises((AccessError, UserError)):
            line.with_user(self.catalog_buyer).write({'quantity': 300})
        with self.assertRaises((AccessError, UserError)):
            line.with_user(self.owner).write({'vataga_comment': 'TEST', 'quantity': 300})
        self.assertEqual(line.quantity, 2)

    def test_o2m_metadata_update_cannot_delete_reparent_or_edit_agreed_quantity(self):
        request = self.approve(self.request())
        line = request.product_line_ids
        request.with_user(self.catalog_buyer).write({'product_line_ids': [
            Command.update(line.id, {'vataga_comment': 'TEST x2many'})]})
        self.assertEqual(line.vataga_comment, 'TEST x2many')
        with self.assertRaises((AccessError, UserError)):
            request.with_user(self.catalog_buyer).write({'product_line_ids': [
                Command.update(line.id, {'quantity': 500})]})
        other = self.request()
        with self.assertRaises(AccessError):
            request.with_user(self.catalog_buyer).write({'product_line_ids': [
                Command.update(other.product_line_ids.id, {'vataga_comment': 'TEST forged'})]})

    def test_supplier_selection_reuses_prices_and_never_changes_supplierinfo(self):
        self.add_vendor()
        other = self.env['res.partner'].create({'name': 'TEST second seller', 'supplier_rank': 1})
        self.add_vendor(partner=other, price=27)
        infos = self.product.seller_ids.read(['partner_id', 'price', 'min_qty', 'currency_id'])
        request = self.approve(self.request())
        line = request.product_line_ids.with_user(self.catalog_buyer)
        line.write({'vataga_supplier_id': other.id})
        self.assertEqual(line._vataga_seller().partner_id, other)
        request.with_user(self.catalog_buyer).action_create_purchase_orders()
        po = line.purchase_order_line_id.order_id
        self.assertEqual(po.partner_id, other)
        self.assertEqual(line.purchase_order_line_id.price_unit, 27)
        self.assertEqual(self.product.seller_ids.read(['partner_id', 'price', 'min_qty', 'currency_id']), infos)
        with self.assertRaises(AccessError):
            line.write({'vataga_supplier_id': self.vendor.id})

    def test_unpriced_selected_supplier_blocks_with_same_line_and_button_reason(self):
        self.add_vendor()
        request = self.approve(self.request())
        unpriced = self.env['res.partner'].create({'name': 'TEST unpriced supplier', 'supplier_rank': 1})
        line = request.product_line_ids.with_user(self.catalog_buyer)
        line.write({'vataga_supplier_id': unpriced.id})
        request = request.with_user(self.catalog_buyer)
        self.assertTrue(line.vataga_rfq_issue)
        self.assertEqual(line.vataga_rfq_issue, request.vataga_rfq_block_reason)
        self.assertFalse(request.vataga_can_create_rfq)
        self.assertFalse(self.product.seller_ids.filtered(lambda s: s.partner_id == unpriced))

    def test_fresh_request_copy_preserves_terms_not_procurement_or_approval_history(self):
        self.add_vendor()
        request = self.request(lines=[self.line_values(vataga_comment='TEST copied comment')])
        self.approve(request)
        request.product_line_ids.with_user(self.catalog_buyer).write({'vataga_supplier_id': self.vendor.id})
        request.with_user(self.buyer).action_create_purchase_orders()
        before_lines = request.product_line_ids
        before_po = before_lines.purchase_order_line_id
        copy = request.with_user(self.catalog_buyer).copy()
        self.assertNotEqual(copy.vataga_number, request.vataga_number)
        self.assertEqual(copy.request_owner_id, self.catalog_buyer)
        self.assertEqual(copy.request_status, 'new')
        self.assertFalse(copy.vataga_approved_once or copy.vataga_rfq_created)
        self.assertFalse(copy.product_line_ids.purchase_order_line_id)
        self.assertFalse(copy.product_line_ids.vataga_selected_supplier_id)
        self.assertFalse(copy.product_line_ids.vataga_approval_recorded)
        self.assertEqual(copy.product_line_ids.vataga_comment, 'TEST copied comment')
        self.assertEqual(copy.product_line_ids.quantity, before_lines.quantity)
        self.assertEqual(request.product_line_ids, before_lines)
        self.assertEqual(before_lines.purchase_order_line_id, before_po)

    def test_registry_has_no_false_status_when_no_purchase(self):
        line = self.request().product_line_ids
        self.assertFalse(line.vataga_payment_status)
        self.assertFalse(line.vataga_receipt_status)
        self.assertFalse(line.vataga_payment_date)
        self.assertFalse(line.vataga_planned_receipt_date)

    def test_ordinary_owner_can_copy_without_analytic_or_purchase_manager_role(self):
        request = self.request()
        copy = request.with_user(self.owner).copy()
        self.assertEqual(copy.request_owner_id, self.owner)
        self.assertNotEqual(copy.vataga_number, request.vataga_number)
        self.assertEqual(copy.request_status, 'new')

    def test_copy_clears_only_inactive_employee_preserves_compatible_employee_and_source(self):
        inactive = self.env['hr.employee'].create({'name': 'TEST former employee', 'company_id': self.company.id})
        active = self.env['hr.employee'].create({'name': 'TEST active employee', 'company_id': self.company.id})
        source = self.request(x_studio_iniciation=inactive.id, x_studio_who_recived=active.id)
        inactive.active = False
        # Deliberately no explicit flush: the public employee SQL view must
        # observe source-table changes made earlier in the same transaction.
        copy = source.with_user(self.owner).copy()
        self.assertFalse(copy.x_studio_iniciation)
        self.assertEqual(copy.x_studio_who_recived, active)
        self.assertEqual(source.x_studio_iniciation, inactive)
        self.assertEqual(source.product_line_ids.quantity, copy.product_line_ids.quantity)

    def test_supplier_two_vendors_native_grouping_repeat_and_project_scope(self):
        self.add_vendor()
        other = self.env['res.partner'].create({'name': 'TEST other grouping vendor', 'supplier_rank': 1})
        self.add_vendor(partner=other, price=21)
        request = self.approve(self.request(lines=[self.line_values(), self.line_values()]))
        request.product_line_ids[0].with_user(self.catalog_buyer).write({'vataga_supplier_id': self.vendor.id})
        request.product_line_ids[1].with_user(self.catalog_buyer).write({'vataga_supplier_id': other.id})
        request.with_user(self.catalog_buyer).action_create_purchase_orders()
        self.assertEqual(request.purchase_order_count, 2)
        self.assertEqual(set(request.product_line_ids.purchase_order_line_id.order_id.partner_id.ids), {self.vendor.id, other.id})
        with self.assertRaises(UserError):
            request.with_user(self.catalog_buyer).action_create_purchase_orders()
