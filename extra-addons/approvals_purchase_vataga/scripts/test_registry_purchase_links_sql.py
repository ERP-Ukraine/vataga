"""Actual addon SQL against disposable local PostgreSQL TEMP tables.

No Enterprise registry/ACL claim. Source/PO visibility queries are fixture
inputs; the matching, aggregation, search predicates and empty semantics are
the actual runtime methods. Refuses any non-localhost/non-test-port DSN.
"""
import argparse
import importlib
from pathlib import Path
import sys
from types import SimpleNamespace

import psycopg2


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--odoo-source', type=Path, required=True)
    parser.add_argument('--dsn', required=True)
    args = parser.parse_args()
    dsn = psycopg2.extensions.parse_dsn(args.dsn)
    if dsn.get('host') != '127.0.0.1' or dsn.get('port') != '55491':
        raise SystemExit('Only the dedicated local test server 127.0.0.1:55491 is allowed')
    sys.path.insert(0, str(args.odoo_source))
    from odoo.tools import SQL, config
    from odoo.tools.query import Query
    from odoo.modules.module import initialize_sys_path
    addon = Path(__file__).resolve().parents[1]
    config['addons_path'] = ','.join((str(args.odoo_source / 'addons'), str(addon.parent)))
    initialize_sys_path()
    module = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.registry_purchase_links')
    methods = module.ApprovalProductLine
    connection = psycopg2.connect(args.dsn)
    try:
        cursor = connection.cursor()
        cursor.execute('SET search_path TO pg_temp')
        cursor.execute('CREATE TEMP TABLE approval_product_line (id int PRIMARY KEY, approval_request_id int, product_id int, purchase_order_line_id int)')
        cursor.execute('CREATE TEMP TABLE purchase_order (id int PRIMARY KEY, name varchar, vataga_lineage_tracked bool)')
        cursor.execute('CREATE TEMP TABLE purchase_order_line (id int PRIMARY KEY, order_id int, product_id int)')
        cursor.execute('CREATE TEMP TABLE vataga_po_approval_rel (order_id int, request_id int)')
        cursor.execute('CREATE TEMP TABLE vataga_pol_approval_line_rel (purchase_line_id int, approval_line_id int)')
        cursor.execute('INSERT INTO approval_product_line VALUES (1,101,11,201),(2,101,12,202),(3,101,13,NULL),(4,102,11,203),(5,102,11,NULL),(6,103,14,213),(7,104,NULL,NULL)')
        cursor.execute("INSERT INTO purchase_order VALUES (301,'P1',false),(302,'P2',false),(303,'P3',false),(304,'P4',true),(305,'PLAIN',false),(306,'ORIG',false),(307,'AMBIG',false),(308,'EXACT',true),(309,'ADDED',true),(310,'HIDDEN',true),(311,'HISTORY',false)")
        cursor.execute('INSERT INTO purchase_order_line VALUES (201,301,11),(202,302,12),(203,306,11),(204,303,13),(205,304,11),(206,304,11),(207,305,11),(208,307,11),(209,308,11),(210,309,11),(211,310,11),(212,304,99),(213,311,14),(214,304,12)')
        cursor.execute('INSERT INTO vataga_po_approval_rel VALUES (301,101),(302,101),(303,101),(304,101),(306,102),(307,102),(308,102),(309,102),(310,101)')
        cursor.execute('INSERT INTO vataga_pol_approval_line_rel VALUES (205,1),(206,1),(209,4),(211,1),(214,1)')
        cursor.execute("INSERT INTO purchase_order VALUES (312,'UNIQUE_ADDED',true)")
        cursor.execute('INSERT INTO purchase_order_line VALUES (215,312,11)')
        cursor.execute('INSERT INTO vataga_po_approval_rel VALUES (312,101)')

        class Cursor:
            def execute(self, sql):
                cursor.execute(sql.code, sql.params)
            def fetchall(self):
                return cursor.fetchall()

        class Env(dict):
            cr = Cursor()

        neutral = SimpleNamespace(flush_model=lambda fields: None,
                                  check_field_access_rights=lambda *args: None)

        class Records(list):
            _table = 'approval_product_line'
            env = Env({'purchase.order': neutral, 'purchase.order.line': neutral})
            ids = property(lambda self: [line.id for line in self])
            check_access_rights = lambda *args, **kwargs: True
            check_field_access_rights = lambda *args: None
            flush_model = lambda *args: None
            _vataga_purchase_matches_sql = methods._vataga_purchase_matches_sql
            _field_to_sql = methods._field_to_sql
            _search_vataga_purchase_numbers = methods._search_vataga_purchase_numbers
            _compute_vataga_purchase_documents = methods._compute_vataga_purchase_documents

            def _vataga_readable_purchase_lines(self):
                query = Query(self.env.cr, 'purchase_order_line')
                query.add_where(SQL('order_id != %s', 310))
                return query

            def _search(self, domain, order=None):
                query = Query(self.env.cr, self._table)
                # Source5 is hidden to this fixture user; it must STILL prevent
                # a guessed historical relation for source4's duplicate product.
                query.add_where(SQL('%s != %s', SQL.identifier(self._table, 'id'), 5))
                for leaf in domain:
                    if leaf[0] == 'id' and leaf[1] == 'in':
                        query.add_where(SQL('%s IN %s', SQL.identifier(self._table, 'id'), tuple(leaf[2])))
                return query

        records = Records(SimpleNamespace(id=i) for i in (1, 2, 3, 4, 6, 7))
        records._compute_vataga_purchase_documents()
        observed = {line.id: line.vataga_purchase_order_numbers for line in records}
        assert observed == {1: 'P1, P4, UNIQUE_ADDED', 2: 'P2', 3: 'P3', 4: 'EXACT, ORIG', 6: 'HISTORY', 7: False}, observed
        assert records[0].vataga_purchase_documents == [{'id':301,'name':'P1'}, {'id':304,'name':'P4'}, {'id':312,'name':'UNIQUE_ADDED'}]
        print('PASS native, old special copy, exact lineage, duplicate-product ambiguity (including hidden sibling), unrelated/edited/new lines, ordinary copy, dedup, history and visibility-input masking')

        query = records._search([])
        column = records._field_to_sql(records._table, 'vataga_purchase_order_numbers', query)
        assert records._field_to_sql(records._table, 'vataga_purchase_order_numbers', query) == column
        cursor.execute(query.select(SQL.identifier(records._table, 'id'), column).code,
                       query.select(SQL.identifier(records._table, 'id'), column).params)
        assert dict(cursor.fetchall()) == {key: value or None for key,value in observed.items()}
        print('PASS SQL projection equals Python compute for every visible row, including empty')

        def search(operator, value):
            query = records._search_vataga_purchase_numbers(operator, value)[0][2]
            sql = query.subselect()
            cursor.execute(sql.code, sql.params)
            return {row[0] for row in cursor.fetchall()}

        assert search('ilike', 'P4') == {1}
        assert search('=', 'P1, P4, UNIQUE_ADDED') == {1}
        assert search('not ilike', 'P4') == {2,3,4,6,7}
        assert search('=', False) == {7}
        assert search('!=', False) == {1,2,3,4,6}
        assert search('in', ['P2', False]) == {2,7}
        assert search('not in', ['P2', False]) == {1,3,4,6}
        assert search('ilike', 'HIDDEN') == set()
        assert search('ilike', "%' OR 1=1 --") == set()
        print('PASS membership text search, exact group domain, NULL/negative/in-list filters and parameterized input')

        cursor.execute('DELETE FROM purchase_order_line WHERE id=201')
        records._compute_vataga_purchase_documents()
        assert records[0].vataga_purchase_order_numbers == 'P4, UNIQUE_ADDED'
        assert records[2].vataga_purchase_order_numbers == 'P3'
        print('PASS removing original item retains its exact special-copy evidence without rewiring the native FK')
        print('All SQL probes passed; TEMP tables rolled back. Not an Enterprise ORM or real-role test.')
    finally:
        connection.rollback()
        connection.close()


if __name__ == '__main__':
    main()
