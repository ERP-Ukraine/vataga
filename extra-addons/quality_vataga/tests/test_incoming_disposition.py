from uuid import uuid4
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .test_incoming_stock import IncomingStockFixture


@tagged('post_install', '-at_install', 'incoming_dispositions')
class TestIncomingDisposition(IncomingStockFixture):

    def test_final_qc_scrap_cannot_return_through_native_stock_move_or_line(self):
        for tracking in ('none', 'lot'):
            self.product.tracking = tracking
            lot = self.env['stock.lot']
            if tracking == 'lot':
                lot = lot.create({'name': 'AQC-FINAL-SCRAP', 'product_id': self.product.id,
                                  'company_id': self.env.company.id})
            _picking, hold = self._bad_hold(lot=lot)
            claim = self._claim(hold)
            claim.action_execute()
            scrap = claim.operation_id.scrap_id
            returned = self.env['stock.move'].create({
                'name': 'Isolated attempt to reuse finally scrapped QC goods',
                'product_id': self.product.id, 'product_uom': self.product.uom_id.id,
                'product_uom_qty': 2, 'location_id': scrap.scrap_location_id.id,
                'location_dest_id': hold.destination_id.id})
            returned._action_confirm()
            returned.move_line_ids.unlink()
            line = self.env['stock.move.line'].create({
                'move_id': returned.id, 'product_id': self.product.id,
                'product_uom_id': self.product.uom_id.id, 'lot_id': lot.id,
                'location_id': scrap.scrap_location_id.id,
                'location_dest_id': hold.destination_id.id, 'quantity': 2})
            returned.picked = True
            for post in (returned._action_done, line._action_done):
                with self.assertRaisesRegex(UserError, 'Остаточно списані'), self.env.cr.savepoint():
                    post()
            self.assertEqual(returned.state, 'confirmed')
            self.assertEqual(self._quantity(hold.destination_id, lot=lot), 0)
            self.assertEqual(self._quantity(scrap.scrap_location_id, lot=lot), 2)
            self.assertEqual(self._quantity(hold.location_id, lot=lot), 3)

    def test_unrelated_native_scrap_return_is_not_blocked_by_qc_history(self):
        self.product.tracking = 'lot'
        protected = self.env['stock.lot'].create({'name': 'QC-SCRAPPED', 'product_id': self.product.id,
                                                 'company_id': self.env.company.id})
        _picking, hold = self._bad_hold(lot=protected)
        claim = self._claim(hold)
        claim.action_execute()
        other = self.env['stock.lot'].create({'name': 'UNRELATED-NATIVE', 'product_id': self.product.id,
                                             'company_id': self.env.company.id})
        source = claim.operation_id.scrap_id.scrap_location_id
        self.env['stock.quant']._update_available_quantity(self.product, source, 1, lot_id=other)
        move = self.env['stock.move'].create({
            'name': 'Unrelated standard correction remains possible', 'product_id': self.product.id,
            'product_uom': self.product.uom_id.id, 'product_uom_qty': 1,
            'location_id': source.id, 'location_dest_id': hold.destination_id.id})
        move._action_confirm()
        move.move_line_ids.unlink()
        move.move_line_ids = [Command.create({'product_id': self.product.id,
            'product_uom_id': self.product.uom_id.id, 'lot_id': other.id,
            'location_id': source.id, 'location_dest_id': hold.destination_id.id, 'quantity': 1})]
        move.picked = True
        move._action_done()
        self.assertEqual(self._quantity(hold.destination_id, lot=other), 1)
        self.assertEqual(self._quantity(hold.destination_id, lot=protected), 0)

    def _bad_hold(self, quantity=5, **kwargs):
        picking, hold = self._receipt(quantity, **kwargs)
        hold._report_failure('Confirmed test defect')
        hold._inspect(0, quantity, 'All physically inspected bad', str(uuid4()))
        return picking, hold

    def _claim(self, hold, kind='scrap', quantity=2, bucket='bad', key=None):
        return hold._claim_incoming_quantity(kind, bucket, quantity, 'Test disposition', key or str(uuid4()))

    def test_partial_scrap_return_manual_and_actual_stock(self):
        picking, hold = self._bad_hold()
        scrap = self._claim(hold)
        returned = self._claim(hold, 'return', 2)
        manual = self._claim(hold, 'other', 1)
        self.assertEqual(hold._available_incoming_quantity('bad'), 0)
        self.assertEqual(self._quantity(hold.location_id), 5)
        self.assertFalse(hold.operation_ids)
        with self.assertRaises(UserError):
            manual.action_execute()
        scrap.action_execute()
        returned.action_execute()
        self.assertEqual((hold.received_qty, hold.released_qty, hold.returned_qty, hold.scrapped_qty, hold.remaining_qty),
                         (5, 0, 2, 2, 1))
        self.assertEqual(self._quantity(hold.location_id), 1)
        self.assertEqual(self._quantity(hold.destination_id), 0)
        self.assertEqual(hold.bad_qty, 1)
        self.assertTrue(hold._has_failure())
        self.assertEqual(returned.operation_id.picking_id.return_id, picking)
        native = scrap.operation_id.scrap_id
        self.assertEqual((native.state, native.scrap_qty, native.location_id), ('done', 2, hold.location_id))
        self.assertEqual(native.move_ids.quality_incoming_hold_id, hold)
        self.assertEqual(native.move_ids.move_line_ids.quantity, 2)
        self.assertFalse(native.should_replenish)
        self.assertEqual(manual.state, 'confirmed')

    def test_claim_excludes_legacy_return_and_does_not_change_qc_gate(self):
        _picking, hold = self._bad_hold()
        claim = self._claim(hold, quantity=4)
        with self.assertRaises(ValidationError):
            hold._execute('return', 'bad', 2, 'Claimed elsewhere', 'legacy-over')
        with self.assertRaises(UserError):
            hold._execute('release', 'bad', 1, 'Bad is not PASS', 'release-bad')
        hold._execute('return', 'bad', 1, 'Unclaimed only', 'legacy-one')
        claim.action_execute()
        self.assertEqual((hold.returned_qty, hold.scrapped_qty, hold.remaining_qty), (1, 4, 0))
        self.assertTrue(hold._has_failure())

    def test_idempotence_same_key_and_stock_document(self):
        _picking, hold = self._bad_hold()
        first = self._claim(hold, key='same')
        self.assertEqual(first, self._claim(hold, key='same'))
        with self.assertRaises(ValidationError):
            self._claim(hold, quantity=1, key='same')
        first.action_execute()
        doc = first.operation_id.scrap_id
        first.action_execute()
        self.assertEqual(first.operation_id.scrap_id, doc)
        self.assertEqual((len(hold.operation_ids), len(doc.move_ids), self._quantity(hold.location_id)), (1, 1, 3))
        for method in ('action_validate', 'do_scrap'):
            with self.assertRaises(AccessError):
                getattr(doc, method)()
        self.assertEqual(self._quantity(hold.location_id), 3)

    def test_inspection_cannot_reclassify_another_pending_scope(self):
        _picking, hold = self._receipt(5)
        hold._report_failure('Sampling FAIL')
        returned = self._claim(hold, 'return', 3, 'unchecked')
        with self.assertRaises(ValidationError):
            hold._inspect(0, 5, 'Would overlap pending return3', 'overlap-inspect')
        hold._inspect(0, 2, 'Only free two inspected', 'free-inspect')
        scrapped = self._claim(hold, 'scrap', 2)
        self.assertEqual(sum(hold.disposition_ids.mapped('quantity')), hold.remaining_qty)
        returned.action_execute()
        scrapped.action_execute()
        self.assertEqual((hold.returned_qty, hold.scrapped_qty, hold.remaining_qty), (3, 2, 0))

    def test_cancel_releases_scope_without_deleting_history(self):
        _picking, hold = self._bad_hold()
        claim = self._claim(hold, 'other', 5)
        with self.assertRaises(UserError):
            self._claim(hold, quantity=1)
        with self.assertRaises(UserError):
            claim._cancel_claim('  ')
        claim._cancel_claim('Choose another action')
        self.assertEqual(hold._available_incoming_quantity('bad'), 5)
        self.assertEqual((claim.cancelled_by_id, claim.cancellation_reason), (self.env.user, 'Choose another action'))
        second = self._claim(hold, quantity=5)
        second.action_execute()
        self.assertEqual(len(hold.disposition_ids), 2)
        with self.assertRaises(UserError):
            second._cancel_claim('Too late')

    def test_unchecked_scrap_pending_sampling_and_forged_claim(self):
        _picking, hold = self._receipt()
        with self.assertRaises(UserError):
            self._claim(hold, 'return', 1, 'unchecked')
        hold._report_failure('Sampling FAIL')
        with self.assertRaises(UserError):
            self._claim(hold, 'scrap', 1, 'unchecked')
        claim = self._claim(hold, 'return', 3, 'unchecked')
        claim.action_execute()
        self.assertFalse(hold.inspection_ids)
        self.assertEqual(hold.remaining_qty, 7)
        model = self.env['quality.incoming.disposition']
        for context in ({}, {'quality_vataga_incoming_operation': True}, {'default_state': 'executed'}):
            with self.assertRaises(AccessError):
                model.with_context(**context).create({'hold_id': hold.id})
        for values in ({'state': 'executed'}, {'quantity': 99}, {'hold_id': False}):
            with self.assertRaises(AccessError):
                claim.write(values)
        with self.assertRaises(UserError):
            claim.unlink()

    def test_linked_scrap_and_move_line_tampering(self):
        _picking, hold = self._bad_hold()
        claim = self._claim(hold)
        claim.action_execute()
        scrap = claim.operation_id.scrap_id
        for values in ({'quality_incoming_disposition_id': False}, {'lot_id': False}, {'scrap_qty': 1},
                       {'location_id': hold.destination_id.id}, {'move_ids': [Command.clear()]}):
            with self.assertRaises(AccessError):
                scrap.write(values)
        with self.assertRaises(AccessError):
            self.env['stock.scrap'].create({'product_id': hold.product_id.id, 'quality_incoming_disposition_id': claim.id})
        with self.assertRaises(AccessError):
            scrap.move_ids.write({'scrap_id': False})
        with self.assertRaises(AccessError):
            self.env['stock.move'].with_context(default_scrap_id=scrap.id).create({
                'name': 'Forged scrap child', 'product_id': hold.product_id.id,
                'product_uom': hold.uom_id.id, 'product_uom_qty': 1,
                'location_id': hold.destination_id.id, 'location_dest_id': scrap.scrap_location_id.id})
        for values in ({'quantity': 1}, {'location_id': hold.destination_id.id}, {'move_id': False}):
            with self.assertRaises(UserError):
                scrap.move_ids.move_line_ids.write(values)
        self.assertEqual(self._quantity(hold.location_id), 3)

    def test_exact_serial_lot_owner_package_scope(self):
        product = self.env['product.product'].create({'name': 'A claim serial', 'type': 'product',
                                                     'tracking': 'serial', 'quality_incoming_controlled': True})
        lot = self.env['stock.lot'].create({'name': 'A-CLAIM-SN', 'product_id': product.id, 'company_id': self.env.company.id})
        package = self.env['stock.quant.package'].create({})
        owner = self.env['res.partner'].create({'name': 'A claim owner'})
        _picking, hold = self._bad_hold(1, product=product, lot=lot, owner=owner, package=package)
        with self.assertRaises(ValidationError):
            self._claim(hold, quantity=0.5)
        claim = self._claim(hold, quantity=1)
        claim.action_execute()
        line = claim.operation_id.scrap_id.move_ids.move_line_ids
        self.assertEqual((line.product_id, line.lot_id, line.owner_id, line.package_id), (product, lot, owner, package))
        self.assertEqual((hold.scrapped_qty, hold.remaining_qty), (1, 0))

    def test_quality_decision_does_not_grant_stock_execution(self):
        _picking, hold = self._bad_hold()
        quality = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Incoming claim QC', 'login': 'incoming-claim-' + str(uuid4()),
            'email': 'incoming-claim@example.invalid',
            'groups_id': [Command.set([self.env.ref('base.group_user').id, self.env.ref('quality.group_quality_user').id])]})
        claim = self._claim(hold.with_user(quality))
        with self.assertRaises(AccessError):
            claim.with_user(quality).action_execute()
        claim = claim.with_env(self.env)
        claim.action_execute()
        self.assertEqual((claim.decided_by_id, claim.operation_id.executor_id), (quality, self.env.user))
        self.assertEqual(self._quantity(hold.location_id), 3)

    def test_good_claim_disables_release_and_cancellation_restores_it(self):
        _picking, hold = self._receipt(5)
        hold._report_failure('Partial FAIL')
        hold._inspect(3, 2, 'Three good and two bad', 'ui-sorted')
        self.assertTrue(hold.ui_can_release)
        claim = self._claim(hold, 'return', 3, 'good')
        self.assertFalse(hold.ui_can_release)
        with self.assertRaises(UserError):
            hold.action_ui_release()
        claim._cancel_claim('Good parts should be accepted')
        self.assertTrue(hold.ui_can_release)
        action = hold.action_ui_release()
        wizard = self.env[action['res_model']].browse(action['res_id'])
        self.assertEqual((wizard.bucket, wizard.quantity), ('good', 3))

    def test_legacy_wizard_cannot_preoccupy_a_claim_execution_key(self):
        _picking, hold = self._bad_hold()
        claim = self._claim(hold, 'return', 2)
        with self.assertRaises(AccessError):
            hold._execute('return', 'bad', 2, claim.reason, 'disposition:%s' % claim.id)
        with self.assertRaises(AccessError):
            hold.with_context(quality_vataga_incoming_claim=[True, claim.id])._execute(
                'return', 'bad', 2, claim.reason, 'disposition:%s' % claim.id)
        self.assertFalse(hold.operation_ids)
        claim.action_execute()
        self.assertEqual((len(hold.operation_ids), hold.returned_qty, hold.remaining_qty), (1, 2, 3))

    def test_unexpected_native_destination_rolls_back_actual_stock(self):
        _picking, hold = self._bad_hold()
        claim = self._claim(hold)
        native = type(self.env['stock.scrap'])._prepare_move_values
        def redirect(scrap):
            values = native(scrap)
            values['location_dest_id'] = hold.destination_id.id
            values['move_line_ids'][0][2]['location_dest_id'] = hold.destination_id.id
            return values
        with patch.object(type(self.env['stock.scrap']), '_prepare_move_values', redirect):
            with self.assertRaisesRegex(UserError, 'Проведені рядки'):
                claim.action_execute()
        self.assertEqual((claim.state, len(hold.operation_ids)), ('confirmed', 0))
        self.assertEqual((self._quantity(hold.location_id), self._quantity(hold.destination_id)), (5, 0))
