from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPurchaseTerms(TransactionCase):
    """Run only on an isolated test database, never on shared staging."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env['res.partner'].create({'name': 'TEST purchase terms vendor'})
        cls.vendor_b = cls.env['res.partner'].create({'name': 'TEST purchase terms vendor B'})
        cls.uom = cls.env.ref('uom.product_uom_unit')
        cls.uom_dozen = cls.env.ref('uom.product_uom_dozen')
        cls.products = cls.env['product.product']
        for label, price, delay in [('A', 10, 1), ('B', 20, 3)]:
            cls.products |= cls.env['product.product'].create({
                'name': 'TEST purchase terms ' + label,
                'purchase_ok': True,
                'uom_id': cls.uom.id,
                'uom_po_id': cls.uom.id,
                'supplier_taxes_id': [(5, 0, 0)],
                'seller_ids': [
                    (0, 0, {'partner_id': cls.vendor.id, 'price': price, 'delay': delay,
                            'currency_id': cls.env.company.currency_id.id}),
                    (0, 0, {'partner_id': cls.vendor_b.id, 'price': price * 2, 'delay': delay + 4,
                            'currency_id': cls.env.company.currency_id.id}),
                ],
            })
        cls.order_date = datetime(2030, 1, 1, 12)
        cls.manual_date = datetime(2030, 4, 15, 8, 30)

    def _order(self):
        return self.env['purchase.order'].create({
            'partner_id': self.vendor.id, 'date_order': self.order_date,
        })

    def _line(self, order=None, product=None, **values):
        order = order or self._order()
        product = product or self.products[0]
        return self.env['purchase.order.line'].create(dict({
            'order_id': order.id, 'product_id': product.id,
            'product_uom': self.uom.id, 'product_qty': 2,
        }, **values))

    def _manual(self, line):
        line.write({'price_unit': 37.5, 'date_planned': self.manual_date})

    def _assert_manual(self, line, price=37.5):
        self.assertEqual(line.price_unit, price)
        self.assertEqual(line.date_planned, self.manual_date)

    def test_shared_compute_dependencies(self):
        for name in ('price_unit', 'date_planned', 'name', 'discount'):
            field = self.env['purchase.order.line']._fields[name]
            depends, _context = field.get_depends(self.env['purchase.order.line'])
            self.assertNotIn('product_qty', depends)
            for dependency in ('product_id', 'product_uom', 'company_id',
                               'order_id.partner_id', 'order_id.currency_id'):
                self.assertIn(dependency, depends)
            self.assertEqual(field.compute, '_compute_price_unit_and_date_planned_and_name')

    def test_initial_supplier_terms(self):
        for product, price, delay in zip(self.products, (10, 20), (1, 3)):
            line = self._line(product=product)
            self.assertEqual(line.price_unit, price)
            self.assertEqual(line.date_planned, self.order_date + timedelta(days=delay))

    def test_quantity_up_down_reload(self):
        line = self._line()
        self._manual(line)
        for qty in (5, 1, 0, 3):
            line.write({'product_qty': qty})
            self.env.flush_all()
            self.env.invalidate_all()
            self._assert_manual(line)
            self.assertEqual(line.price_subtotal, qty * 37.5)

    def test_zero_price_is_preserved(self):
        line = self._line(price_unit=0, date_planned=self.manual_date)
        line.write({'product_qty': 7})
        self._assert_manual(line, price=0)

    def test_simultaneous_quantity_and_price(self):
        line = self._line()
        self._manual(line)
        line.write({'product_qty': 5, 'price_unit': 49.25})
        self._assert_manual(line, price=49.25)
        self.assertEqual(line.price_subtotal, 246.25)

    def test_simultaneous_quantity_and_date(self):
        line = self._line()
        self._manual(line)
        other_date = self.manual_date + timedelta(days=9)
        line.write({'product_qty': 5, 'date_planned': other_date})
        self.assertEqual(line.price_unit, 37.5)
        self.assertEqual(line.date_planned, other_date)

    def test_description_and_analytics(self):
        line = self._line()
        self._manual(line)
        plan = self.env['account.analytic.plan'].create({'name': 'TEST terms plan'})
        account = self.env['account.analytic.account'].create({
            'name': 'TEST terms analytics', 'plan_id': plan.id,
        })
        line.write({'name': 'TEST edited description',
                    'analytic_distribution': {str(account.id): 100}})
        self._assert_manual(line)

    def test_multiline_batch_write(self):
        order = self._order()
        first = self._line(order=order)
        second = self._line(order=order, product=self.products[1])
        self._manual(first)
        second_date = self.manual_date + timedelta(days=20)
        second.write({'price_unit': 67.25, 'date_planned': second_date})
        (first | second).write({'product_qty': 4})
        self._assert_manual(first)
        self.assertEqual(second.price_unit, 67.25)
        self.assertEqual(second.date_planned, second_date)
        self.assertEqual(order.amount_total, 419)

    def test_product_replacement_same_uom(self):
        line = self._line()
        self._manual(line)
        line.write({'product_id': self.products[1].id})
        self.assertEqual(line.price_unit, 20)
        self.assertEqual(line.date_planned, self.manual_date)

    def test_vendor_replacement(self):
        line = self._line()
        self._manual(line)
        line.order_id.write({'partner_id': self.vendor_b.id})
        self.assertEqual(line.price_unit, 20)
        self.assertEqual(line.date_planned, self.manual_date)

    def test_uom_replacement(self):
        line = self._line()
        self._manual(line)
        line.write({'product_uom': self.uom_dozen.id})
        self.assertEqual(line.price_unit, 120)
        self.assertEqual(line.date_planned, self.manual_date)
        before = line.price_unit, line.date_planned
        line.write({'product_qty': 4})
        self.assertEqual((line.price_unit, line.date_planned), before)

    def test_currency_replacement(self):
        currency = self.env['res.currency'].create({
            'name': 'XVT', 'symbol': 'XVT', 'rounding': 0.01,
        })
        for record, rate in ((self.env.company.currency_id, 1), (currency, 2)):
            self.env['res.currency.rate'].create({
                'currency_id': record.id, 'company_id': self.env.company.id,
                'name': self.order_date.date(), 'rate': rate,
            })
        line = self._line()
        self._manual(line)
        line.order_id.write({'currency_id': currency.id})
        expected = self.env.company.currency_id._convert(
            10, currency, self.env.company, self.order_date)
        self.assertEqual(line.price_unit, expected)
        self.assertEqual(line.date_planned, self.manual_date)
        line.write({'product_qty': 5})
        self.assertEqual(line.price_unit, expected)

    def test_unsaved_form_line(self):
        order = self._order()
        with Form(order) as form:
            with form.order_line.new() as line:
                line.product_id = self.products[0]
                self.assertEqual(line.price_unit, 10)
                line.price_unit = 37.5
                line.date_planned = self.manual_date
                line.product_qty = 5
                self.assertEqual(line.price_unit, 37.5)
                self.assertEqual(line.date_planned, self.manual_date)
        self._assert_manual(order.order_line)

    def test_saved_form_quantity(self):
        line = self._line()
        self._manual(line)
        with Form(line.order_id) as form:
            with form.order_line.edit(0) as edited:
                edited.product_qty = 7
                self.assertEqual(edited.price_unit, 37.5)
                self.assertEqual(fields.Datetime.to_datetime(edited.date_planned), self.manual_date)
        self._assert_manual(line)

    def test_import_update(self):
        line = self._line()
        self._manual(line)
        result = self.env['purchase.order.line'].load(
            ['.id', 'product_qty'], [[str(line.id), '7']])
        self.assertFalse(result['messages'])
        self._assert_manual(line)
        self.assertEqual(line.product_qty, 7)

    def test_import_simultaneous_price(self):
        line = self._line()
        self._manual(line)
        result = self.env['purchase.order.line'].load(
            ['.id', 'product_qty', 'price_unit'], [[str(line.id), '7', '41.5']])
        self.assertFalse(result['messages'])
        self._assert_manual(line, price=41.5)

    def test_tax_discount_totals(self):
        line = self._line()
        self._manual(line)
        tax = self.env['account.tax'].create({
            'name': 'TEST terms VAT 20', 'amount': 20, 'type_tax_use': 'purchase',
        })
        line.write({'discount': 10, 'taxes_id': [(6, 0, tax.ids)]})
        line.write({'product_qty': 4})
        self._assert_manual(line)
        self.assertEqual(line.discount, 10)
        self.assertEqual(line.price_subtotal, 135)
        self.assertEqual(line.price_tax, 27)
        self.assertEqual(line.order_id.amount_total, 162)

    def test_confirmed_stock_quantities_and_dates(self):
        if 'move_ids' not in self.env['purchase.order.line']._fields:
            self.skipTest('purchase_stock is not installed')
        product = self.products[0]
        product.type = 'product'
        line = self._line(product=product)
        self._manual(line)
        line.order_id.button_confirm()
        self._assert_manual(line)
        moves = line.move_ids.filtered(lambda move: move.state not in ('done', 'cancel'))
        before = {move.id: (move.date, move.date_deadline) for move in moves}
        for qty in (5, 1):
            line.write({'product_qty': qty})
            self._assert_manual(line)
            self.assertEqual(sum(moves.mapped('product_uom_qty')), qty)
            self.assertEqual({move.id: (move.date, move.date_deadline) for move in moves}, before)

    def test_billed_line_retains_native_guard(self):
        line = self._line()
        self._manual(line)
        line.order_id.button_confirm()
        self.env['account.move'].create(dict(line.order_id._prepare_invoice(),
            invoice_line_ids=[(0, 0, dict(line._prepare_account_move_line(), quantity=1))]))
        self.assertTrue(line.invoice_lines)
        line.write({'product_qty': 7})
        self._assert_manual(line)

    def test_partially_received_line(self):
        if 'move_ids' not in self.env['purchase.order.line']._fields:
            self.skipTest('purchase_stock is not installed')
        self.products[0].type = 'product'
        line = self._line()
        self._manual(line)
        line.order_id.button_confirm()
        move = line.move_ids
        move.quantity = 1
        move.picked = True
        move._action_done()
        self.assertEqual(line.qty_received, 1)
        before = {move.id: (move.date, move.date_deadline) for move in line.move_ids}
        line.write({'product_qty': 5})
        self._assert_manual(line)
        self.assertEqual(line.qty_received, 1)
        for move in line.move_ids:
            if move.id in before:
                self.assertEqual((move.date, move.date_deadline), before[move.id])
        self.assertEqual(sum(line.move_ids.filtered(
            lambda move: move.state not in ('done', 'cancel')).mapped('product_uom_qty')), 4)

    def test_historical_receipt_schedule_different_from_line(self):
        if 'move_ids' not in self.env['purchase.order.line']._fields:
            self.skipTest('purchase_stock is not installed')
        self.products[0].type = 'product'
        line = self._line()
        self._manual(line)
        line.order_id.button_confirm()
        receipt = line.order_id.picking_ids
        earlier_date = self.manual_date - timedelta(days=40)
        line.move_ids.write({'date': earlier_date})
        self.assertEqual(receipt.scheduled_date, earlier_date)
        for qty in (5, 1):
            line.write({'product_qty': qty})
            self.env.flush_all()
            self.env.invalidate_all()
            self._assert_manual(line)
            self.assertEqual(receipt.scheduled_date, earlier_date)
            moves = line.move_ids.filtered(lambda move: move.state not in ('done', 'cancel'))
            self.assertEqual(sum(moves.mapped('product_uom_qty')), qty)
            self.assertTrue(all(move.date == earlier_date for move in moves))

    def test_explicit_date_with_quantity_uses_native_deadline(self):
        if 'move_ids' not in self.env['purchase.order.line']._fields:
            self.skipTest('purchase_stock is not installed')
        self.products[0].type = 'product'
        line = self._line()
        self._manual(line)
        line.order_id.button_confirm()
        changed_date = self.manual_date + timedelta(days=10)
        line.write({'product_qty': 5, 'date_planned': changed_date})
        self.assertEqual(line.date_planned, changed_date)
        self.assertTrue(all(move.date_deadline == changed_date for move in line.move_ids))

    def test_repeated_product_id_with_quantity(self):
        line = self._line()
        self._manual(line)
        line.write({'product_id': line.product_id.id, 'product_qty': 5})
        self._assert_manual(line)

    def test_repeated_vendor_currency_with_quantity(self):
        line = self._line()
        self._manual(line)
        order = line.order_id
        order.write({'partner_id': order.partner_id.id, 'currency_id': order.currency_id.id,
                     'date_order': fields.Datetime.to_string(order.date_order),
                     'order_line': [(1, line.id, {'product_qty': 5,
                                                 'product_uom': line.product_uom.id})]})
        self._assert_manual(line)

    def test_batch_real_and_repeated_product(self):
        first = self._line()
        second = self._line(product=self.products[1])
        self._manual(first | second)
        (first | second).write({'product_id': self.products[0].id, 'product_qty': 5})
        self._assert_manual(first)
        self.assertEqual(second.product_id, self.products[0])
        self.assertEqual(second.price_unit, 10)
        self.assertEqual(second.date_planned, self.manual_date)

    def test_header_initialization_then_line_edits(self):
        order = self._order()
        self.assertFalse(order.date_planned)
        first = self._line(order=order)
        original = order.date_planned
        self.assertEqual(original, self.order_date + timedelta(days=1))
        second = self._line(order=order, product=self.products[1],
                            date_planned=original - timedelta(days=20))
        self.assertEqual(order.date_planned, original)
        first.write({'date_planned': self.manual_date})
        self.assertEqual(order.date_planned, original)
        second.unlink()
        first.unlink()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(order.date_planned, original)

    def test_explicit_header_edit_propagates_only_when_requested(self):
        order = self._order()
        first = self._line(order=order)
        second = self._line(order=order, product=self.products[1])
        order.write({'date_planned': self.manual_date})
        self.assertEqual(first.date_planned, self.manual_date)
        self.assertEqual(second.date_planned, self.manual_date)
        first.write({'date_planned': self.manual_date + timedelta(days=3)})
        self.assertEqual(order.date_planned, self.manual_date)
        self.assertEqual(second.date_planned, self.manual_date)

    def test_explicit_header_clear_stays_cleared(self):
        first = self._line()
        order = first.order_id
        order.write({'date_planned': False})
        first.write({'product_id': self.products[1].id})
        self._line(order=order)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(order.date_planned)

    def test_explicit_header_date_import(self):
        order = self._order()
        first = self._line(order=order)
        second = self._line(order=order, product=self.products[1])
        result = self.env['purchase.order'].load(
            ['.id', 'date_planned'], [[str(order.id), '2030-04-15 08:30:00']])
        self.assertFalse(result['messages'])
        self.assertEqual(order.date_planned, self.manual_date)
        self.assertEqual(first.date_planned, self.manual_date)
        self.assertEqual(second.date_planned, self.manual_date)

    def _different_arrival_dates(self, state='draft'):
        self.products[0].type = 'product'
        order = self._order()
        first = self._line(order=order, product_qty=4)
        second = self._line(order=order, product=self.products[1])
        order.write({'date_planned': self.manual_date})
        first.write({'price_unit': 37.5, 'date_planned': self.manual_date + timedelta(days=5)})
        second.write({'date_planned': self.manual_date + timedelta(days=20)})
        if state != 'draft':
            order.button_confirm()
        if state == 'partial':
            first.move_ids.write({'quantity': 1, 'picked': True})
            first.move_ids._action_done()
            self.assertEqual(first.qty_received, 1)
        return order, first, second

    def test_repeated_header_date_orm_preserves_independent_lines(self):
        for state in ('draft', 'purchase', 'partial'):
            with self.subTest(state=state):
                order, first, second = self._different_arrival_dates(state)
                before = first.date_planned, second.date_planned
                moves = {m.id: (m.date, m.date_deadline) for m in order.order_line.move_ids}
                for value in (order.date_planned, fields.Datetime.to_string(order.date_planned)):
                    order.write({'date_planned': value, 'partner_ref': 'TEST repeated header',
                                 'order_line': [(1, first.id, {'product_qty': 6})]})
                    self.env.flush_all()
                    self.env.invalidate_all()
                    self.assertEqual(order.date_planned, self.manual_date)
                    self.assertEqual((first.date_planned, second.date_planned), before)
                    self.assertEqual(first.price_unit, 37.5)
                    for move in order.order_line.move_ids:
                        if move.id in moves:
                            self.assertEqual((move.date, move.date_deadline), moves[move.id])

    def test_repeated_header_date_import_preserves_independent_lines(self):
        for state in ('draft', 'purchase', 'partial'):
            with self.subTest(state=state):
                order, first, second = self._different_arrival_dates(state)
                before = first.date_planned, second.date_planned
                result = self.env['purchase.order'].load(
                    ['.id', 'date_planned', 'partner_ref'],
                    [[str(order.id), fields.Datetime.to_string(order.date_planned), 'TEST repeated date import']])
                self.assertFalse(result['messages'])
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(order.date_planned, self.manual_date)
                self.assertEqual((first.date_planned, second.date_planned), before)

    def test_form_repeated_header_date_preserves_independent_lines(self):
        for state in ('draft', 'purchase', 'partial'):
            with self.subTest(state=state):
                order, first, second = self._different_arrival_dates(state)
                before = first.date_planned, second.date_planned
                with Form(order) as form:
                    form.date_planned = order.date_planned
                    with form.order_line.edit(0) as edited:
                        edited.product_qty = 6
                    self.assertEqual(fields.Datetime.to_datetime(form.date_planned), self.manual_date)
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual((first.date_planned, second.date_planned), before)
                self.assertEqual(first.price_unit, 37.5)

    def test_batch_repeated_and_changed_header_dates(self):
        unchanged, first, second = self._different_arrival_dates()
        changed, third, fourth = self._different_arrival_dates()
        changed.write({'date_planned': self.manual_date + timedelta(days=30)})
        third.write({'date_planned': self.manual_date + timedelta(days=40)})
        before = first.date_planned, second.date_planned
        (unchanged | changed).write({'date_planned': fields.Datetime.to_string(self.manual_date),
                                     'partner_ref': 'TEST mixed batch'})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual((first.date_planned, second.date_planned), before)
        self.assertEqual(third.date_planned, self.manual_date)
        self.assertEqual(fourth.date_planned, self.manual_date)

    def test_repeated_header_with_new_automatic_line(self):
        order, first, second = self._different_arrival_dates()
        before = first.date_planned, second.date_planned
        order.write({'date_planned': fields.Datetime.to_string(order.date_planned),
                     'order_line': [(0, 0, {'product_id': self.products[0].id,
                                           'product_uom': self.uom.id, 'product_qty': 1})]})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual((first.date_planned, second.date_planned), before)
        self.assertEqual(order.order_line[-1].date_planned, self.order_date + timedelta(days=1))

    def test_repeated_empty_header_stays_cleared(self):
        order, first, second = self._different_arrival_dates()
        order.write({'date_planned': False})
        before = first.date_planned, second.date_planned
        order.write({'date_planned': False, 'partner_ref': 'TEST repeated clear'})
        first.write({'product_qty': 5})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(order.date_planned)
        self.assertEqual((first.date_planned, second.date_planned), before)

    def test_line_date_import_does_not_reschedule_header(self):
        line = self._line()
        before = line.order_id.date_planned
        result = self.env['purchase.order.line'].load(
            ['.id', 'date_planned'], [[str(line.id), '2030-04-15 08:30:00']])
        self.assertFalse(result['messages'])
        self.assertEqual(line.date_planned, self.manual_date)
        self.assertEqual(line.order_id.date_planned, before)

    def test_partial_receipt_explicit_header_date(self):
        if 'move_ids' not in self.env['purchase.order.line']._fields:
            self.skipTest('purchase_stock is not installed')
        self.products[0].type = 'product'
        line = self._line()
        line.order_id.button_confirm()
        move = line.move_ids
        move.write({'quantity': 1, 'picked': True})
        move._action_done()
        done = line.move_ids.filtered(lambda item: item.state == 'done')
        done_dates = {item.id: (item.date, item.date_deadline) for item in done}
        line.order_id.write({'date_planned': self.manual_date})
        self.assertEqual(line.date_planned, self.manual_date)
        self.assertEqual(line.qty_received, 1)
        for item in done:
            self.assertEqual((item.date, item.date_deadline), done_dates[item.id])
        remaining = line.move_ids.filtered(lambda item: item.state not in ('done', 'cancel'))
        self.assertTrue(all(item.date_deadline == self.manual_date for item in remaining))

    def test_old_nonempty_header_without_initialization_flag(self):
        line = self._line()
        order = line.order_id
        order.write({'date_planned': self.manual_date})
        order.vataga_arrival_initialized = False
        self.env.flush_all()
        self.env.invalidate_all()
        line.write({'date_planned': self.manual_date - timedelta(days=10)})
        self.assertEqual(order.date_planned, self.manual_date)

    def test_form_header_independent_from_line(self):
        line = self._line()
        order = line.order_id
        order.write({'date_planned': self.manual_date})
        earlier = self.manual_date - timedelta(days=10)
        with Form(order) as form:
            with form.order_line.edit(0) as edited:
                edited.date_planned = earlier
            self.assertEqual(fields.Datetime.to_datetime(form.date_planned), self.manual_date)
        self.assertEqual(line.date_planned, earlier)
        self.assertEqual(order.date_planned, self.manual_date)
        with Form(order) as form:
            form.date_planned = self.manual_date + timedelta(days=30)
        self.assertEqual(line.date_planned, order.date_planned)

    def test_form_two_initial_dates_survive_save(self):
        order = self._order()
        with Form(order) as form:
            with form.order_line.new() as first:
                first.product_id = self.products[0]
            with form.order_line.new() as second:
                second.product_id = self.products[1]
            self.assertEqual(fields.Datetime.to_datetime(form.date_planned),
                             self.order_date + timedelta(days=1))
            with form.order_line.edit(1) as second:
                self.assertEqual(fields.Datetime.to_datetime(second.date_planned),
                                 self.order_date + timedelta(days=3))
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(order.date_planned, self.order_date + timedelta(days=1))
        self.assertEqual(order.order_line[1].date_planned, self.order_date + timedelta(days=3))

    def test_header_and_explicit_line_dates_same_write(self):
        first = self._line()
        order = first.order_id
        second = self._line(order=order, product=self.products[1])
        other_date = self.manual_date + timedelta(days=5)
        order.write({'date_planned': self.manual_date, 'order_line': [
            (1, first.id, {'date_planned': other_date}),
            (0, 0, {'product_id': self.products[0].id, 'product_uom': self.uom.id,
                    'product_qty': 1, 'date_planned': other_date + timedelta(days=1)}),
        ]})
        self.assertEqual(order.date_planned, self.manual_date)
        self.assertEqual(first.date_planned, other_date)
        self.assertEqual(second.date_planned, self.manual_date)
        self.assertEqual(order.order_line[-1].date_planned, other_date + timedelta(days=1))

    def test_header_and_quantity_command_same_write(self):
        line = self._line()
        line.order_id.write({'date_planned': self.manual_date,
                             'order_line': [(1, line.id, {'product_qty': 5})]})
        self.assertEqual(line.date_planned, self.manual_date)
        self.assertEqual(line.order_id.date_planned, self.manual_date)

    def test_new_explicit_and_automatic_equal_dates(self):
        order = self._order()
        self._line(order=order)
        initial = self.order_date + timedelta(days=1)
        order.write({'date_planned': self.manual_date, 'order_line': [
            (0, 0, {'product_id': self.products[0].id, 'product_uom': self.uom.id,
                    'product_qty': 1, 'date_planned': initial}),
            (0, 0, {'product_id': self.products[0].id, 'product_uom': self.uom.id,
                    'product_qty': 1}),
        ]})
        self.assertEqual(order.order_line[-2].date_planned, initial)
        self.assertEqual(order.order_line[-1].date_planned, self.manual_date)

    def test_new_order_form_two_supplier_dates(self):
        with Form(self.env['purchase.order']) as form:
            form.partner_id = self.vendor
            form.date_order = self.order_date
            with form.order_line.new() as first:
                first.product_id = self.products[0]
            with form.order_line.new() as second:
                second.product_id = self.products[1]
            order = form.save()
        self.assertEqual(order.date_planned, self.order_date + timedelta(days=1))
        self.assertEqual(order.order_line[1].date_planned, self.order_date + timedelta(days=3))

    def test_legacy_form_clear_then_vendor_before_save(self):
        line = self._line()
        order = line.order_id
        self.assertTrue(order.date_planned)
        order.vataga_arrival_initialized = False
        with Form(order) as form:
            form.date_planned = False
            form.partner_id = self.vendor_b
            self.assertFalse(form.date_planned)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(order.date_planned)

    def test_native_copy_initializes_new_dates_without_changing_source(self):
        line = self._line()
        source = line.order_id
        source.write({'date_planned': self.manual_date})
        duplicate = source.copy()
        expected = duplicate.date_order + timedelta(days=1)
        self.assertEqual(duplicate.order_line.date_planned, expected)
        self.assertEqual(duplicate.date_planned, expected)
        self.assertEqual(source.date_planned, self.manual_date)
        self.assertEqual(line.date_planned, self.manual_date)
        duplicate.order_line.write({'product_qty': 5})
        self.assertEqual(duplicate.order_line.date_planned, expected)

    def _arrival_matrix(self, state, manual):
        if state != 'draft' and 'move_ids' not in self.env['purchase.order.line']._fields:
            self.skipTest('purchase_stock is not installed')
        self.products.write({'type': 'product'})
        plan = self.env['account.analytic.plan'].create({'name': 'TEST arrival plan'})
        accounts = self.env['account.analytic.account'].create([
            {'name': 'TEST arrival project', 'plan_id': plan.id},
            {'name': 'TEST arrival contract', 'plan_id': plan.id},
        ])
        tax = self.env['account.tax'].create({
            'name': 'TEST arrival VAT 20', 'amount': 20, 'type_tax_use': 'purchase',
        })
        foreign = self.env['res.currency'].create({
            'name': 'XYA', 'symbol': 'XYA', 'rounding': 0.01,
        })
        mutations = [
            ('quantity', lambda o, l, s: l.write({'product_qty': 5})),
            ('price', lambda o, l, s: l.write({'price_unit': 47.25})),
            ('discount', lambda o, l, s: l.write({'discount': 7})),
            ('tax', lambda o, l, s: l.write({'taxes_id': [(6, 0, tax.ids)]})),
            ('description', lambda o, l, s: l.write({'name': 'TEST arrival edited'})),
            ('product', lambda o, l, s: l.write({'product_id': self.products[1].id})),
            ('vendor', lambda o, l, s: o.write({'partner_id': self.vendor_b.id})),
            ('currency', lambda o, l, s: o.write({'currency_id': foreign.id})),
            ('uom', lambda o, l, s: l.write({'product_uom': self.uom_dozen.id})),
            ('project', lambda o, l, s: o.write({'project_account_id': accounts[0].id})),
            ('contract', lambda o, l, s: o.write({'seller_contract_id': accounts[1].id})),
            ('analytics', lambda o, l, s: l.write({'analytic_distribution': {str(accounts[0].id): 100}})),
            ('deadline', lambda o, l, s: o.write({'date_order': self.order_date + timedelta(days=20)})),
            ('other_header', lambda o, l, s: o.write({'partner_ref': 'TEST edited reference'})),
            ('add', lambda o, l, s: self._line(order=o, date_planned=self.manual_date - timedelta(days=50))),
            ('import', lambda o, l, s: self.assertFalse(self.env['purchase.order.line'].load(
                ['.id', 'product_qty', 'price_unit'], [[str(l.id), '5', '31.5']])['messages'])),
            ('header_import', lambda o, l, s: self.assertFalse(self.env['purchase.order'].load(
                ['.id', 'partner_ref'], [[str(o.id), 'TEST imported reference']])['messages'])),
            ('delete', lambda o, l, s: s.unlink()),
        ]
        for label, mutate in mutations:
            with self.subTest(state=state, manual=manual, operation=label):
                order = self._order()
                first = self._line(order=order)
                second = self._line(order=order, product=self.products[1])
                if manual:
                    order.write({'date_planned': self.manual_date})
                    second.write({'date_planned': self.manual_date + timedelta(days=20)})
                if state != 'draft':
                    before_confirm = order.date_planned, first.date_planned, second.date_planned
                    order.button_confirm()
                    self.assertEqual((order.date_planned, first.date_planned, second.date_planned), before_confirm)
                if state == 'partial':
                    move = first.move_ids
                    move.write({'quantity': 1, 'picked': True})
                    move._action_done()
                    self.assertEqual(first.qty_received, 1)
                before = order.date_planned, first.date_planned, second.date_planned
                if label == 'delete' and state != 'draft':
                    # Keep the native prohibition; a failed deletion must not
                    # alter dates or cancel stock moves outside its rollback.
                    with self.assertRaises(UserError):
                        with self.env.cr.savepoint():
                            mutate(order, first, second)
                else:
                    mutate(order, first, second)
                self.assertEqual(order.date_planned, before[0])
                self.assertEqual(first.date_planned, before[1])
                if second.exists():
                    self.assertEqual(second.date_planned, before[2])
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(order.date_planned, before[0])
                self.assertEqual(first.date_planned, before[1])
                if second.exists():
                    self.assertEqual(second.date_planned, before[2])

    def test_arrival_matrix_draft_auto(self):
        self._arrival_matrix('draft', False)

    def test_arrival_matrix_draft_manual(self):
        self._arrival_matrix('draft', True)

    def test_arrival_matrix_confirmed_auto(self):
        self._arrival_matrix('purchase', False)

    def test_arrival_matrix_confirmed_manual(self):
        self._arrival_matrix('purchase', True)

    def test_arrival_matrix_partial_auto(self):
        self._arrival_matrix('partial', False)

    def test_arrival_matrix_partial_manual(self):
        self._arrival_matrix('partial', True)
