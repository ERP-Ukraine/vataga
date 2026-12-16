"""Upgrade orchestration checks; actual SQL is exercised by the staging UI probe."""
import importlib.util
from types import SimpleNamespace as NS
import unittest

from test_demand_allocation import ROOT, methods


spec = importlib.util.spec_from_file_location('demand_migration_utils', ROOT / 'sale_demand_vataga/migration_utils.py')
upgrade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upgrade)


class Cursor:
    def __init__(self, existing=False, total=25001):
        self.existing, self.total = existing, total
        self.calls, self.rows, self.rowcount = [], [], 0

    def execute(self, query, params=None):
        self.calls.append((query, params))
        self.rowcount = 0
        if query.startswith('SELECT to_regclass'):
            self.rows = [('existing' if self.existing else None,)]
        elif query.startswith('SELECT id FROM'):
            last, size = params
            self.rows = [(i,) for i in range(last + 1, min(last + size, self.total) + 1)]
        elif 'INSERT INTO' in query:
            assert params[0:2] == params[2:4], 'cleanup must use the same bounded ID range'
            assert 'WHERE r.line_id > %s AND r.line_id <= %s' in query
            self.rowcount = params[1] - params[0]
            self.rows = [(self.rowcount, 0 if self.existing else self.rowcount, 0)]

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows


class TestDemandUpgrade(unittest.TestCase):
    def test_cold_upgrade_uses_bounded_sql_batches_only(self):
        for kind in upgrade.RELATIONS:
            cr = Cursor()
            result = upgrade.prepare_relation(cr, kind)
            self.assertEqual((result['scanned'], result['batches'], result['pairs']), (25001, 3, 25001))
            scans = [(query, params) for query, params in cr.calls if query.startswith('SELECT id FROM')]
            self.assertTrue(all(params[1] == 10000 for query, params in scans))
            self.assertEqual([params[0] for query, params in scans], [0, 10000, 20000, 25001])
            self.assertFalse(any(query.lstrip().upper().startswith(('UPDATE ', 'DELETE ', 'TRUNCATE '))
                                 for query, params in cr.calls))
            self.assertFalse(hasattr(cr, 'commit'))
            inserts = [i for i, (query, params) in enumerate(cr.calls) if 'INSERT INTO' in query]
            fk_checks = [i for i, (query, params) in enumerate(cr.calls) if query.startswith('ALTER TABLE')]
            self.assertGreater(fk_checks[0], max(inserts))

    def test_existing_relation_is_checked_without_recreating_schema(self):
        cr = Cursor(existing=True)
        result = upgrade.prepare_relation(cr, 'invoice')
        self.assertFalse(result['created'])
        self.assertEqual(result['scanned'], 25001)
        self.assertEqual((result['inserted'], result['deleted']), (0, 0))
        self.assertFalse(any(query.startswith(('CREATE TABLE', 'ALTER TABLE')) for query, params in cr.calls))

    def test_probe_only_creates_temporary_relations(self):
        cr = Cursor(total=2)
        result = upgrade.prepare_relation(cr, 'purchase', diagnostic=True)
        self.assertEqual(result['relation'], 'demand_upgrade_probe_purchase')
        ddl = [query for query, params in cr.calls if query.startswith('CREATE')]
        self.assertIn('CREATE TEMP TABLE', ddl[0])
        self.assertIn('ON COMMIT DROP', ddl[0])
        self.assertFalse(any(query.startswith('ALTER TABLE') for query, params in cr.calls))

    def test_unknown_identifier_or_unbounded_batch_rejected(self):
        for kind, size in [('invoice; DROP TABLE x', 100), ('invoice', 0), ('invoice', 10001)]:
            cr = Cursor()
            with self.assertRaises(ValueError):
                upgrade.prepare_relation(cr, kind, size)
            self.assertFalse(cr.calls)

    def test_account_existence_checked_once_per_compute_batch(self):
        calls = []
        class Accounts:
            def browse(self, ids):
                ids = list(ids)
                return NS(ids=ids, exists=lambda: calls.append(ids) or NS(ids=[i for i in ids if i in (1, 2)]))
        lines = [NS(id=i, _get_demand_contract_shares=lambda: {1: .5, 2: .5, 999: 1, 3: 0})
                 for i in range(15000)]
        class Batch(list):
            env = {'account.analytic.account': Accounts()}
        compute = methods('sale_demand_vataga', 'models/demand_allocation.py',
                          'DemandAllocationMixin', ['_compute_demand_contract_ids'])['_compute_demand_contract_ids']
        compute(Batch(lines))
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(line.demand_contract_ids.ids == [1, 2] for line in lines))


if __name__ == '__main__':
    unittest.main()
