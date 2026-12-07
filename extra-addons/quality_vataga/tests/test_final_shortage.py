"""Native forecast/purchase pipeline, final event idempotency, and scope."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from .test_incoming_disposition import TestIncomingDisposition
from .test_incoming_stock import IncomingStockFixture
from uuid import uuid4
from unittest.mock import patch
from psycopg2.errors import SerializationFailure


@tagged('post_install', '-at_install', 'final_shortage')
class TestFinalShortage(IncomingStockFixture):
    _bad_hold = TestIncomingDisposition._bad_hold
    _claim = TestIncomingDisposition._claim
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('purchase.group_purchase_user')
        cls.buyer = cls.env['res.users'].create({'name': 'AQC-C-TEST E buyer', 'login': str(uuid4()),
            'company_id': cls.env.company.id, 'company_ids': [Command.set(cls.env.company.ids)],
            'groups_id': [Command.set((cls.env.ref('purchase.group_purchase_user') | cls.env.ref('stock.group_stock_user')).ids)]})
        cls.product.responsible_id = cls.buyer

    def _demand(self, quantity, warehouse=None):
        warehouse = warehouse or self.warehouse
        move = self.env['stock.move'].create({'name': 'AQC-C-TEST E demand',
            'product_id': self.product.id, 'product_uom': self.product.uom_id.id,
            'product_uom_qty': quantity, 'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id})
        move._action_confirm()
        return move

    def _scrap(self, quantity=2):
        _receipt, hold = self._bad_hold()
        claim = self._claim(hold, quantity=quantity)
        claim.action_execute()
        return claim.operation_id.scrap_id, hold

    def test_shortage_native_quantity_quarantine_and_actual_scrap(self):
        self._demand(5)
        scrap, hold = self._scrap()
        data = scrap.quality_shortage_evidence
        self.assertEqual(data['shortage'], 5)  # NOT scrap2, and Q3 is unavailable
        self.assertEqual(data['status'], 'notified')
        self.assertEqual(data['available'], 0)
        self.assertEqual(len(scrap.move_ids), 1)
        self.assertEqual(self._quantity(hold.location_id), 3)
        activity = self.env['mail.activity'].browse(data['activity_id'])
        self.assertEqual(activity.user_id, self.buyer)
        self.assertEqual(activity.res_model, 'product.product')
        self.assertIn(scrap.name, activity.note)
        for _ in range(2):
            scrap._quality_notify_shortage()
        self.assertEqual(scrap.quality_shortage_evidence, data)
        self.assertEqual(len(scrap.move_ids), 1)

    def test_stock_reservations_other_warehouse_and_no_double_subtraction(self):
        self.env['stock.quant']._update_available_quantity(self.product, self.warehouse.lot_stock_id, 4)
        move = self._demand(3)
        move._action_assign()
        scrap, _hold = self._scrap()
        self.assertEqual(scrap.quality_shortage_evidence['shortage'], 0)
        self.assertEqual(scrap.quality_shortage_evidence['forecast'], 1)
        self.assertEqual(move.quantity, 3)
        other = self.env['stock.warehouse'].create({'name': 'Other E', 'code': 'OTH'})
        self.env['stock.quant']._update_available_quantity(self.product, other.lot_stock_id, 100)
        self._demand(5)
        scrap2, _hold = self._scrap()
        self.assertEqual(scrap2.quality_shortage_evidence['shortage'], 4)
        self.assertEqual(move.quantity, 3)

    def test_confirmed_receipt_and_draft_purchase_cover_once(self):
        self._demand(5)
        po = self.env['purchase.order'].create({'partner_id': self.vendor.id,
            'picking_type_id': self.warehouse.in_type_id.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_qty': 5,
                'product_uom': self.product.uom_id.id, 'price_unit': 7})]})
        scrap, _hold = self._scrap()
        self.assertEqual(scrap.quality_shortage_evidence['pipeline'], 5)
        self.assertEqual(scrap.quality_shortage_evidence['shortage'], 0)
        po.button_confirm()
        scrap2, _hold = self._scrap()
        self.assertEqual(scrap2.quality_shortage_evidence['pipeline'], 0)
        self.assertEqual(scrap2.quality_shortage_evidence['incoming'], 5)
        self.assertEqual(scrap2.quality_shortage_evidence['shortage'], 0)
        self.assertEqual(len(po.picking_ids), 1)

    def test_distinct_scraps_coalesce_activity_and_completed_event_never_reopens(self):
        self._demand(5)
        first, _hold = self._scrap()
        second, _hold = self._scrap()
        self.assertEqual(first.quality_shortage_evidence['activity_id'], second.quality_shortage_evidence['activity_id'])
        activity = self.env['mail.activity'].browse(first.quality_shortage_evidence['activity_id'])
        self.assertIn(first.name, activity.note)
        self.assertIn(second.name, activity.note)
        activity.action_done()
        first._quality_notify_shortage()
        self.assertFalse(activity.exists())
        third, _hold = self._scrap()
        self.assertNotEqual(third.quality_shortage_evidence['activity_id'], first.quality_shortage_evidence['activity_id'])

    def test_missing_buyer_retry_no_procurement_and_private_receipt(self):
        self._demand(4)
        self.product.responsible_id = False
        scrap, _hold = self._scrap()
        self.assertEqual(scrap.state, 'done')
        self.assertTrue(scrap.quality_shortage_retry)
        self.assertEqual(scrap.quality_shortage_evidence['status'], 'configuration')
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            scrap.write({'quality_shortage_evidence': {'status': 'notified'}})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['stock.scrap'].with_context(default_quality_shortage_evidence={'status': 'covered'}).create({'product_id': self.product.id})
        self.product.responsible_id = self.buyer
        scrap.action_quality_shortage_retry()
        self.assertEqual(scrap.quality_shortage_evidence['status'], 'notified')
        with self.assertRaises(UserError), self.env.cr.savepoint():
            scrap.action_quality_shortage_retry()
        self.assertFalse(self.env['purchase.order'].search([('order_line.product_id', '=', self.product.id)]))

    def test_unrelated_native_scrap_is_unchanged(self):
        self._demand(5)
        location = self.warehouse.lot_stock_id
        self.env['stock.quant']._update_available_quantity(self.product, location, 2)
        scrap = self.env['stock.scrap'].create({'product_id': self.product.id, 'scrap_qty': 1, 'location_id': location.id})
        scrap.action_validate()
        self.assertEqual(scrap.state, 'done')
        self.assertFalse(scrap.quality_shortage_evidence)

    def test_buy_make_routes_are_native_and_never_create_procurement(self):
        self._demand(2)
        self.product.route_ids = [Command.set(self.warehouse.manufacture_pull_id.route_id.ids)]
        scrap, _hold = self._scrap()
        self.assertIn('manufacture', scrap.quality_shortage_evidence['routes'])
        activity = self.env['mail.activity'].browse(scrap.quality_shortage_evidence['activity_id'])
        self.assertIn('Виробництво', activity.note)
        self.assertFalse(self.env['mrp.production'].search([('product_id', '=', self.product.id)]))
        self.product.route_ids = [Command.set(self.warehouse.buy_pull_id.route_id.ids)]
        scrap2, _hold = self._scrap()
        self.assertIn('buy', scrap2.quality_shortage_evidence['routes'])
        self.assertFalse(self.env['purchase.order'].search([('order_line.product_id', '=', self.product.id)]))

    def test_forecast_ignores_caller_location_lot_date_and_company_context(self):
        self._demand(3)
        scrap, _hold = self._scrap()
        original = scrap.quality_shortage_evidence
        # A retry cannot be used to select a favorable forecast scope.
        from ..models.final_scrap_shortage import _audit_context
        scrap.with_context(_audit_context(self.env)).write({'quality_shortage_evidence': dict(original, status='configuration')})
        scrap.with_context(location=self.supplier_location.id, strict=True, lot_id=999999,
            to_date='1900-01-01', warehouse=999999)._quality_notify_shortage()
        self.assertEqual(scrap.quality_shortage_evidence['shortage'], 3)

    def test_consignment_does_not_create_own_purchase_need(self):
        self._demand(3)
        _receipt, hold = self._bad_hold(owner=self.vendor)
        claim = self._claim(hold)
        claim.action_execute()
        self.assertEqual(claim.operation_id.scrap_id.quality_shortage_evidence['status'], 'consignment')

    def test_activity_exception_preserves_scrap_and_allows_notification_only_retry(self):
        self._demand(5)
        with patch.object(type(self.env['mail.activity']), 'create', side_effect=UserError('AQC notification failure')):
            scrap, hold = self._scrap()
        self.assertEqual(scrap.state, 'done')
        self.assertEqual(len(scrap.move_ids), 1)
        self.assertEqual(self._quantity(hold.location_id), 3)
        self.assertEqual(scrap.quality_shortage_evidence['status'], 'notification_error')
        self.assertTrue(scrap.quality_shortage_retry)
        scrap.action_quality_shortage_retry()
        self.assertEqual(scrap.quality_shortage_evidence['status'], 'notified')
        self.assertEqual(len(scrap.move_ids), 1)
        self.assertEqual(self._quantity(hold.location_id), 3)

    def test_activity_sql_failure_rolls_back_partial_activity_only(self):
        self._demand(5)
        Activity = type(self.env['mail.activity'])
        original = Activity.create
        def broken_create(records, values):
            original(records, values)
            records.env.cr.execute('SELECT 1 / 0')
        with patch.object(Activity, 'create', broken_create):
            scrap, hold = self._scrap()
        self.assertEqual(scrap.state, 'done')
        self.assertEqual(self._quantity(hold.location_id), 3)
        self.assertEqual(scrap.quality_shortage_evidence['status'], 'notification_error')
        self.assertFalse(self.env['mail.activity'].search([
            ('res_model', '=', 'product.product'), ('res_id', '=', self.product.id)]))
        scrap.action_quality_shortage_retry()
        self.assertEqual(scrap.quality_shortage_evidence['status'], 'notified')
        self.assertEqual(len(scrap.move_ids), 1)

    def test_notification_serialization_failure_keeps_native_transaction_retry(self):
        self._demand(5)
        with self.assertRaises(SerializationFailure), self.env.cr.savepoint():
            with patch.object(type(self.env['mail.activity']), 'create', side_effect=SerializationFailure()):
                self._scrap()

    def test_activity_update_failure_preserves_existing_task_and_new_scrap(self):
        self._demand(5)
        first, _hold = self._scrap()
        activity = self.env['mail.activity'].browse(first.quality_shortage_evidence['activity_id'])
        original_note = activity.note
        with patch.object(type(activity), 'write', side_effect=UserError('AQC activity update failure')):
            second, hold = self._scrap()
        self.assertEqual(second.state, 'done')
        self.assertEqual(self._quantity(hold.location_id), 6)  # Two receipt5 - two scrap2
        self.assertEqual(activity.note, original_note)
        self.assertEqual(second.quality_shortage_evidence['status'], 'notification_error')
        self.assertNotIn('Непокритий дефіцит: 0', second.quality_shortage_summary)
        second.action_quality_shortage_retry()
        self.assertEqual(second.quality_shortage_evidence['activity_id'], activity.id)
        self.assertIn(second.name, activity.note)
        self.assertEqual(len(second.move_ids), 1)
