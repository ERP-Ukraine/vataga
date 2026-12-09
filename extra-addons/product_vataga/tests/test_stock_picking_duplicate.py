from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools.float_utils import float_round


@tagged('post_install', '-at_install')
class TestStockPickingDuplicate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].create({
            'name': 'Duplicate test warehouse', 'code': 'DUP',
        })
        cls.source = cls.warehouse.lot_stock_id
        cls.destination = cls.env['stock.location'].create({
            'name': 'Duplicate destination', 'usage': 'internal',
            'location_id': cls.warehouse.view_location_id.id,
        })
        cls.unit = cls.env.ref('uom.product_uom_unit')
        cls.dozen = cls.env.ref('uom.product_uom_dozen')
        cls.products = cls.env['product.product'].create([
            {'name': 'Duplicate product %s' % index, 'detailed_type': 'product'}
            for index in range(3)
        ])
        cls.partner = cls.env['res.partner'].create({'name': 'Receipt header only'})
        cls.stock_user = new_test_user(
            cls.env, login='picking_duplicate_user', groups='stock.group_stock_user',
        )
        cls.no_stock_user = new_test_user(
            cls.env, login='picking_duplicate_no_stock', groups='base.group_user',
        )

    def _picking(self, demands=(10,), actuals=None, incoming=False, products=None):
        picking_type = self.warehouse.in_type_id if incoming else self.warehouse.int_type_id
        products = products if products is not None else self.products
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': (self.env.ref('stock.stock_location_suppliers')
                            if incoming else self.source).id,
            'location_dest_id': self.destination.id,
            'move_ids': [Command.create({
                'name': product.name, 'product_id': product.id,
                'product_uom': product.uom_id.id, 'product_uom_qty': demand,
                'location_id': (self.env.ref('stock.stock_location_suppliers')
                                if incoming else self.source).id,
                'location_dest_id': self.destination.id,
            }) for product, demand in zip(products, demands)],
        })
        if actuals is not None:
            for move, quantity in zip(picking.move_ids, actuals):
                move.quantity = quantity
        return picking

    def _duplicate(self, source, incoming=False):
        action = (source.action_copy_as_internal_transfer() if incoming else
                  source.action_duplicate_with_actual_quantity())
        self.assertEqual(action['res_model'], 'stock.picking')
        return self.env['stock.picking'].browse(action['res_id'])

    def _snapshot(self, picking):
        return picking.read(['state', 'partner_id', 'origin', 'note', 'move_ids'])[0], [
            move.read(['product_id', 'product_uom_qty', 'quantity', 'state',
                       'picked', 'move_line_ids'])[0] for move in picking.move_ids
        ], picking.move_line_ids.read([
            'quantity', 'product_uom_id', 'lot_id', 'package_id', 'owner_id', 'picked',
        ])

    def _quant_snapshot(self):
        self.env.flush_all()
        return self.env['stock.quant'].search([
            ('product_id', 'in', self.products.ids),
        ]).read(['product_id', 'location_id', 'quantity', 'reserved_quantity'])

    def _assert_clean(self, picking):
        self.assertEqual(picking.state, 'draft')
        self.assertFalse(picking.move_line_ids)
        self.assertFalse(picking.package_level_ids)
        self.assertFalse(picking.backorder_id)
        self.assertFalse(picking.move_ids.move_orig_ids)
        self.assertFalse(picking.move_ids.move_dest_ids)
        self.assertFalse(picking.move_ids.origin_returned_move_id)
        self.assertTrue(all(move.quantity == 0 and not move.picked
                            for move in picking.move_ids))

    def test_receipt_products_and_fresh_header(self):
        source = self._picking((10, 7, 3), (4, 2, 1), incoming=True)
        source.write({
            'partner_id': self.partner.id, 'origin': 'DO NOT COPY RECEIPT',
            'note': '<p>Receipt header note</p>', 'priority': '1',
            'user_id': self.stock_user.id,
        })
        before, quants = self._snapshot(source), self._quant_snapshot()
        # Opening the action from the receipts menu must not leak its defaults.
        copy = self._duplicate(source.with_context(
            default_picking_type_id=self.warehouse.in_type_id.id,
            default_partner_id=self.partner.id, default_origin=source.origin,
            default_note=source.note, restricted_picking_type_code='incoming',
        ), incoming=True)
        self.assertEqual(copy.picking_type_code, 'internal')
        self.assertFalse(copy.partner_id)
        self.assertFalse(copy.origin)
        self.assertFalse(copy.note)
        self.assertEqual(copy.priority, '0')
        self.assertEqual(copy.user_id, self.env.user)
        self.assertEqual(copy.move_ids.product_id, source.move_ids.product_id)
        self.assertEqual(copy.move_ids.mapped('product_uom_qty'), [10, 7, 3])
        self.assertEqual(copy.move_ids.mapped('product_uom'), source.move_ids.mapped('product_uom'))
        self.assertTrue(all(move.location_id == copy.location_id and
                            move.location_dest_id == copy.location_dest_id
                            for move in copy.move_ids))
        self._assert_clean(copy)
        self.assertEqual(self._snapshot(source), before)
        self.assertEqual(self._quant_snapshot(), quants)

    def test_actual_quantity_matrix_and_native_duplicate(self):
        for demand, actual in [(0, 100), (10, 10), (10, 7), (10, 15), (10, 0)]:
            with self.subTest(demand=demand, actual=actual):
                source = self._picking((demand,), (actual,))
                before, quants = self._snapshot(source), self._quant_snapshot()
                native = source.copy()
                copy = self._duplicate(source)
                self.assertEqual(copy.move_ids.product_uom_qty, actual)
                self.assertEqual(native.move_ids.product_uom_qty, demand)
                self._assert_clean(copy)
                self.assertEqual(self._snapshot(source), before)
                self.assertEqual(self._quant_snapshot(), quants)

    def test_multiple_products_and_repeated_product_moves(self):
        source = self._picking((0, 10, 9), (100, 7, 2))
        extra = source.move_ids[0].copy({'picking_id': source.id, 'product_uom_qty': 8})
        extra.quantity = 3
        copy = self._duplicate(source)
        self.assertEqual(len(copy.move_ids), 4)
        self.assertEqual(copy.move_ids.mapped('product_uom_qty'), [100, 7, 2, 3])
        self._assert_clean(copy)

    def test_detailed_lines_mixed_uom_and_rounding(self):
        source = self._picking((10,))
        move = source.move_ids
        move.product_uom = self.dozen
        # Two individually sub-rounding quantities must be summed before rounding.
        self.env['stock.move.line'].create([
            dict(move._prepare_move_line_vals(), quantity=quantity,
                 product_uom_id=self.unit.id)
            for quantity in (1.25, 2.5, 0.25)
        ])
        expected = float_round(4 / 12, precision_digits=self.env[
            'decimal.precision'].precision_get('Product Unit of Measure'))
        self.assertAlmostEqual(move.quantity, expected)
        before = self._snapshot(source)
        copy = self._duplicate(source)
        self.assertEqual(copy.move_ids.product_uom, self.dozen)
        self.assertAlmostEqual(copy.move_ids.product_uom_qty, expected)
        self._assert_clean(copy)
        self.assertEqual(self._snapshot(source), before)

    def test_lots_serials_packages_and_owners_are_not_copied(self):
        for tracking in ('lot', 'serial'):
            with self.subTest(tracking=tracking):
                product = self.products[0]
                product.tracking = tracking
                source = self._picking((2,), products=product)
                owner = self.partner
                package = self.env['stock.quant.package'].create({})
                for index in range(2):
                    lot = self.env['stock.lot'].create({
                        'name': 'COPY-%s-%s' % (tracking, index),
                        'product_id': product.id, 'company_id': self.env.company.id,
                    })
                    self.env['stock.move.line'].create(dict(
                        source.move_ids._prepare_move_line_vals(), quantity=1,
                        lot_id=lot.id, package_id=package.id, owner_id=owner.id,
                        picked=True,
                    ))
                before = self._snapshot(source)
                copy = self._duplicate(source)
                self.assertEqual(copy.move_ids.product_uom_qty, 2)
                self._assert_clean(copy)
                self.assertEqual(self._snapshot(source), before)

    def test_reserved_source_and_additional_operation_no_new_reservation(self):
        self.env['stock.quant']._update_available_quantity(self.products[0], self.source, 100)
        source = self._picking((10,))
        source.action_confirm()
        source.action_assign()
        source.move_ids.additional = True
        before, quants = self._snapshot(source), self._quant_snapshot()
        copy = self._duplicate(source)
        self.assertEqual(copy.move_ids.product_uom_qty, source.move_ids.quantity)
        self.assertFalse(copy.move_ids.additional)
        self._assert_clean(copy)
        self.assertEqual(self._quant_snapshot(), quants)
        self.assertEqual(self._snapshot(source), before)

    def test_copy_preserves_native_header_and_clears_chain(self):
        source = self._picking((10,), (7,))
        source.write({'partner_id': self.partner.id, 'origin': 'KEEP NATIVE HEADER',
                      'note': '<p>Native copy</p>'})
        upstream = self._picking((5,))
        downstream = self._picking((5,))
        source.move_ids.write({
            'move_orig_ids': [Command.link(upstream.move_ids.id)],
            'move_dest_ids': [Command.link(downstream.move_ids.id)],
            'origin_returned_move_id': upstream.move_ids.id,
        })
        native = source.copy()
        copy = self._duplicate(source)
        for field in ('partner_id', 'origin', 'note', 'picking_type_id',
                      'location_id', 'location_dest_id'):
            self.assertEqual(copy[field], native[field], field)
        self._assert_clean(copy)

    def test_repeat_copies_are_independent_and_saved(self):
        source = self._picking((10,), (7,))
        first, second = self._duplicate(source), self._duplicate(source)
        self.assertNotEqual(first, second)
        self.assertFalse(first.move_ids & second.move_ids)
        first.move_ids.product_uom_qty = 5
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(second.move_ids.product_uom_qty, 7)
        self.assertEqual(source.move_ids.product_uom_qty, 10)
        self.assertEqual(source.move_ids.quantity, 7)

    def test_access_rights_and_record_rules(self):
        source = self._picking((10,), (7,))
        receipt = self._picking(incoming=True)
        for picking, incoming in ((source, False), (receipt, True)):
            with self.assertRaises(AccessError), self.cr.savepoint():
                self._duplicate(picking.with_user(self.no_stock_user), incoming=incoming)
        copy = self._duplicate(source.with_user(self.stock_user))
        self._assert_clean(copy)
        rule = self.env['ir.rule'].create({
            'name': 'Duplicate deny source',
            'model_id': self.env['ir.model']._get_id('stock.picking'),
            'domain_force': "[('id', 'not in', %s)]" % [source.id, receipt.id],
        })
        for picking, incoming in ((source, False), (receipt, True)):
            with self.assertRaises(AccessError), self.cr.savepoint():
                self._duplicate(picking.with_user(self.stock_user), incoming=incoming)
        rule.unlink()

        self.env['ir.rule'].create({
            'name': 'Duplicate deny creation',
            'model_id': self.env['ir.model']._get_id('stock.picking'),
            'domain_force': "[('id', '=', 0)]",
            'perm_read': False, 'perm_write': False, 'perm_unlink': False,
            'perm_create': True,
        })
        for picking, incoming in ((source, False), (receipt, True)):
            with self.assertRaises(AccessError), self.cr.savepoint():
                self._duplicate(picking.with_user(self.stock_user), incoming=incoming)

    def test_no_additional_document_state_restrictions(self):
        for incoming in (False, True):
            source = self._picking((10,), (7,), incoming=incoming)
            source.move_ids.write({'state': 'done'})
            self._assert_clean(self._duplicate(source, incoming=incoming))
            source.move_ids.write({'state': 'cancel'})
            self._assert_clean(self._duplicate(source, incoming=incoming))

    def test_ukrainian_actions_use_form_controller_instead_of_bindings(self):
        for name, label in [
            ('action_copy_as_internal_transfer', 'Копіювати як внутрішнє переміщення'),
            ('action_duplicate_with_actual_quantity', 'Дублювати з фактичною кількістю'),
        ]:
            action = self.env.ref('product_vataga.' + name)
            self.assertEqual(action.name, label)
            self.assertFalse(action.binding_model_id)
            self.assertEqual(action.model_id.model, 'stock.picking')
            self.assertIn(self.env.ref('stock.group_stock_user'), action.groups_id)
            self.assertEqual(action.binding_view_types, 'form')
