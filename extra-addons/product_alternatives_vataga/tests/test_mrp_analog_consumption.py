from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMrpAnalogConsumption(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1,
        )
        cls.location = cls.warehouse.lot_stock_id
        cls.original, cls.analog, cls.second_analog, cls.other, cls.finished = (
            cls.env['product.product'].create([
                {'name': 'TEST analog consumption %s' % name, 'type': 'product'}
                for name in ('original', 'analog', 'second analog', 'other', 'finished')
            ])
        )
        for product, analog in (
            (cls.original, cls.analog), (cls.analog, cls.second_analog),
        ):
            cls.env['product.analog'].create({
                'product_tmpl_id': product.product_tmpl_id.id,
                'product_id': analog.id,
            })
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.finished.product_tmpl_id.id,
            'product_qty': 1,
            'bom_line_ids': [Command.create({
                'product_id': product.id, 'product_qty': quantity,
            }) for product, quantity in ((cls.original, 2), (cls.other, 3))],
        })

    def _production(self, analog_stock=10):
        for product, quantity in (
            (self.original, 10), (self.analog, analog_stock),
            (self.second_analog, 10), (self.other, 10),
        ):
            if quantity:
                self.env['stock.quant']._update_available_quantity(
                    product, self.location, quantity,
                )
        production = self.env['mrp.production'].create({
            'product_id': self.finished.id, 'product_qty': 1,
            'bom_id': self.bom.id, 'picking_type_id': self.warehouse.manu_type_id.id,
        })
        production.action_confirm()
        production.action_assign()
        move = production.move_raw_ids.filtered(lambda m: m.product_id == self.original)
        other = production.move_raw_ids - move
        self.assertEqual(move.quantity, 2)
        self.assertEqual(other.quantity, 3)
        return production, move, other

    def _reserved(self, product):
        return sum(self.env['stock.quant'].search([
            ('product_id', '=', product.id), ('location_id', '=', self.location.id),
        ]).mapped('reserved_quantity'))

    def _assert_replacement(self, move, product, quantity):
        self.assertEqual(move.product_id, product)
        self.assertEqual(move.quantity, quantity)
        self.assertFalse(move.picked, 'A different product needs consumption confirmation')
        self.assertFalse(any(move.move_line_ids.mapped('picked')))
        if quantity:
            self.assertEqual(move.move_line_ids.product_id, product)
        self.assertEqual(self._reserved(self.original), 0)

    def test_saved_picked_component_releases_original_and_preserves_other_edits(self):
        production, move, other = self._production()
        production.write({'origin': 'TEST saved form edits'})
        other.write({'quantity': 4, 'picked': True, 'manual_consumption': True})
        move.picked = True
        other_lines = other.move_line_ids

        move.action_replace_with_analog_product(self.analog.id)

        self._assert_replacement(move, self.analog, 2)
        self.assertEqual(self._reserved(self.analog), 2)
        self.assertTrue(other.picked)
        self.assertTrue(all(other.move_line_ids.mapped('picked')))
        self.assertEqual(other.quantity, 4)
        self.assertEqual(other.move_line_ids, other_lines)
        self.assertEqual(production.origin, 'TEST saved form edits')
        self.assertEqual(self.bom.bom_line_ids[0].product_id, self.original)

    def test_unpicked_component_does_not_confirm_consumption(self):
        production, move, other = self._production()
        move.action_replace_with_analog_product(self.analog.id)
        self._assert_replacement(move, self.analog, 2)
        self.assertFalse(other.picked)
        self.assertEqual(self._reserved(self.analog), 2)

    def test_analog_without_stock_has_no_phantom_reservation(self):
        production, move, other = self._production(analog_stock=0)
        move.picked = True
        move.action_replace_with_analog_product(self.analog.id)
        self._assert_replacement(move, self.analog, 0)
        self.assertFalse(move.move_line_ids)
        self.assertEqual(self._reserved(self.analog), 0)
        self.assertEqual(move.state, 'confirmed')

    def test_partial_analog_reservation_is_not_consumption(self):
        production, move, other = self._production(analog_stock=1)
        move.picked = True
        move.action_replace_with_analog_product(self.analog.id)
        self._assert_replacement(move, self.analog, 1)
        self.assertEqual(self._reserved(self.analog), 1)
        self.assertEqual(move.state, 'partially_available')

    def test_sequential_analogs_release_each_previous_product(self):
        production, move, other = self._production()
        other.picked = True
        for product in (self.analog, self.second_analog, self.analog, self.original):
            previous_product = move.product_id
            move.picked = True
            move.action_replace_with_analog_product(product.id)
            self.assertFalse(move.picked)
            self.assertEqual(move.move_line_ids.product_id, product)
            self.assertEqual(self._reserved(previous_product), 0)
            self.assertEqual(self._reserved(product), 2)
            self.assertTrue(other.picked)

    def test_only_explicitly_confirmed_analog_is_consumed(self):
        production, move, other = self._production()
        move.picked = True
        move.action_replace_with_analog_product(self.analog.id)
        self.assertFalse(move.picked)
        # Simulate the user's new confirmation, then use stock's normal posting.
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        self.assertEqual(move.move_line_ids.product_id, self.analog)
        self.assertEqual(self.original.with_context(location=self.location.id).qty_available, 10)
        self.assertEqual(self.analog.with_context(location=self.location.id).qty_available, 8)
        self.assertEqual(self._reserved(self.original), 0)
        self.assertEqual(self._reserved(self.analog), 0)
