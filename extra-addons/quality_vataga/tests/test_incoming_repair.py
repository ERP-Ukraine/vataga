from uuid import uuid4
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .test_incoming_stock import IncomingStockFixture


@tagged('post_install', '-at_install', 'incoming_repair')
class TestIncomingRepair(IncomingStockFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.point = cls.env['quality.point'].create({
            'title': 'Repair mandatory visual', 'x_control_stage': 'incoming',
            'picking_type_ids': [Command.set(cls.warehouse.in_type_id.ids)],
            'product_ids': [Command.set(cls.product.ids)],
            'test_type_id': cls.env['quality.point.test_type'].search([('technical_name', '=', 'passfail')], limit=1).id,
            'team_id': cls.env['quality.alert.team'].search([], limit=1).id,
            'visual_sample_control_required': True, 'incoming_sample_size': 1, 'incoming_acceptance_policy': 'all_pass'})

    def _bad_repair_hold(self, qty=5, good=0, lot=None):
        picking, hold = self._receipt(qty, lot=lot)
        # Actual initial matrix FAIL, never changed by the repair attempt.
        hold.check_ids.sample_ids.write({'visual_result': 'no'})
        hold.check_ids.do_fail()
        hold._inspect(good, qty - good, 'Actual complete incoming inspection', uuid4().hex)
        return picking, hold

    def _repair(self, hold, qty=None):
        claim = hold._claim_incoming_quantity('repair', 'bad', qty or hold.bad_qty, 'A-R physical rework', uuid4().hex)
        claim.action_execute()
        return claim, claim.repair_id

    def _done(self, repair):
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def _results(self, claim, good_pieces):
        for check in claim.repair_check_ids:
            passed = check.incoming_repair_piece in good_pieces
            check.sample_ids.write({'visual_result': 'yes' if passed else 'no'})
            (check.do_pass if passed else check.do_fail)()

    def test_AR01_full_repair_pass_native_stock_and_original_fail(self):
        picking, hold = self._bad_repair_hold()
        original = hold.check_ids
        claim, repair = self._repair(hold)
        self._done(repair)
        self.assertEqual(self._quantity(hold.location_id), 5)
        self.assertFalse(claim.repair_check_ids[:1].get_measurement_matrix_data()['manual_samples'])
        self.assertEqual(repair.move_id.location_id, repair.move_id.location_dest_id)
        self._results(claim, {1, 2, 3, 4, 5})
        claim.action_execute()
        self.assertEqual((hold.released_qty, hold.remaining_qty), (5, 0))
        self.assertEqual(self._quantity(hold.destination_id), 5)
        self.assertEqual(original.quality_state, 'fail')
        self.assertTrue(all(check.operation_product_quantity == 1 for check in claim.repair_check_ids))
        self.assertEqual(claim.operation_id.picking_id.move_line_ids, claim.operation_id.move_id.move_line_ids)
        self.assertEqual(claim.operation_id.move_id.move_orig_ids, picking.move_ids)

    def test_AR02_AR05_failed_repair_new_decision_and_new_attempt(self):
        _picking, hold = self._bad_repair_hold(2)
        first, repair = self._repair(hold)
        self._done(repair)
        self._results(first, set())
        first.action_execute()
        self.assertEqual((first.state, hold.remaining_qty, hold._available_incoming_quantity('bad')), ('executed', 2, 2))
        self.assertFalse(first.operation_id)
        second, repair2 = self._repair(hold)
        self._done(repair2)
        self._results(second, {1, 2})
        second.action_execute()
        self.assertFalse(first.repair_check_ids & second.repair_check_ids)
        self.assertTrue(all(check.quality_state == 'fail' for check in first.repair_check_ids))
        self.assertEqual(self._quantity(hold.destination_id), 2)

    def test_AR03_AR04_partial_repair_partial_pass_and_bad_available(self):
        _picking, hold = self._bad_repair_hold(5)
        claim, repair = self._repair(hold, 3)
        self.assertEqual(hold._available_incoming_quantity('bad'), 2)
        self._done(repair)
        self._results(claim, {1, 3})
        claim.action_execute()
        self.assertEqual((claim.repair_good_qty, claim.repair_bad_qty), (2, 1))
        self.assertEqual((hold.released_qty, hold.remaining_qty, hold.bad_qty), (2, 3, 3))
        returned = hold._claim_incoming_quantity('return', 'bad', 3, 'Repeat FAIL plus unrepaired', uuid4().hex)
        returned.action_execute()
        self.assertEqual((hold.returned_qty, hold.remaining_qty), (3, 0))

    def test_AR06_before_done_or_pending_qc_cannot_release(self):
        _picking, hold = self._bad_repair_hold(2)
        claim, repair = self._repair(hold)
        for action in (lambda: claim.action_execute(), lambda: repair.action_repair_done()):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                action()
        with self.assertRaises(AccessError):
            hold._execute('release', 'bad', 2, 'Forged release', 'repair:%s' % claim.id)
        self._done(repair)
        first = claim.repair_check_ids[:1]
        first.sample_ids.write({'visual_result': 'yes'})
        first.do_pass()
        with self.assertRaises(UserError):
            claim.action_execute()
        self.assertEqual(self._quantity(hold.location_id), 2)
        self.assertFalse(hold.operation_ids)

    def test_AR07_claims_do_not_overlap_scrap_and_legacy_return(self):
        _picking, hold = self._bad_repair_hold(3)
        claim, _repair = self._repair(hold, 2)
        with self.assertRaises(UserError):
            hold._claim_incoming_quantity('scrap', 'bad', 2, 'Overlaps repair', uuid4().hex)
        with self.assertRaises(UserError):
            hold._execute('return', 'bad', 2, 'Legacy overlaps repair', uuid4().hex)
        other = hold._claim_incoming_quantity('scrap', 'bad', 1, 'Unclaimed third unit', uuid4().hex)
        other.action_execute()
        self.assertEqual((hold.scrapped_qty, hold.remaining_qty), (1, 2))
        self.assertEqual(claim.state, 'confirmed')

    def test_AR08_repeat_done_qc_and_release_are_idempotent(self):
        _picking, hold = self._bad_repair_hold(2)
        claim, repair = self._repair(hold)
        with self.assertRaises(UserError):
            claim.action_execute()  # Still unfinished; cannot execute a release.
        self.assertEqual(len(self.env['repair.order'].search([(LINK, '=', claim.id)])), 1)
        self._done(repair)
        move = repair.move_id
        checks = claim.repair_check_ids
        repair.action_repair_done()
        self.assertEqual((repair.move_id, claim.repair_check_ids), (move, checks))
        self._results(claim, {1, 2})
        claim.action_execute()
        operation = claim.operation_id
        claim.action_execute()
        self.assertEqual((len(hold.operation_ids), claim.operation_id), (1, operation))
        self.assertEqual(self._quantity(hold.destination_id), 2)

    def test_AR11_mixed_good_return_scrap_deviation_repair_and_other_balance(self):
        self.env.user.groups_id |= self.env.ref('quality.group_quality_manager')
        constructor = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Isolated A-R11 constructor', 'login': uuid4().hex,
            'groups_id': [Command.set([self.env.ref('base.group_user').id])]})
        category = self.env['approval.category'].create({
            'name': 'A-R11 existing native approval', 'company_id': self.env.company.id,
            'approval_minimum': 1, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': constructor.id, 'required': True,
                                             'quality_incoming_role': 'constructor'})]})
        self.point.incoming_deviation_category_id = category
        _picking, hold = self._bad_repair_hold(7, good=2)
        hold._execute('release', 'good', 2, 'Original actual good', uuid4().hex)
        returned = hold._claim_incoming_quantity('return', 'bad', 1, 'Return1', uuid4().hex)
        scrap = hold._claim_incoming_quantity('scrap', 'bad', 1, 'Scrap1', uuid4().hex)
        deviation = hold._claim_incoming_quantity('deviation', 'bad', 1, 'Approved deviation1', uuid4().hex)
        repair_claim, repair = self._repair(hold, 1)
        manual = hold._claim_incoming_quantity('other', 'bad', 1, 'Manual1 remains isolated', uuid4().hex)
        self.assertEqual(hold._available_incoming_quantity('bad'), 0)
        deviation.action_send_deviation()
        deviation.deviation_request_id.with_user(constructor).action_approve()
        deviation.action_execute()
        returned.action_execute()
        scrap.action_execute()
        self._done(repair)
        self._results(repair_claim, {1})
        repair_claim.action_execute()
        self.assertEqual((hold.received_qty, hold.released_qty, hold.returned_qty,
                          hold.scrapped_qty, hold.remaining_qty), (7, 4, 1, 1, 1))
        self.assertEqual((self._quantity(hold.destination_id), self._quantity(hold.location_id)), (4, 1))
        self.assertEqual(manual.state, 'confirmed')
        self.assertEqual(hold.check_ids.quality_state, 'fail')

    def test_only_assigned_native_stock_executor_can_finish_repair(self):
        _picking, hold = self._bad_repair_hold(1)
        claim, repair = self._repair(hold)
        stranger = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Isolated repair wrong executor', 'login': uuid4().hex,
            'groups_id': [Command.set([self.env.ref('base.group_user').id,
                                      self.env.ref('stock.group_stock_user').id])]})
        with self.assertRaises(AccessError):
            repair.with_user(stranger).action_validate()
        self.assertEqual((repair.state, claim.state), ('draft', 'confirmed'))

    def test_AR09_cancel_unfinished_repair_with_reason_releases_claim(self):
        _picking, hold = self._bad_repair_hold(2)
        claim, repair = self._repair(hold)
        repair.action_validate()
        repair.action_repair_start()
        with self.assertRaises(UserError):
            repair.action_repair_cancel()
        claim._cancel_claim('Actual repair not completed; supplier return instead')
        self.assertEqual((repair.state, claim.state), ('cancel', 'cancelled'))
        self.assertFalse(claim.repair_check_ids)
        self.assertEqual(hold._available_incoming_quantity('bad'), 2)
        self.assertFalse(hold.operation_ids)
        with self.assertRaises(UserError):
            repair.action_repair_cancel_draft()

    def test_AR10_serial_identity_and_no_reservation(self):
        self.product.tracking = 'serial'
        lot = self.env['stock.lot'].create({'name': 'A-R-SN', 'product_id': self.product.id, 'company_id': self.env.company.id})
        _picking, hold = self._bad_repair_hold(1, lot=lot)
        claim, repair = self._repair(hold)
        self._done(repair)
        self.assertEqual(repair.move_id.move_line_ids.lot_id, lot)
        self._results(claim, {1})
        claim.action_execute()
        self.assertEqual(claim.operation_id.move_id.move_line_ids.lot_id, lot)
        self.assertEqual(self._quantity(hold.destination_id, lot=lot), 1)
        self.assertFalse(sum(self.env['stock.quant'].search([('lot_id', '=', lot.id)]).mapped('reserved_quantity')))
        self.assertEqual(hold.check_ids.quality_state, 'fail')

    def test_repair_multiple_qcp_require_same_explicit_piece_not_row_order(self):
        self.point.copy({'title': 'Second mandatory repair QCP'})
        _picking, hold = self._bad_repair_hold(3)
        claim, repair = self._repair(hold)
        self._done(repair)
        checks = claim.repair_check_ids
        self.assertEqual(len(checks), 6)
        for check in reversed(checks):
            # One unit passes both, each other unit fails a different QCP.
            passed = check.incoming_repair_piece == 1 or (
                check.incoming_repair_piece == 2 and check.point_id == self.point) or (
                check.incoming_repair_piece == 3 and check.point_id != self.point)
            check.sample_ids.write({'visual_result': 'yes' if passed else 'no'})
            (check.do_pass if passed else check.do_fail)()
        claim.action_execute()
        self.assertEqual((claim.repair_good_qty, claim.repair_bad_qty), (1, 2))
        self.assertEqual((hold.released_qty, hold.remaining_qty), (1, 2))

    def test_repair_direct_rpc_source_state_and_move_tampering_denied(self):
        _picking, hold = self._bad_repair_hold(2)
        claim, repair = self._repair(hold)
        for values in ({'state': 'done'}, {'product_qty': 5}, {'lot_id': False},
                       {'location_id': hold.destination_id.id}, {'quality_incoming_disposition_id': False}):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                repair.write(values)
        for values in ({'quality_incoming_disposition_id': claim.id}, {}):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                self.env['repair.order'].with_context(default_quality_incoming_disposition_id=claim.id).create(values)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['quality.check'].with_context(default_incoming_repair_disposition_id=claim.id).create({'point_id': self.point.id})
        self._done(repair)
        with self.assertRaises(AccessError):
            repair.move_id.write({'repair_id': False})
        with self.assertRaises(UserError):
            claim._cancel_claim('Too late after done')
        self._results(claim, {1, 2})
        with self.assertRaises(UserError):
            claim.repair_check_ids.write({'quality_state': 'none'})

    def test_native_unrelated_repair_and_mixed_recordset_boundary(self):
        _picking, hold = self._bad_repair_hold(1)
        _claim, managed = self._repair(hold)
        product = self.env['product.product'].create({'name': 'Ordinary native Repair', 'type': 'product'})
        self.env['stock.quant']._update_available_quantity(product, hold.destination_id, 1)
        ordinary = self.env['repair.order'].create({'product_id': product.id, 'product_qty': 1,
            'picking_type_id': managed.picking_type_id.id, 'location_id': hold.destination_id.id})
        for action in ((managed | ordinary).action_validate, (ordinary | managed).action_repair_start):
            with self.assertRaises(UserError):
                action()
        self.assertEqual((managed.state, ordinary.state), ('draft', 'draft'))
        self._done(ordinary)
        self.assertFalse(ordinary.quality_incoming_disposition_id)
        self.assertEqual(self._quantity(hold.destination_id, product=product), 1)

    def test_done_and_new_qc_are_atomic_if_QC_creation_fails(self):
        _picking, hold = self._bad_repair_hold(2)
        claim, repair = self._repair(hold)
        repair.action_validate()
        repair.action_repair_start()
        with patch.object(type(claim), '_create_repair_checks', side_effect=UserError('Isolated QC failure')):
            with self.assertRaisesRegex(UserError, 'Isolated QC failure'):
                repair.action_repair_end()
        self.assertEqual(repair.state, 'under_repair')
        self.assertFalse(repair.move_id)
        self.assertFalse(claim.repair_check_ids)
        self.assertEqual(self._quantity(hold.location_id), 2)

    def test_repair_release_key_cannot_be_preoccupied_by_legacy_good_release(self):
        _picking, hold = self._bad_repair_hold(3, good=1)
        claim, _repair = self._repair(hold, 2)
        with self.assertRaises(AccessError):
            hold._execute('release', 'good', 1, claim.reason, 'repair:%s' % claim.id)
        self.assertFalse(hold.operation_ids)
        hold._execute('release', 'good', 1, 'Normal good release remains valid', uuid4().hex)
        self.assertEqual((hold.released_qty, hold.remaining_qty), (1, 2))

    def test_native_qc_checked_by_actor_stamp_is_not_a_source_change(self):
        _picking, hold = self._bad_repair_hold(2)
        claim, repair = self._repair(hold)
        self._done(repair)
        for check in claim.repair_check_ids:
            check.sample_ids.write({'visual_result': 'yes'})
            # Native Enterprise do_pass/do_fail records the actual checked-by
            # user together with the result; the declared EE base does not.
            check.write({'quality_state': 'pass', 'user_id': self.env.uid})
        self.assertEqual(claim.repair_check_ids.user_id, self.env.user)
        claim.action_execute()
        self.assertEqual((hold.released_qty, self._quantity(hold.destination_id)), (2, 2))

    def test_repair_qc_cannot_forge_or_clear_checked_by_history(self):
        _picking, hold = self._bad_repair_hold(1)
        claim, repair = self._repair(hold)
        self._done(repair)
        check = claim.repair_check_ids
        stranger = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Isolated foreign QC actor', 'login': uuid4().hex,
            'groups_id': [Command.set([self.env.ref('base.group_user').id])]})
        check.sample_ids.write({'visual_result': 'no'})
        with self.assertRaises(AccessError):
            check.write({'quality_state': 'fail', 'user_id': stranger.id})
        check.write({'quality_state': 'fail', 'user_id': self.env.uid})
        with self.assertRaises(AccessError):
            check.write({'user_id': False})
        self.assertEqual(check.user_id, self.env.user)
        self.assertEqual(check.quality_state, 'fail')


LINK = 'quality_incoming_disposition_id'
