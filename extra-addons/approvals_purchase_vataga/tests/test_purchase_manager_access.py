"""Run only in a separate licensed EE/ERP-UA database, never shared staging."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .common import PurchaseApprovalCase


@tagged('post_install', '-at_install', 'vataga_purchase')
class TestPurchaseManagerAccess(PurchaseApprovalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.approval_admin = new_test_user(cls.env, login='vataga_access_approval_admin',
            groups='base.group_user,approvals.group_approval_manager')
        cls.operator = new_test_user(cls.env, login='vataga_access_purchaser',
            groups='base.group_user,purchase.group_purchase_manager')

    def new_request(self, missing=False):
        return self.env['approval.request'].create({
            'name': 'TEST independent purchase access', 'category_id': self.category.id,
            'product_line_ids': [Command.create(self.line_values(missing=missing))],
            'approver_ids': [Command.create({'user_id': self.approval_admin.id, 'required': True})]})

    def approved(self, missing=False):
        request = self.new_request(missing)
        request.action_confirm()
        request.with_user(self.approval_admin).action_approve()
        self.assertEqual(request.request_status, 'approved')
        return request

    def test_unassigned_manager_reads_registry_without_approvals_role_but_employee_cannot(self):
        request = self.new_request()
        self.assertFalse(self.operator.has_group('approvals.group_approval_user'))
        registry = self.env['approval.product.line'].with_user(self.operator).with_context(vataga_purchase_registry=True)
        self.assertEqual(registry.search([('approval_request_id', '=', request.id)]).ids, request.product_line_ids.ids)
        request.with_user(self.operator).read(['name', 'approver_ids'])
        self.assertFalse(self.env['approval.product.line'].with_user(self.owner).with_context(
            vataga_purchase_registry=True).search([('approval_request_id', '=', request.id)]))

    def test_purchase_role_does_not_open_nonpurchase_requests_or_lines(self):
        other = self.env['approval.request'].create({'name': 'TEST unrelated contract',
            'category_id': self.other_category.id,
            'product_line_ids': [Command.create(self.line_values())]})
        with self.assertRaises(AccessError):
            other.with_user(self.operator).read(['name'])
        with self.assertRaises(AccessError):
            other.product_line_ids.with_user(self.operator).read(['description'])

    def test_operator_cannot_approve_refuse_cancel_reset_or_delete_unassigned_request(self):
        request = self.approved()
        operator = request.with_user(self.operator)
        self.assertTrue(operator.vataga_purchase_operator_only)
        for name in ('action_confirm', 'action_approve', 'action_refuse', 'action_cancel', 'action_draft', 'action_withdraw'):
            with self.assertRaises(AccessError):
                getattr(operator, name)()
        with self.assertRaises((AccessError, UserError)):
            operator.unlink()
        with self.assertRaises(AccessError):
            operator.write({'reason': 'TEST changed agreed conditions'})
        with self.assertRaises((AccessError, UserError)):
            operator.product_line_ids.write({'quantity': 99})
        with self.assertRaises((AccessError, UserError)):
            operator.approver_ids.write({'status': 'approved'})

    def test_purchase_manager_fills_missing_product_and_creates_native_rfq(self):
        request = self.approved(missing=True).with_user(self.operator)
        wizard = self.env['approval.product.resolve.vataga'].with_user(self.operator).create({
            'line_id': request.product_line_ids.id, 'mode': 'new', 'new_product_name': 'TEST purchase manager product'})
        wizard.action_apply()
        self.assertTrue(request.product_line_ids.product_id)
        self.assertEqual(request.product_line_ids.product_id.seller_ids.partner_id, self.default_vendor)
        request.action_create_purchase_orders()
        self.assertTrue(request.vataga_rfq_created)
        self.assertEqual(request.purchase_order_count, 1)
        with self.assertRaises(UserError):
            request.action_create_purchase_orders()

    def test_admin_deletes_submitted_then_cancelled_or_returned_draft_without_rfq(self):
        for back_to_draft in (False, True):
            request = self.new_request()
            request.action_confirm()
            request = request.with_user(self.approval_admin)
            request.action_cancel()
            if back_to_draft:
                request.action_draft()
            self.assertTrue(request.vataga_can_delete)
            request.unlink()
            self.assertFalse(request.exists())

    def test_admin_cannot_delete_currently_approved_or_any_rfq_history(self):
        request = self.approved()
        self.assertFalse(request.with_user(self.approval_admin).vataga_can_delete)
        with self.assertRaises(UserError):
            request.with_user(self.approval_admin).unlink()
        self.add_vendor()
        request.with_user(self.operator).action_create_purchase_orders()
        # RFQ cancellation keeps native PO ACL requirements; use the fixture
        # administrator, then check unlink with Approvals-only authority.
        request.action_cancel()
        request.action_draft()
        with self.assertRaises(UserError):
            request.with_user(self.approval_admin).unlink()

    def test_purchase_manager_cannot_delete_someone_elses_cancelled_request(self):
        request = self.new_request()
        request.action_confirm()
        request.with_user(self.approval_admin).action_cancel()
        with self.assertRaises((AccessError, UserError)):
            request.with_user(self.operator).unlink()

    def test_approval_admin_and_assigned_approver_workflow_is_not_replaced(self):
        request = self.new_request()
        request.action_confirm()
        request = request.with_user(self.approval_admin)
        self.assertFalse(request.vataga_purchase_operator_only)
        request.action_approve()
        self.assertEqual(request.request_status, 'approved')

    def test_admin_line_deletion_preserves_whole_request_deletion(self):
        request = self.new_request()
        request.action_confirm()
        request = request.with_user(self.approval_admin)
        request.action_cancel()
        request.action_draft()
        with self.assertRaises((UserError, AccessError)):
            request.product_line_ids.with_user(self.operator).with_context(
                _vataga_request_delete=True, _vataga_delete_parent_ids=request.ids).unlink()
        lines = request.product_line_ids
        lines.unlink()
        request.unlink()
        self.assertFalse(lines.exists())

    def test_assigned_purchase_manager_keeps_workflow_but_not_condition_editing(self):
        request = self.new_request()
        request.approver_ids.unlink()
        request.write({'approver_ids': [Command.create({'user_id': self.operator.id, 'required': True})]})
        request.action_confirm()
        operator = request.with_user(self.operator)
        self.assertFalse(operator.vataga_purchase_operator_only)
        self.assertTrue(operator.vataga_purchase_terms_readonly)
        with self.assertRaises(AccessError):
            operator.write({'reason': 'TEST changed agreed reason'})
        # Assignment does not manufacture the native approver write ACL.
        with self.assertRaises(AccessError):
            operator.action_approve()
        native_actor = new_test_user(self.env, login='vataga_access_native_approver',
            groups='base.group_user,purchase.group_purchase_manager,approvals.group_approval_user')
        second = self.new_request()
        second.approver_ids.unlink()
        second.write({'approver_ids': [Command.create({'user_id': native_actor.id, 'required': True})]})
        second.action_confirm()
        second.with_user(native_actor).action_approve()
        self.assertEqual(second.request_status, 'approved')
        with self.assertRaises(AccessError):
            second.with_user(native_actor).write({'reason': 'TEST changed approved reason'})

    def test_admin_deletes_previously_approved_returned_request_without_rfq(self):
        request = self.approved().with_user(self.approval_admin)
        request.action_cancel()
        request.action_draft()
        self.assertTrue(request.vataga_approved_once)
        self.assertTrue(request.vataga_can_delete)
        request.unlink()
        self.assertFalse(request.exists())

    def test_existing_owner_can_delete_only_never_submitted_draft(self):
        request = self.env['approval.request'].with_user(self.operator).create({
            'name': 'TEST purchaser own draft', 'category_id': self.category.id,
            'product_line_ids': [Command.create(self.line_values())]})
        self.assertTrue(request.vataga_can_delete)
        request.unlink()
        self.assertFalse(request.exists())

    def test_purchase_access_remains_isolated_by_company(self):
        other_company = self.env['res.company'].create({'name': 'TEST purchase access other company'})
        category = self.category.copy({'name': 'TEST other company category', 'company_id': other_company.id})
        request = self.env['approval.request'].with_company(other_company).create({
            'name': 'TEST other company request', 'category_id': category.id,
            'product_line_ids': [Command.create({'description': 'TEST other company line',
                'vataga_product_url': 'https://example.com/company', 'quantity': 1})]})
        scoped = request.with_user(self.operator).with_context(allowed_company_ids=self.operator.company_ids.ids)
        with self.assertRaises(AccessError):
            scoped.read(['name'])
        self.assertFalse(scoped.search([('id', '=', request.id)]))
        registry = self.env['approval.product.line'].with_user(self.operator).with_context(
            vataga_purchase_registry=True, allowed_company_ids=self.operator.company_ids.ids)
        self.assertFalse(registry.search([('approval_request_id', '=', request.id)]))

    def test_admin_deletes_filled_and_missing_lines_in_every_approval_state(self):
        for state in ('new', 'pending', 'approved', 'refused', 'cancel', 'returned'):
            request = self.new_request()
            request.write({'product_line_ids': [Command.create(self.line_values(missing=True))]})
            if state != 'new': request.action_confirm()
            if state in ('approved', 'returned'): request.with_user(self.approval_admin).action_approve()
            if state == 'refused': request.with_user(self.approval_admin).action_refuse()
            if state in ('cancel', 'returned'): request.with_user(self.approval_admin).action_cancel()
            if state == 'returned': request.with_user(self.approval_admin).action_draft()
            status = request.request_status
            lines = request.product_line_ids.with_user(self.approval_admin)
            self.assertTrue(all(lines.mapped('vataga_can_delete_line')))
            self.assertEqual(lines[0].action_vataga_delete_line(), {'type': 'ir.actions.client', 'tag': 'reload'})
            self.assertTrue(self.product.exists())
            lines[1:].unlink()
            self.assertFalse(request.product_line_ids)
            self.assertEqual(request.request_status, status)
            self.assertTrue(request.exists())
            self.assertFalse(request.vataga_can_create_rfq)

    def test_admin_deletes_empty_draft_line_without_product(self):
        request = self.new_request()
        request.write({'product_line_ids': [Command.create({'quantity': 0})]})
        empty = request.product_line_ids.filtered(lambda l: not l.product_id)
        self.assertTrue(empty.with_user(self.approval_admin).vataga_can_delete_line)
        empty.with_user(self.approval_admin).unlink()
        self.assertTrue(request.product_line_ids)

    def test_admin_one2many_delete_keeps_detach_and_clear_restrictions(self):
        for command in ((2,), (3,), (5,)):
            request = self.approved().with_user(self.approval_admin)
            line = request.product_line_ids
            payload = [(command[0], line.id, 0)] if command[0] != 5 else [(5, 0, 0)]
            if command[0] == 2:
                request.write({'product_line_ids': payload})
                self.assertFalse(line.exists())
            else:
                # Native detach/clear sets the parent FK to False; preserve
                # the existing anti-transfer policy rather than leave orphans.
                with self.assertRaises(UserError):
                    request.write({'product_line_ids': payload})
                self.assertTrue(line.exists())
            self.assertTrue(self.product.exists())
            self.assertEqual(request.request_status, 'approved')
            with self.assertRaises(UserError): request.unlink()

    def test_rfq_history_protects_all_lines_and_atomic_mixed_unlink(self):
        clean = self.approved()
        processed = self.approved()
        self.add_vendor()
        processed.with_user(self.operator).action_create_purchase_orders()
        lines = (clean.product_line_ids | processed.product_line_ids).with_user(self.approval_admin)
        with self.assertRaises(UserError): lines.unlink()
        self.assertTrue(clean.product_line_ids.exists())
        self.assertFalse(processed.product_line_ids.with_user(self.approval_admin).vataga_can_delete_line)
        with self.assertRaises(UserError): processed.product_line_ids.with_user(self.approval_admin).action_vataga_delete_line()

    def test_historical_native_rfq_link_without_new_audit_marker_protects_lines(self):
        from ..internal import INTERNAL
        request = self.approved()
        self.add_vendor()
        request.with_user(self.operator).action_create_purchase_orders()
        # Isolated EE fixture only: simulate records predating our audit fields.
        request.with_context(_vataga_internal=INTERNAL).write({'vataga_rfq_created': False,
            'vataga_rfq_created_at': False, 'vataga_rfq_created_by_id': False})
        self.assertTrue(request.product_line_ids.purchase_order_line_id)
        with self.assertRaises(UserError): request.product_line_ids.with_user(self.approval_admin).unlink()

    def test_purchase_manager_cannot_use_admin_line_action_or_remove_approved_line(self):
        request = self.approved().with_user(self.operator)
        self.assertFalse(request.product_line_ids.vataga_can_delete_line)
        with self.assertRaises(AccessError): request.product_line_ids.action_vataga_delete_line()
        with self.assertRaises((AccessError, UserError)): request.product_line_ids.unlink()
        with self.assertRaises((AccessError, UserError)): request.write({'product_line_ids': [(5, 0, 0)]})
