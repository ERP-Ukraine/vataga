"""Regression from real browser receipt43973: parent CAB / stale child WMH."""
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from .test_incoming_stock import IncomingStockFixture


@tagged('post_install', '-at_install', 'incoming_parent_scope')
class TestIncomingParentScope(IncomingStockFixture):
    def _picking_move(self, *, wrong_type=False, internal_source=False):
        other = self.env['stock.warehouse'].create({'name': 'AQC-C-TEST other incoming', 'code': 'EOTH'})
        picking = self.env['stock.picking'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.supplier_location.id, 'location_dest_id': self.warehouse.lot_stock_id.id})
        move = self.env['stock.move'].with_context(default_picking_type_id=other.in_type_id.id).create({
            'name': 'AQC-C-TEST CAB parent stale child', 'picking_id': picking.id,
            'picking_type_id': other.in_type_id.id if wrong_type else self.warehouse.in_type_id.id,
            'product_id': self.product.id, 'product_uom': self.product.uom_id.id,
            'product_uom_qty': 2, 'location_id': self.warehouse.lot_stock_id.id if internal_source else self.supplier_location.id,
            'location_dest_id': self.warehouse.lot_stock_id.id})
        return picking, move, other

    def _lines(self, move, *, source=None):
        move._action_confirm(merge=False)
        move.move_line_ids.unlink()
        move.move_line_ids = [Command.create({'picking_id': move.picking_id.id, 'product_id': self.product.id,
            'product_uom_id': self.product.uom_id.id, 'quantity': 2,
            'location_id': (source or self.supplier_location).id, 'location_dest_id': self.warehouse.lot_stock_id.id})]
        move.picked = True

    def test_CAB_parent_normalizes_stale_native_child_type_and_quarantines_actual_receipt(self):
        picking, move, _other = self._picking_move(wrong_type=True)
        self.assertEqual(move.picking_type_id, picking.picking_type_id)
        self.assertTrue(move.quality_incoming_required)
        self._lines(move)
        picking._action_done()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(len(picking.quality_incoming_hold_ids), 1)
        self.assertEqual(self._quantity(self.warehouse.quality_incoming_location_id), 2)
        self.assertEqual(self._quantity(self.warehouse.lot_stock_id), 0)
        self.assertEqual(move.move_line_ids.picking_id, picking)

    def test_actual_supplier_line_cannot_bypass_quarantine_by_internal_move_source(self):
        picking, move, _other = self._picking_move(internal_source=True)
        self.assertFalse(move.quality_incoming_required)
        self._lines(move)
        with self.assertRaisesRegex(UserError, 'локації|джерело'), self.env.cr.savepoint():
            picking._action_done()
        self.assertNotEqual(picking.state, 'done')
        self.assertEqual(self._quantity(self.warehouse.lot_stock_id), 0)
        self.assertFalse(picking.quality_incoming_hold_ids)

    def test_supplier_move_cannot_hide_internal_line_or_change_protected_operation(self):
        picking, move, other = self._picking_move()
        self._lines(move, source=self.warehouse.lot_stock_id)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            picking._action_done()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            move.write({'picking_type_id': other.in_type_id.id})
        self.assertEqual(self._quantity(self.warehouse.lot_stock_id), 0)

    def test_other_parent_warehouse_is_not_opted_in_by_child_CAB_type(self):
        other = self.env['stock.warehouse'].create({'name': 'AQC-C-TEST unrelated warehouse', 'code': 'NONE'})
        picking = self.env['stock.picking'].create({'picking_type_id': other.in_type_id.id,
            'location_id': self.supplier_location.id, 'location_dest_id': other.lot_stock_id.id})
        move = self.env['stock.move'].create({'name': 'AQC-C-TEST outside CAB', 'picking_id': picking.id,
            'picking_type_id': self.warehouse.in_type_id.id, 'product_id': self.product.id,
            'product_uom': self.product.uom_id.id, 'product_uom_qty': 2,
            'location_id': self.supplier_location.id, 'location_dest_id': other.lot_stock_id.id})
        self.assertFalse(move.quality_incoming_required)
        self.assertFalse(move._incoming_scope())
