from uuid import uuid4
from unittest.mock import patch

from odoo import Command
from lxml import etree
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from .test_incoming_stock import IncomingStockFixture
from ..models.incoming_hold import incoming_context


@tagged('post_install', '-at_install', 'incoming_deviation')
class TestIncomingDeviation(IncomingStockFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('quality.group_quality_manager')
        user_env = cls.env(context=dict(cls.env.context, no_reset_password=True))
        cls.constructor = new_test_user(user_env, login='incoming_constructor', groups='base.group_user')
        cls.gqar = new_test_user(user_env, login='incoming_gqar', groups='base.group_user')
        cls.outsider = new_test_user(user_env, login='incoming_outsider', groups='base.group_user')
        cls.category = cls.env['approval.category'].create({
            'name': 'Incoming deviation isolated route', 'company_id': cls.env.company.id,
            'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True, 'quality_incoming_role': role})
                             for user, role in ((cls.constructor, 'constructor'), (cls.gqar, 'gqar'))]})
        cls.point = cls.env['quality.point'].create({
            'title': 'Incoming deviation explicit plan', 'company_id': cls.env.company.id,
            'x_control_stage': 'incoming', 'incoming_deviation_category_id': cls.category.id})

    def _case(self, quantity=5, good=0, **kwargs):
        _picking, hold = self._receipt(quantity, **kwargs)
        hold._report_failure('Confirmed original FAIL')
        hold._inspect(good, quantity - good, 'Full actual inspection', str(uuid4()))
        hold.with_context(incoming_context(self.env)).write({'required_point_ids': [Command.set(self.point.ids)]})
        return hold

    def _claim(self, hold, quantity=2):
        return hold._claim_incoming_quantity('deviation', 'bad', quantity, 'Explicit deviation reason', str(uuid4()))

    def _request(self, claim):
        claim.action_send_deviation()
        return claim.deviation_request_id

    def _approve_all(self, request):
        for user in (self.constructor, self.gqar):
            if user in request.approver_ids.user_id:
                request.with_user(user).action_approve()

    def test_both_roles_one_vote_insufficient_native_partial_release(self):
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        self.assertFalse(self.constructor.has_group('quality_vataga.group_quality_board_approval'))
        with self.assertRaises(UserError):
            claim.action_execute()
        request.with_user(self.constructor).action_approve()
        with self.assertRaises(UserError):
            claim.action_execute()
        self.assertFalse(hold.operation_ids)

        self.assertEqual(self._quantity(hold.location_id), 5)
        request.with_user(self.gqar).action_approve()
        claim.action_execute()
        operation = claim.operation_id
        self.assertEqual((operation.kind, operation.bucket, operation.quantity), ('release', 'bad', 2))
        self.assertEqual((self._quantity(hold.location_id), self._quantity(hold.destination_id)), (3, 2))
        self.assertEqual(operation.move_id.move_line_ids.location_id, hold.location_id)
        self.assertEqual(operation.move_id.move_line_ids.state, 'done')
        self.assertTrue(hold._has_failure())
        claim.action_execute()
        self.assertEqual(claim.operation_id, operation)
        self.assertEqual(len(hold.operation_ids), 1)

    def test_route_configuration_does_not_grant_quality_manager_or_stock(self):
        self.assertFalse(self.constructor.has_group('quality.group_quality_manager'))
        self.assertFalse(self.constructor.has_group('stock.group_stock_user'))
        with self.assertRaises(AccessError):
            self.point.with_user(self.constructor).write({'incoming_deviation_category_id': False})
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        self._approve_all(request)
        with self.assertRaises(AccessError):
            claim.with_user(self.constructor).action_execute()
        self.assertFalse(hold.operation_ids)

    def test_constructor_only_and_gqar_only_mixed_good_deviation_scrap(self):
        for index, selected in enumerate((self.constructor, self.gqar)):
            with self.subTest(role=selected.login):
                self.category.approver_ids.filtered(lambda row: row.user_id != selected).unlink()
                self.category.approval_minimum = 1
                hold = self._case(good=3)
                hold._execute('release', 'good', 3, 'Good inspected', str(uuid4()))
                claim = self._claim(hold, 1)
                request = self._request(claim)
                request.with_user(selected).action_approve()
                claim.action_execute()
                scrap = hold._claim_incoming_quantity('scrap', 'bad', 1, 'Remaining bad', str(uuid4()))
                scrap.action_execute()
                self.assertEqual((hold.released_qty, hold.scrapped_qty, hold.remaining_qty), (4, 1, 0))
                self.assertEqual((self._quantity(hold.location_id), self._quantity(hold.destination_id)), (0, 4 * (index + 1)))
                self.assertTrue(hold._has_failure())
                self.category.approver_ids = [Command.clear()] + [Command.create({
                    'user_id': user.id, 'required': True, 'quality_incoming_role': role})
                    for user, role in ((self.constructor, 'constructor'), (self.gqar, 'gqar'))]
                self.category.approval_minimum = 2

    def test_refusal_reason_cancels_claim_without_stock_preserves_votes(self):
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        request.with_user(self.constructor).action_approve()
        self.assertEqual(request.with_user(self.gqar).action_refuse()['res_model'], 'quality.mrb.return')
        wizard = self.env['quality.mrb.return'].with_user(self.gqar).create({
            'request_id': request.id, 'mode': 'refuse', 'reason': ' '})
        with self.assertRaises(UserError):
            wizard.action_confirm()
        wizard.reason = 'GQAR explicitly refuses this scope'
        wizard.action_confirm()
        self.assertEqual(claim.state, 'cancelled')
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertEqual(request.approver_ids.filtered(lambda row: row.user_id == self.constructor).status, 'approved')
        self.assertEqual(request.approver_ids.filtered(lambda row: row.user_id == self.gqar).status, 'refused')
        self.assertFalse(hold.operation_ids)
        self.assertEqual(hold._available_incoming_quantity('bad'), 5)
        revised = self._claim(hold)
        new_request = self._request(revised)
        self.assertNotEqual(new_request, request)
        self.assertTrue(all(row.status == 'pending' for row in new_request.approver_ids))
        with self.assertRaises(UserError):
            claim.action_execute()

    def test_route_change_revoke_restore_never_revives_old_permission(self):
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        self._approve_all(request)
        self.point.incoming_deviation_category_id = False
        self.assertEqual(claim.state, 'cancelled')
        self.point.incoming_deviation_category_id = self.category
        with self.assertRaises(UserError):
            claim.action_execute()
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertFalse(hold.operation_ids)

    def test_category_role_membership_and_policy_changes_revoke(self):
        for change in ('role', 'required', 'minimum'):
            hold = self._case()
            claim = self._claim(hold)
            request = self._request(claim)
            self._approve_all(request)
            member = self.category.approver_ids[:1]
            if change == 'role':
                old = member.quality_incoming_role
                member.quality_incoming_role = False
                member.quality_incoming_role = old
            elif change == 'required':
                member.required = False
                member.required = True
            else:
                self.category.approval_minimum = 1
                self.category.approval_minimum = 2
            self.assertEqual(claim.state, 'cancelled')
            self.assertTrue(request.quality_mrb_invalidated_at)
            with self.assertRaises(UserError):
                claim.action_execute()

    def test_foreign_votes_direct_fields_defaults_reset_and_history_denied(self):
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        row = request.approver_ids[:1]
        for operation in (
            lambda: request.with_user(self.outsider).action_approve(),
            lambda: request.with_user(self.constructor).action_approve(row),
            lambda: request.write({'quality_incoming_disposition_id': False}),
            lambda: request.write({'request_status': 'approved'}),
            lambda: request.with_context(quality_vataga_mrb=True).write({'quality_mrb_snapshot': {}}),
            lambda: row.write({'status': 'approved'}), lambda: row.unlink(),
            lambda: self.env['approval.approver'].with_context(default_request_id=request.id).create({'user_id': self.outsider.id}),
            lambda: request.action_draft(), lambda: request.action_cancel(), lambda: request.action_withdraw(),
            lambda: request.unlink(), lambda: self.category.unlink(),
            lambda: self.constructor.unlink(), lambda: claim.write({'deviation_request_id': False}),
            lambda: self.point.unlink(),
        ):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                operation()
        ordinary = self.env['approval.request'].with_context(default_quality_incoming_disposition_id=claim.id).create({
            'name': 'Ordinary request must not gain protected link', 'category_id': self.category.id})
        self.assertFalse(ordinary.quality_incoming_disposition_id)
        self.assertTrue(all(row.status == 'pending' for row in request.approver_ids))
        self.assertFalse(hold.operation_ids)

    def test_unconfigured_ambiguous_duplicate_roles_and_users_blocked(self):
        hold = self._case()
        claim = self._claim(hold)
        self.point.incoming_deviation_category_id = False
        with self.assertRaises(UserError):
            claim.action_send_deviation()
        self.point.incoming_deviation_category_id = self.category
        second = self.category.approver_ids.filtered(lambda row: row.user_id == self.gqar)
        second.quality_incoming_role = 'constructor'
        with self.assertRaises(UserError):
            claim.action_send_deviation()
        second.quality_incoming_role = 'gqar'
        second.user_id = self.constructor
        with self.assertRaises(UserError):
            claim.action_send_deviation()
        self.assertFalse(claim.deviation_request_id)
        self.assertFalse(hold.operation_ids)

    def test_no_legacy_bad_release_or_unchecked_deviation_shortcut(self):
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        self._approve_all(request)
        for context in ({}, {'quality_vataga_incoming_claim': True}, {'quality_vataga_incoming_claim': [True, claim.id]}):
            with self.assertRaises(UserError):
                hold.with_context(**context)._execute('release', 'bad', 1, 'Forged', str(uuid4()))
        with self.assertRaises(UserError):
            hold._claim_incoming_quantity('deviation', 'unchecked', 1, 'No inspection', str(uuid4()))
        with self.assertRaises(AccessError):
            claim.with_user(self.constructor).action_execute()
        self.assertFalse(hold.operation_ids)

    def test_cancellation_releases_claim_and_repeat_send_reuses_request(self):
        hold = self._case()
        claim = self._claim(hold)
        request = self._request(claim)
        claim.action_send_deviation()
        self.assertEqual(claim.deviation_request_id, request)
        claim._cancel_claim('New treatment chosen')
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertEqual(hold._available_incoming_quantity('bad'), 5)
        with self.assertRaises(UserError):
            request.with_user(self.constructor).action_approve()
        self.assertFalse(hold.operation_ids)

    def test_serial_lot_owner_and_package_are_preserved(self):
        product = self.env['product.product'].create({'name': 'Deviation serial', 'type': 'product',
                                                     'tracking': 'serial', 'quality_incoming_controlled': True})
        lot = self.env['stock.lot'].create({'name': 'Deviation single SN', 'product_id': product.id,
                                          'company_id': self.env.company.id})
        package = self.env['stock.quant.package'].create({'name': 'Deviation exact package'})
        hold = self._case(1, product=product, lot=lot, owner=self.vendor, package=package)
        claim = self._claim(hold, 1)
        request = self._request(claim)
        self._approve_all(request)
        claim.action_execute()
        line = claim.operation_id.move_id.move_line_ids
        self.assertEqual((line.lot_id, line.owner_id, line.package_id, line.result_package_id),
                         (lot, self.vendor, package, package))
        self.assertEqual((line.quantity, line.state), (1, 'done'))
        self.assertTrue(hold._has_failure())

    def test_native_wrong_destination_rolls_back_entire_deviation(self):
        hold = self._case()
        claim = self._claim(hold)
        self._approve_all(self._request(claim))
        original = type(hold)._move_line_values
        def wrong_destination(record, move, quantity):
            values = original(record, move, quantity)
            values['location_dest_id'] = self.supplier_location.id
            return values
        with patch.object(type(hold), '_move_line_values', wrong_destination):
            with self.assertRaisesRegex(UserError, 'Фактичне приймання'):
                claim.action_execute()
        self.assertEqual(claim.state, 'confirmed')
        self.assertFalse(claim.operation_id)
        self.assertFalse(hold.operation_ids)
        self.assertEqual((self._quantity(hold.location_id), self._quantity(hold.destination_id)), (5, 0))

    def test_claim_default_context_cannot_attach_existing_approval(self):
        hold = self._case()
        first = self._claim(hold, 1)
        request = self._request(first)
        self._approve_all(request)
        another = self._claim(hold.with_context(default_deviation_request_id=request.id), 1)
        self.assertFalse(another.deviation_request_id)
        with self.assertRaises(UserError):
            another.action_execute()
        self.assertFalse(hold.operation_ids)

    def test_native_approver_subview_does_not_require_inline_tree(self):
        parent = self.env.ref('approvals.approval_category_view_form')
        raw = etree.fromstring(parent.arch_db.encode())
        self.assertTrue(raw.xpath(".//field[@name='approver_ids']"))
        self.assertFalse(raw.xpath(".//field[@name='approver_ids']/tree"))
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env['ir.ui.view'].create({
                'name': 'Negative old incoming deviation parent', 'model': 'approval.category',
                'inherit_id': parent.id,
                'arch_db': '<xpath expr="//field[@name=\'approver_ids\']/tree/field[@name=\'user_id\']" position="after"><field name="required"/></xpath>'})
        actual = self.env['ir.ui.view'].search([('name', '=', 'approval.category.approver.incoming.deviation')])
        self.assertEqual(len(actual), 1)
        self.assertEqual(actual.model, 'approval.category.approver')
        self.assertEqual(actual.inherit_id, self.env.ref('approvals.approval_category_approver_view_tree'))
        self.assertTrue(actual._get_combined_arch().xpath(".//field[@name='quality_incoming_role']"))
