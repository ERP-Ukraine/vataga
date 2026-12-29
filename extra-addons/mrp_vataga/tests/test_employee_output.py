from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from ..models.employee_output import replace_employee_output


@tagged('post_install', '-at_install')
class TestEmployeeOutput(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({'name': 'Employee output test', 'type': 'product'})
        cls.center = cls.env['mrp.workcenter'].create({'name': 'Employee output isolated center'})
        cls.production = cls.env['mrp.production'].create({'product_id': cls.product.id, 'product_qty': 100})
        cls.production.action_confirm()
        cls.workorder = cls.env['mrp.workorder'].create({
            'name': 'Employee output isolated operation', 'production_id': cls.production.id,
            'workcenter_id': cls.center.id, 'product_uom_id': cls.product.uom_id.id,
            'state': 'ready',
        })
        cls.first, cls.second = cls.env['hr.employee'].create([
            {'name': 'Employee output first', 'company_id': cls.env.company.id},
            {'name': 'Employee output second', 'company_id': cls.env.company.id},
        ])

    def _set(self, employee, value, previous):
        with patch.object(type(self.env['hr.employee']), 'get_session_owner', return_value=[employee.id]):
            return self.workorder.register_employee_production(employee.id, value, previous)

    def test_two_employees_correction_retry_and_no_stock_posting(self):
        moves = self.production.move_raw_ids | self.production.move_finished_ids
        before = moves.read(['state', 'quantity', 'product_uom_qty'])
        self._set(self.first, 40, 0)
        self._set(self.second, 60, 0)
        self.assertEqual(self.workorder.vataga_employee_progress['total'], 100)
        self._set(self.second, 60, 0)  # retried confirmation
        self.assertEqual(self.workorder.vataga_employee_progress['total'], 100)
        self._set(self.second, 55, 60)
        self.assertEqual(self.workorder.vataga_employee_progress['total'], 95)
        self._set(self.second, 60, 55)
        self.assertEqual(self.workorder.vataga_employee_progress['total'], 100)
        self.assertTrue(all(move.state != 'done' for move in moves))
        self.assertEqual(self.production.qty_producing, 100)
        self.assertNotEqual(self.workorder.state, 'done')
        self.assertFalse(self.production.qty_produced)

    def test_stale_invalid_and_wrong_employee_rejected(self):
        self._set(self.first, 40, 0)
        with self.assertRaises(UserError):
            self._set(self.first, 30, 0)
        for quantity in [-1, float('inf'), float('nan')]:
            with self.assertRaises(UserError):
                self._set(self.first, quantity, 40)
        with patch.object(type(self.env['hr.employee']), 'get_session_owner', return_value=[self.first.id]):
            with self.assertRaises(AccessError):
                self.workorder.register_employee_production(self.second.id, 60, 0)
        with self.assertRaises(AccessError):
            self.workorder.write({'vataga_employee_quantities': {str(self.first.id): 999}})

    def test_new_order_does_not_copy_employee_results(self):
        self._set(self.first, 40, 0)
        copied = self.workorder.copy({'name': 'Another isolated operation'})
        self.assertFalse(copied.vataga_employee_quantities)

    def test_native_employee_time_sources_remain_separate(self):
        self.assertEqual(sum(replace_employee_output({'1': 40}, 2, 60, 0).values()), 100)
        loss = self.env.ref('mrp.block_reason7')
        self.env['mrp.workcenter.productivity'].create([
            {'workorder_id': self.workorder.id, 'workcenter_id': self.center.id,
             'employee_id': self.first.id, 'loss_id': loss.id,
             'date_start': '2026-12-14 09:00:00', 'date_end': '2026-12-14 09:02:00'},
            {'workorder_id': self.workorder.id, 'workcenter_id': self.center.id,
             'employee_id': self.second.id, 'loss_id': loss.id,
             'date_start': '2026-12-14 09:02:00', 'date_end': '2026-12-14 09:03:00'},
        ])
        self._set(self.first, 40, 0)
        self._set(self.second, 60, 0)
        rows = {row['id']: row for row in self.workorder.vataga_employee_progress['rows']}
        self.assertEqual(rows[self.first.id]['minutes'], 2)
        self.assertEqual(rows[self.second.id]['minutes'], 1)
