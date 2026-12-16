from unittest import SkipTest
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTransit(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, test_stock_no_negative=True))
        # The local fixture only supplies fields otherwise owned by ERP UA/Studio.
        if 'x_allowed_warehouse_ids' not in cls.env['res.users']._fields:
            raise SkipTest('ERP UA warehouse access field is unavailable')
        cls.source = cls.env['stock.warehouse'].create({'name': 'Transit source', 'code': 'VTS', 'transit_out': True})
        cls.dest = cls.env['stock.warehouse'].create({'name': 'Transit destination', 'code': 'VTD', 'transit_in': True})
        cls.product = cls.env['product.product'].create({'name': 'Transit product', 'detailed_type': 'product'})
        cls.env['stock.quant']._update_available_quantity(cls.product, cls.source.lot_stock_id, 20)
        group = cls.env.ref('stock.group_stock_user')
        def user(name, warehouses):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': name, 'login': 'transit_' + name, 'email': name + '@transit.example.com',
                'groups_id': [Command.set([cls.env.ref('base.group_user').id, group.id])],
                'x_allowed_warehouse_ids': [Command.set(warehouses.ids)],
            })
        cls.sender = user('sender', cls.source)
        cls.receiver = user('receiver', cls.env['stock.warehouse'])
        cls.stranger = user('stranger', cls.dest)
        cls.receiver_employee = cls.env['hr.employee'].create({'name': 'Transit receiver', 'user_id': cls.receiver.id})
        cls.sender_employee = cls.env['hr.employee'].create({'name': 'Transit sender', 'user_id': cls.sender.id})
        cls.dest.materially_responsible_employee_id = cls.env['hr.employee.public'].browse(cls.receiver_employee.id)
        cls.stock_admin = user('stock_admin', cls.env['stock.warehouse'])
        cls.stock_admin.write({'groups_id': [Command.link(cls.env.ref('stock.group_stock_manager').id)]})
        cls.env['ir.rule'].create({
            'name': 'Test staging operation type access rule',
            'model_id': cls.env.ref('stock.model_stock_picking_type').id,
            'groups': [Command.link(group.id)],
            'domain_force': "['|', ('warehouse_id', '=', False), ('warehouse_id', 'in', user.x_allowed_warehouse_ids.ids)]",
        })
        # Reproduce the actual staging rule without installing Studio metadata.
        cls.env['ir.rule'].create({
            'name': 'Test staging warehouse access rule',
            'model_id': cls.env.ref('stock.model_stock_picking').id,
            'groups': [Command.link(group.id)],
            'domain_force': "['|', '|', ('picking_type_id.warehouse_id', 'in', user.x_allowed_warehouse_ids.ids), ('location_id.warehouse_id', 'in', user.x_allowed_warehouse_ids.ids), ('location_dest_id.warehouse_id', 'in', user.x_allowed_warehouse_ids.ids)]",
        })

    def picking(self, product=None, quantity=5, sender=None):
        product = product or self.product
        p = self.env['stock.picking'].create({
            'picking_type_id': self.source.int_type_id.id,
            'location_id': self.source.lot_stock_id.id, 'location_dest_id': self.dest.lot_stock_id.id,
            'move_ids': [Command.create({'name': product.name, 'product_id': product.id,
                'product_uom_qty': quantity, 'product_uom': product.uom_id.id,
                'location_id': self.source.lot_stock_id.id, 'location_dest_id': self.dest.lot_stock_id.id})],
        })
        p.action_confirm()
        p.action_assign()
        return p.with_user(sender or self.sender)

    def sent(self):
        p = self.picking()
        p.action_send_transit()
        return p

    def received(self, p, user=None):
        p = p.with_user(user or self.receiver)
        for line in p.move_line_ids:
            line.transit_received_qty = line.transit_sent_qty
        p.action_receive_transit()
        return p

    def assertBlocked(self, call):
        with self.assertRaises(UserError), self.cr.savepoint():
            call()

    def test_T01_T04_settings_and_business_directions(self):
        for outgoing, incoming in [(True, True), (True, False), (False, True), (False, False)]:
            with self.subTest(outgoing=outgoing, incoming=incoming):
                self.source.transit_out = outgoing
                self.dest.transit_in = incoming
                p = self.picking()
                self.assertEqual(p.transit_required, outgoing or incoming)
                if not outgoing and not incoming:
                    p.move_ids.picked = True
                    p.button_validate()
                    self.assertEqual(p.state, 'done')

    def test_T05_T06_sender(self):
        p = self.picking()
        self.assertBlocked(lambda: p.with_user(self.stranger).action_send_transit())
        p.action_send_transit()
        self.assertEqual(p.transit_sender_id, self.sender)

    def test_T07_preparation(self):
        p = self.picking().with_user(self.stranger)
        self.assertBlocked(lambda: p.move_ids.write({'quantity': 4}))
        self.assertBlocked(lambda: p.move_line_ids.write({'quantity': 4}))
        self.assertBlocked(p.action_assign)

    def test_T08_T10_receiver(self):
        p = self.sent()
        self.assertBlocked(lambda: p.with_user(self.stranger).action_receive_transit())
        self.dest.materially_responsible_employee_id = self.env['hr.employee.public'].browse(self.sender_employee.id)
        self.assertBlocked(p.action_receive_transit)
        self.dest.materially_responsible_employee_id = self.env['hr.employee.public'].browse(self.receiver_employee.id)
        self.assertEqual(self.received(p).state, 'done')

    def test_T11_stock_admin(self):
        p = self.picking().with_user(self.stock_admin)
        self.assertTrue(p._transit_admin())
        p.action_send_transit()
        self.assertEqual(self.received(p, self.stock_admin).state, 'done')

    def test_T12_receive_before_send(self):
        self.assertBlocked(self.picking().with_user(self.receiver).action_receive_transit)

    def test_T13_T24_T35_bypass(self):
        p = self.picking()
        for obj in (p, p.move_ids, p.move_line_ids):
            self.assertBlocked(obj._action_done)
        action = p.button_validate()
        self.assertEqual((action['type'], action['res_id']), ('ir.actions.act_window', p.id))
        self.assertEqual(p.state, 'assigned')
        self.assertBlocked(lambda: p.write({'state': 'done'}))
        self.assertBlocked(lambda: p.move_ids.write({'state': 'done'}))
        action = p.with_context(_vataga_transit_token=True, skip_backorder=True,
                                skip_sanity_check=True, cancel_backorder=True).button_validate()
        self.assertEqual(action['res_id'], p.id)
        self.assertEqual(p.state, 'assigned')
        other = self.picking()
        self.assertBlocked((p | other).button_validate)

    def test_T14_T16_stock_and_reservation(self):
        p = self.sent()
        quant = self.env['stock.quant']._gather(self.product, self.source.lot_stock_id)
        self.assertEqual(sum(quant.mapped('quantity')), 20)
        self.assertEqual(sum(quant.mapped('reserved_quantity')), 5)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(self.product, self.dest.lot_stock_id), 0)
        self.received(p)
        self.assertEqual(sum(quant.mapped('quantity')), 15)
        self.assertEqual(sum(quant.mapped('reserved_quantity')), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(self.product, self.dest.lot_stock_id), 5)

    def test_T17_T18_repeated_actions(self):
        p = self.sent()
        self.assertBlocked(p.action_send_transit)
        p = self.received(p)
        self.assertBlocked(p.action_receive_transit)

    def test_T19_T20_immutable(self):
        p = self.sent()
        calls = [p.action_cancel, p.do_unreserve, p.move_ids._do_unreserve,
                 lambda: p.move_ids.write({'product_uom_qty': 6}),
                 lambda: p.move_line_ids.write({'quantity': 6}),
                 lambda: p.write({'location_dest_id': self.source.lot_stock_id.id}),
                 p.move_line_ids.unlink, p.move_ids.unlink, p.unlink,
                 lambda: p.write({'transit_sent_at': False}),
                 lambda: p.move_line_ids.write({'transit_sent_qty': 6}),
                 lambda: p.move_ids.copy({'picking_id': p.id}),
                 lambda: p.move_line_ids.copy({'move_id': p.move_ids.id})]
        for call in calls:
            self.assertBlocked(call)

    def test_T21_reservation_theft(self):
        p = self.sent()
        other = self.picking(quantity=20).sudo()
        other.move_ids.quantity = 20
        other.move_ids.picked = True
        # Disable transit on the competing document, while keeping the sent document locked.
        self.source.transit_out = False
        self.dest.transit_in = False
        self.assertBlocked(other.button_validate)
        self.assertEqual(p.state, 'transit')
        quant = self.env['stock.quant']._gather(self.product, self.source.lot_stock_id)
        self.assertBlocked(lambda: quant.sudo().write({'quantity': 4}))

    def test_available_fifteen_can_be_issued_during_transit(self):
        p = self.sent()
        self.source.transit_out = False
        self.dest.transit_in = False
        other = self.picking(quantity=15)
        other.move_ids.picked = True
        other.button_validate()
        self.assertEqual(other.state, 'done')
        quant = self.env['stock.quant']._gather(self.product, self.source.lot_stock_id)
        self.assertEqual(sum(quant.mapped('quantity')), 5)
        self.assertEqual(sum(quant.mapped('reserved_quantity')), 5)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(self.product, self.source.lot_stock_id), 0)
        self.assertBlocked(self.picking(quantity=1).button_validate)
        self.received(p)
        self.assertEqual(sum(quant.mapped('quantity')), 0)

    def test_other_lot_quant_identity_is_not_locked(self):
        p = self.sent()
        lot = self.env['stock.lot'].create({'name': 'Independent lot', 'product_id': self.product.id,
                                          'company_id': self.env.company.id})
        self.env['stock.quant']._update_available_quantity(self.product, self.source.lot_stock_id, 2, lot_id=lot)
        quant = self.env['stock.quant']._gather(self.product, self.source.lot_stock_id, lot_id=lot, strict=True)
        quant = quant.filtered(lambda q: q.lot_id == lot)
        quant.write({'location_id': self.dest.lot_stock_id.id})
        self.assertEqual(p.state, 'transit')

    def test_no_receiver_message_and_admin_exception(self):
        self.dest.materially_responsible_employee_id = False
        p = self.picking()
        with self.assertRaisesRegex(UserError, 'Відправлення заблоковано'):
            p.action_send_transit()
        p = p.with_user(self.stock_admin)
        p.action_send_transit()
        self.assertTrue(any('лише адміністратор' in str(m.body) for m in p.message_ids))
        self.received(p, self.stock_admin)

    def test_T25_T26_tracking(self):
        for tracking in ('lot', 'serial'):
            product = self.env['product.product'].create({'name': tracking, 'detailed_type': 'product', 'tracking': tracking})
            lot = self.env['stock.lot'].create({'name': 'VT-' + tracking, 'product_id': product.id, 'company_id': self.env.company.id})
            self.env['stock.quant']._update_available_quantity(product, self.source.lot_stock_id, 1, lot_id=lot)
            p = self.picking(product=product, quantity=1)
            p.action_send_transit()
            self.received(p)
            self.assertEqual(p.move_line_ids.lot_id, lot)
            self.assertEqual(self.env['stock.quant']._get_available_quantity(product, self.dest.lot_stock_id, lot_id=lot, strict=True), 1)

    def test_T27_multiple_moves(self):
        p = self.picking()
        second = self.env['product.product'].create({'name': 'Transit second product', 'detailed_type': 'product'})
        self.env['stock.quant']._update_available_quantity(second, self.source.lot_stock_id, 5)
        p.sudo().move_ids.copy({'picking_id': p.id, 'product_id': second.id, 'state': 'draft'})
        p.sudo().action_confirm()
        p.sudo().action_assign()
        p.action_send_transit()
        self.received(p)
        self.assertEqual(len(p.move_ids), 2)
        self.assertEqual(sum(p.move_ids.mapped('quantity')), 10)

    def test_T28_history(self):
        p = self.sent()
        self.received(p)
        self.assertEqual(p.transit_sender_id, self.sender)
        self.assertEqual(p.transit_receiver_id, self.receiver)
        self.assertTrue(p.transit_sent_at and p.transit_received_at)
        self.assertTrue(any('транзит' in str(m.body) for m in p.sudo().message_ids))

    def test_T29_defaults(self):
        wh = self.env['stock.warehouse'].create({'name': 'No transit default', 'code': 'VTN'})
        self.assertFalse(wh.transit_out or wh.transit_in)

    def test_T31_settings_change(self):
        p = self.sent()
        self.source.transit_out = False
        self.dest.transit_in = False
        self.assertTrue(p.transit_required)
        self.assertEqual(p.button_validate()['res_id'], p.id)
        self.assertEqual(p.state, 'transit')
        self.received(p)

    def test_T30_no_negative_active(self):
        if 'allow_negative_stock' not in self.product._fields:
            self.skipTest('stock_no_negative is not installed')
        self.assertFalse(self.product.allow_negative_stock)
        self.assertFalse(self.source.lot_stock_id.allow_negative_stock)
        p = self.sent()
        self.received(p)
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.quant']._update_available_quantity(self.product, self.source.lot_stock_id, -21)

    def test_partial_dispatch_is_blocked_without_releasing_reserve(self):
        p = self.picking()
        p.move_ids.quantity = 4
        self.assertBlocked(p.action_send_transit)
        self.assertFalse(p.transit_sent_at)

    def test_missing_employee_user_link_fails_closed(self):
        p = self.sent().with_user(self.receiver)
        employee = self.env['hr.employee'].create({'name': self.receiver.name})
        self.dest.materially_responsible_employee_id = self.env['hr.employee.public'].browse(employee.id)
        self.assertBlocked(p.action_receive_transit)

    def test_receiving_rule_does_not_grant_creation_or_early_access(self):
        # A real operation type also contains unsent and cancelled documents.
        # Python record-rule checks must agree with SQL search in that case.
        self.picking(quantity=1)
        cancelled = self.picking(quantity=1)
        cancelled.action_cancel()
        p = self.picking()
        self.assertBlocked(lambda: p.with_user(self.receiver).check_access_rule('read'))
        p.action_send_transit()
        p.with_user(self.receiver).check_access_rule('read')
        p.with_user(self.receiver).check_access_rule('write')
        self.source.int_type_id.with_user(self.receiver).check_access_rule('read')
        self.assertBlocked(lambda: self.source.int_type_id.with_user(self.receiver).check_access_rule('write'))
        self.assertBlocked(lambda: self.env['stock.picking'].with_user(self.receiver).create({
            'picking_type_id': self.source.int_type_id.id,
            'location_id': self.source.lot_stock_id.id, 'location_dest_id': self.dest.lot_stock_id.id,
        }))

    def test_admin_exception_is_scoped_to_transit(self):
        p = self.picking().with_user(self.stock_admin)
        p.check_access_rule('write')
        self.source.transit_out = False
        self.dest.transit_in = False
        self.assertBlocked(lambda: p.check_access_rule('write'))
        # Native warehouse configuration reads receipt/delivery metadata even
        # for a site whose transit flags are both disabled. Only read is granted.
        self.dest.in_type_id.with_user(self.stock_admin).check_access_rule('read')
        self.assertBlocked(lambda: self.dest.in_type_id.with_user(self.stock_admin).check_access_rule('write'))

    def test_receipt_defers_unrelated_transit_preparation(self):
        p = self.sent()
        self.dest.transit_out = True
        waiting = self.env['stock.picking'].create({
            'picking_type_id': self.dest.int_type_id.id,
            'location_id': self.dest.lot_stock_id.id, 'location_dest_id': self.source.lot_stock_id.id,
            'move_ids': [Command.create({'name': self.product.name, 'product_id': self.product.id,
                'product_uom_qty': 5, 'product_uom': self.product.uom_id.id,
                'location_id': self.dest.lot_stock_id.id, 'location_dest_id': self.source.lot_stock_id.id})],
        })
        waiting.action_confirm()
        self.received(p)
        self.assertEqual(p.state, 'done')
        self.assertEqual(waiting.move_ids.quantity, 0)
        waiting.action_assign()
        self.assertEqual(waiting.move_ids.quantity, 5)

    def test_normal_cancel_and_unreserve_remain_available(self):
        p = self.picking()
        p.do_unreserve()
        p.action_cancel()
        self.assertEqual(p.state, 'cancel')

    def test_combined_form_and_status_group(self):
        from lxml import etree
        arch = self.env['stock.picking'].get_view(view_id=self.env.ref('stock.view_picking_form').id, view_type='form')['arch']
        root = etree.fromstring(arch)
        for name in ('action_send_transit', 'action_receive_transit'):
            self.assertTrue(root.xpath("//button[@name='%s']" % name))
        standard = root.xpath("//header/field[@name='state'][@invisible!='not transit_required']")
        self.assertTrue(all('transit_required' in n.get('invisible', '') for n in standard))
        self.assertTrue(root.xpath("//button[@name='button_validate'][contains(@invisible, 'transit_required')]"))
        locations = root.xpath("//sheet/group//field[@name='location_id' or @name='location_dest_id']")
        self.assertTrue(locations)
        self.assertTrue(all('transit_sent_at' in n.get('readonly', '') for n in locations))

    def test_readonly_server_action_diagnostics(self):
        from pathlib import Path
        from odoo.tools.safe_eval import safe_eval
        script = Path(__file__).resolve().parents[1] / 'diagnostics/warehouse_fields_server_action.py'
        with self.assertRaisesRegex(UserError, 'x_allowed_warehouse_ids'):
            safe_eval(script.read_text(encoding='utf8'), {
                'env': self.env, 'UserError': UserError,
            }, mode='exec', nocopy=True)

    def test_T32_T33_discrepancy(self):
        p = self.sent().with_user(self.receiver)
        for quantity in (4, 6):
            p.move_line_ids.transit_received_qty = quantity
            self.assertBlocked(p.action_receive_transit)
            self.assertEqual(p.state, 'transit')
        self.received(p)

    def test_receipt_form_parent_one2many_save(self):
        p = self.sent().with_user(self.receiver)
        line = p.move_line_ids
        # Exact native Barcode _setUser payload, after opening as a receiver.
        self.assertBlocked(lambda: p.with_user(self.sender).write({'user_id': self.sender.id}))
        self.assertBlocked(lambda: p.write({'user_id': self.stranger.id}))
        p.write({'user_id': self.receiver.id})
        self.assertEqual(p.user_id, self.receiver)
        self.assertEqual(p.state, 'transit')
        self.assertEqual(line.quantity, 5)
        p.write({'move_line_ids': [Command.update(line.id, {'transit_received_qty': 5})]})
        self.assertEqual(line.transit_received_qty, 5)
        self.assertBlocked(lambda: p.write({'move_line_ids': [Command.update(line.id, {'quantity': 6})]}))
        self.assertBlocked(lambda: p.with_user(self.sender).write({
            'move_line_ids': [Command.update(line.id, {'transit_received_qty': 5})]}))
        p.action_receive_transit()
        self.assertEqual(p.state, 'done')

    def test_T34_atomic_receipt(self):
        p = self.sent().with_user(self.receiver)
        p.move_line_ids.transit_received_qty = 5
        cls = type(self.env['stock.quant'])
        original = cls._update_available_quantity
        def fail_on_destination(quant, product, location, *args, **kwargs):
            if location == self.dest.lot_stock_id:
                raise UserError('Test failure after source update')
            return original(quant, product, location, *args, **kwargs)
        with patch.object(cls, '_update_available_quantity', fail_on_destination):
            self.assertBlocked(p.action_receive_transit)
        self.assertEqual(p.state, 'transit')
        quant = self.env['stock.quant']._gather(self.product, self.source.lot_stock_id)
        self.assertEqual(sum(quant.mapped('quantity')), 20)
        self.assertEqual(sum(quant.mapped('reserved_quantity')), 5)
        self.assertFalse(p.transit_received_at)
        self.received(p)

    def test_return_wizard_cannot_create_from_transit(self):
        # A writable computed wizard can be submitted with prefilled values,
        # bypassing its normal default computation. Use a normal stock user.
        self.sender.write({'x_allowed_warehouse_ids': [Command.link(self.dest.id)]})
        p = self.sent()
        wizard = self.env['stock.return.picking'].with_user(self.sender).create({
            'picking_id': p.id,
            'product_return_moves': [Command.create({
                'product_id': self.product.id, 'move_id': p.move_ids.id, 'quantity': 1,
            })],
            'move_dest_exists': False,
            'original_location_id': self.source.lot_stock_id.id,
            'parent_location_id': self.source.view_location_id.id,
            'location_id': self.source.lot_stock_id.id,
        })
        self.assertBlocked(wizard.create_returns)
        self.assertFalse(self.env['stock.picking'].search([('return_id', '=', p.id)]))
        self.assertEqual(p.state, 'transit')
        quant = self.env['stock.quant']._gather(self.product, self.source.lot_stock_id)
        self.assertEqual(sum(quant.mapped('quantity')), 20)
        self.assertEqual(sum(quant.mapped('reserved_quantity')), 5)
        self.assertFalse(p.transit_received_at)
        self.received(p)
