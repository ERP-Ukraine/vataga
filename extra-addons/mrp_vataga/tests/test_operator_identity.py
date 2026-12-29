"""Run only on a disposable Enterprise test database, never the shared staging DB."""
import json

from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'vataga_operator_identity')
class TestOperatorIdentity(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.worker_user = cls.env['res.users'].create({
            'name': 'MRP identity test', 'login': 'mrp_identity_test_user',
            'password': 'mrp_identity_disposable_test_password',
            'company_id': company.id, 'company_ids': [(6, 0, [company.id])],
            'groups_id': [(6, 0, [cls.env.ref('base.group_user').id,
                cls.env.ref('mrp.group_mrp_user').id])],
        })
        cls.first, cls.second, cls.outsider = cls.env['hr.employee'].create([
            {'name': 'Identity First', 'company_id': company.id, 'barcode': 'VATAGA-IDENTITY-FIRST', 'user_id': cls.worker_user.id},
            {'name': 'Identity Second', 'company_id': company.id, 'barcode': 'VATAGA-IDENTITY-SECOND', 'pin': '1234'},
            {'name': 'Identity Outsider', 'company_id': company.id, 'barcode': 'VATAGA-IDENTITY-OUTSIDE'},
        ])
        cls.center = cls.env['mrp.workcenter'].create({
            'name': 'Identity isolated center', 'company_id': company.id,
            'employee_ids': [(6, 0, (cls.first | cls.second).ids)],
        })

    def rpc(self, model, method, args, kwargs=None):
        response = self.url_open('/web/dataset/call_kw/' + model + '/' + method,
            data=json.dumps({'jsonrpc': '2.0', 'method': 'call', 'params': {
                'model': model, 'method': method, 'args': args, 'kwargs': kwargs or {}}}),
            headers={'Content-Type': 'application/json'})
        return json.loads(response.content)

    def owner(self):
        result = self.rpc('hr.employee', 'get_session_owner', [[]])
        self.assertNotIn('error', result)
        return result['result']

    def login(self, employee, badge, pin=False):
        return self.rpc('hr.employee', 'login', [employee.id, pin], {
            'vataga_workcenter_id': self.center.id, 'vataga_barcode': badge})

    def test_native_login_pin_and_direct_rpc_boundary(self):
        self.authenticate(self.worker_user.login, 'mrp_identity_disposable_test_password')
        time_count = self.env['mrp.workcenter.productivity'].search_count([])
        attendance_count = self.env['hr.attendance'].search_count([]) if 'hr.attendance' in self.env.registry else None
        initial = self.rpc('hr.employee', 'get_all_employees', [[], True])
        self.assertNotIn('error', initial)
        self.assertEqual(self.owner(), [], 'linked Odoo user must still present a badge on first entry')
        # Native get_employee_barcode is a record method: the center ID is
        # consumed by call_kw, not passed as a second Python argument.
        lookup = self.rpc('mrp.workcenter', 'get_employee_barcode',
            [self.center.id, 'VATAGA-IDENTITY-FIRST'])
        self.assertNotIn('error', lookup)
        self.assertEqual(lookup['result'], self.first.id)
        result = self.login(self.first, 'VATAGA-IDENTITY-FIRST')
        self.assertNotIn('error', result)
        self.assertTrue(result['result'])
        self.assertEqual(self.owner(), [self.first.id])
        # Neither a known colleague's badge, an unknown badge, an outsider,
        # a direct native call, nor a forged context can impersonate the target.
        for result in [
            self.login(self.second, 'VATAGA-IDENTITY-FIRST'),
            self.login(self.second, 'UNKNOWN-IDENTITY-BADGE'),
            self.login(self.outsider, 'VATAGA-IDENTITY-OUTSIDE'),
            self.rpc('hr.employee', 'login', [self.second.id, '1234']),
            self.rpc('hr.employee', 'login', [self.second.id, '1234'], {
                'context': {'vataga_identity_verified': True}}),
        ]:
            self.assertIn('error', result)
            self.assertIn(result['error']['data']['name'], (
                'odoo.exceptions.AccessError', 'odoo.exceptions.UserError'))
            self.assertEqual(self.owner(), [self.first.id])
        # The native PIN checker may validate a PIN, but must not itself
        # select another owner without the badge-protected login.
        pin_check = self.rpc('hr.employee', 'pin_validation', [self.second.id, '1234'])
        self.assertNotIn('error', pin_check)
        self.assertEqual(self.owner(), [self.first.id])
        for pin in [False, '0000']:
            result = self.login(self.second, 'VATAGA-IDENTITY-SECOND', pin)
            self.assertNotIn('error', result)
            self.assertFalse(result['result'])
            self.assertEqual(self.owner(), [self.first.id])
        result = self.login(self.second, 'VATAGA-IDENTITY-SECOND', '1234')
        self.assertNotIn('error', result)
        self.assertTrue(result['result'])
        self.assertEqual(self.owner(), [self.second.id])
        result = self.login(self.second, 'VATAGA-IDENTITY-SECOND', '1234')
        self.assertNotIn('error', result)
        self.assertTrue(result['result'])
        snapshot = self.rpc('hr.employee', 'get_all_employees', [[], True])
        self.assertNotIn('error', snapshot)
        self.assertEqual(self.owner(), [self.second.id], 'first-load flag must not bypass the badge')
        for employee in snapshot['result']['all']:
            self.assertLessEqual(set(employee), {'id', 'name'})
        self.assertEqual(self.env['mrp.workcenter.productivity'].search_count([]), time_count)
        if attendance_count is not None:
            self.assertEqual(self.env['hr.attendance'].search_count([]), attendance_count)

    def test_unconfigured_center_and_removed_permission_cannot_login(self):
        self.authenticate(self.worker_user.login, 'mrp_identity_disposable_test_password')
        self.center.employee_ids = False
        self.env.flush_all()
        self.assertIn('error', self.login(self.first, 'VATAGA-IDENTITY-FIRST'))

    def test_initial_roster_contract_without_implicit_login(self):
        # Regression: forcing native login=False used to omit `all`. The
        # unmodified Enterprise hook then did undefined.find on first load.
        self.authenticate(self.worker_user.login, 'mrp_identity_disposable_test_password')
        for args, kwargs in [([[], True], None), ([[]], {'login': True})]:
            snapshot = self.rpc('hr.employee', 'get_all_employees', args, kwargs)
            self.assertNotIn('error', snapshot)
            self.assertIsInstance(snapshot['result']['all'], list)
            self.assertEqual(snapshot['result']['all'], [])
            self.assertEqual(snapshot['result']['connected'], [])
            self.assertEqual(self.owner(), [], 'loading the roster must not identify the linked employee')

        self.assertTrue(self.login(self.first, 'VATAGA-IDENTITY-FIRST')['result'])
        for expected in [self.first, self.second]:
            if expected == self.second:
                self.assertTrue(self.login(self.second, 'VATAGA-IDENTITY-SECOND', '1234')['result'])
            # First load and page refresh must contain every connected name.
            for unused in range(2):
                snapshot = self.rpc('hr.employee', 'get_all_employees', [[], True])
                self.assertNotIn('error', snapshot)
                data = snapshot['result']
                self.assertIsInstance(data['all'], list)
                names = {employee['id']: employee['name'] for employee in data['all']}
                self.assertTrue({row['id'] for row in data['connected']} <= names.keys())
                self.assertIn(expected.id, names)
                self.assertEqual(self.owner(), [expected.id])
                for employee in data['all']:
                    self.assertEqual(set(employee), {'id', 'name'})
                for employee in data['connected']:
                    self.assertNotIn('pin', employee)
                    self.assertNotIn('barcode', employee)
        # Native refresh=False remains a read, not a new login, and keeps owner.
        snapshot = self.rpc('hr.employee', 'get_all_employees', [[], False])
        self.assertNotIn('error', snapshot)
        self.assertEqual(self.owner(), [self.second.id])
