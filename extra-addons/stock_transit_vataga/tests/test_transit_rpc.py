import json

from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestTransitRPC(HttpCase):
    def test_public_rpc_transit_permissions_and_completion(self):
        source = self.env['stock.warehouse'].create({'name': 'RPC source', 'code': 'VRS', 'transit_out': True})
        dest = self.env['stock.warehouse'].create({'name': 'RPC destination', 'code': 'VRD'})
        product = self.env['product.product'].create({'name': 'RPC product', 'detailed_type': 'product'})
        group = self.env.ref('stock.group_stock_user')
        users = []
        password = 'local-transit-test-only'
        for suffix, warehouses in [('sender', source), ('outsider', dest), ('receiver', self.env['stock.warehouse'])]:
            users.append(self.env['res.users'].with_context(no_reset_password=True).create({
                'name': 'RPC ' + suffix, 'login': 'transit_rpc_' + suffix, 'password': password,
                'email': suffix + '@rpc.example.com',
                'groups_id': [Command.set([self.env.ref('base.group_user').id, group.id])],
                'x_allowed_warehouse_ids': [Command.set(warehouses.ids)],
            }))
        sender, outsider, receiver = users
        employee = self.env['hr.employee'].create({'name': 'RPC receiver', 'user_id': receiver.id})
        dest.materially_responsible_employee_id = self.env['hr.employee.public'].browse(employee.id)
        self.env['ir.rule'].create({
            'name': 'RPC fixture of staging type rule', 'model_id': self.env.ref('stock.model_stock_picking_type').id,
            'groups': [Command.link(group.id)],
            'domain_force': "['|', ('warehouse_id', '=', False), ('warehouse_id', 'in', user.x_allowed_warehouse_ids.ids)]",
        })
        self.env['ir.rule'].create({
            'name': 'RPC fixture of staging picking rule', 'model_id': self.env.ref('stock.model_stock_picking').id,
            'groups': [Command.link(group.id)],
            'domain_force': "['|', '|', ('picking_type_id.warehouse_id', 'in', user.x_allowed_warehouse_ids.ids), ('location_id.warehouse_id', 'in', user.x_allowed_warehouse_ids.ids), ('location_dest_id.warehouse_id', 'in', user.x_allowed_warehouse_ids.ids)]",
        })
        self.env['stock.quant']._update_available_quantity(product, source.lot_stock_id, 3)
        p = self.env['stock.picking'].create({
            'picking_type_id': source.int_type_id.id, 'location_id': source.lot_stock_id.id,
            'location_dest_id': dest.lot_stock_id.id,
            'move_ids': [Command.create({'name': product.name, 'product_id': product.id,
                'product_uom_qty': 3, 'product_uom': product.uom_id.id,
                'location_id': source.lot_stock_id.id, 'location_dest_id': dest.lot_stock_id.id})],
        })
        p.action_confirm()
        p.action_assign()

        def rpc(model, method, args, kwargs=None):
            response = self.url_open('/web/dataset/call_kw/' + model + '/' + method,
                data=json.dumps({'jsonrpc': '2.0', 'method': 'call', 'params': {
                    'model': model, 'method': method, 'args': args, 'kwargs': kwargs or {},
                }, 'id': 1}), headers={'Content-Type': 'application/json'})
            self.assertEqual(response.status_code, 200)
            return response.json()

        self.authenticate(outsider.login, password)
        result = rpc('stock.picking', 'action_send_transit', [[p.id]])
        self.assertEqual(result['error']['data']['name'], 'odoo.exceptions.AccessError')
        self.authenticate(sender.login, password)
        result = rpc('stock.picking', 'button_validate', [[p.id]], {'context': {'_vataga_transit_token': True, 'skip_sanity_check': True}})
        self.assertEqual(result['result']['type'], 'ir.actions.act_window')
        self.assertEqual(result['result']['res_id'], p.id)
        p.invalidate_recordset()
        self.assertEqual(p.state, 'assigned')
        self.assertTrue(rpc('stock.picking', 'action_send_transit', [[p.id]])['result'])
        self.authenticate(receiver.login, password)
        self.assertTrue(rpc('stock.move.line', 'write', [p.move_line_ids.ids, {'transit_received_qty': 3}])['result'])
        self.assertTrue(rpc('stock.picking', 'action_receive_transit', [[p.id]])['result'])
        p.invalidate_recordset()
        self.assertEqual(p.state, 'done')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(product, dest.lot_stock_id), 3)
