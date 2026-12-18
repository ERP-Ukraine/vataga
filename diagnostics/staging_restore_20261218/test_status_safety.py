import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('status_diagnostic', Path(__file__).with_name('erpua_status_readonly.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Safety(unittest.TestCase):
    def test_private_values_are_not_emitted(self):
        payload = {'state': 'failed', 'display_name': 'Build #4233 (failed)',
                   'password': 'PRIVATE_CREDENTIAL', 'config': {'host': 'PRIVATE_HOST'},
                   'logs_url': 'https://PRIVATE_HOST/?token=PRIVATE_CREDENTIAL',
                   'message': 'Authorization Bearer PRIVATE_CREDENTIAL document PRIVATE_DOCUMENT',
                   'error': 'TypeError: Many2many fields res.users.x_allowed_warehouse_ids and res.users.x_allowed_warehouse_ids use the same table and columns'}
        output = json.dumps(module.summarize(payload, 4233))
        self.assertNotIn('PRIVATE_', output)
        self.assertIn('many2many_relation_conflict', output)
        self.assertIn('x_allowed_warehouse_ids', output)

    def test_only_safe_frame_suffixes_are_emitted(self):
        output = module.summarize({'error': 'File "/PRIVATE_HOST/PRIVATE_DATABASE/addons/base/models/ir_model.py", line 31, in _setup_base\nUndefinedColumn: column res_users.x_allowed_warehouse_ids does not exist\nDETAIL: PRIVATE_DOCUMENT'}, 4233)
        self.assertEqual(output['trace_frames'], [{'file': 'addons/base/models/ir_model.py', 'line': 31, 'method': '_setup_base'}])
        self.assertNotIn('PRIVATE_', json.dumps(output))

    def test_redirect_is_refused(self):
        self.assertIsNone(module.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://elsewhere.invalid'))


if __name__ == '__main__':
    unittest.main()
