"""Exercise the real report methods without importing/running Odoo.

Run: python -m unittest discover -s extra-addons/product_alternatives_vataga/tests/portable -v
The small record doubles stand in for ORM records, never for allocation code.
"""
import ast
import contextlib
import hashlib
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[3]


def methods(module, filename, classname, names):
    tree = ast.parse((ROOT / module / filename).read_text(encoding='utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classname)
    scope = {}
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            node.decorator_list = []
            exec(compile(ast.Module(body=[node], type_ignores=[]), filename, 'exec'), scope)
    return {name: scope[name] for name in names}


class Records(list):
    def sorted(self, name):
        return Records(sorted(self, key=lambda rec: getattr(rec, name)))

    def filtered(self, predicate):
        return Records(r for r in self if predicate(r))

    def mapped(self, name):
        return [getattr(r, name) for r in self]

    def __or__(self, other):
        return Records({r.id: r for r in [*self, *other]}.values())

    @property
    def move_ids(self):
        return Records(m for rec in self for m in rec.move_ids)

    @property
    def returned_move_ids(self):
        return Records(m for rec in self for m in rec.returned_move_ids)


class Uom:
    def __init__(self, factor=1):
        self.factor = factor

    def _compute_quantity(self, quantity, target, round=True):
        value = quantity * self.factor / target.factor
        return float(int(value + 0.5)) if round else value


class Line:
    def ensure_one(self):
        pass

    def __getitem__(self, key):
        return getattr(self, key)

    def _get_purchase_lines_for_analog_origin(self):
        return self.purchases


for key, value in methods('sale_demand_vataga', 'models/demand_allocation.py',
                          'DemandAllocationMixin', ['_get_demand_contract_shares',
                          '_get_demand_contract_share']).items():
    setattr(Line, key, value)


class Report:
    def __init__(self, contract, invoices, purchases):
        self.sale_contract_id = NS(id=contract)
        self.invoices = Records(invoices)
        self.purchases = Records(purchases)
        self.product_id = NS(uom_id=Uom())
        self.kit_bom_ids = []
        self.need_to_purchase_ids = Records([NS(product_qty=14000)])

    def ensure_one(self):
        pass

    def __iter__(self):
        return iter([self])

    def _get_related_invoice_lines_for_products(self, *args, all_contracts=False):
        return self.invoices if all_contracts else self.invoices.filtered(
            lambda l: l._get_demand_contract_share(self.sale_contract_id))

    def _get_related_purchase_contract_lines_for_products(self, *args):
        return self.purchases.filtered(lambda l: l._get_demand_contract_share(self.sale_contract_id))

    def _get_direct_rollup_products(self):
        return True

    def _sum_kit_invoice_quantity(self):
        return 0

    def _sum_kit_received_quantity(self):
        return 0


for key, value in methods('product_alternatives_vataga', 'models/product_alternative.py',
                          'ProductAnalytic', ['_sum_invoice_quantity_for_products',
                          '_sum_purchase_quantity_for_products', '_compute_numbers',
                          '_compute_qty_received']).items():
    setattr(Report, key, value)


def line(distribution, quantity=14000, received=6000, kind='in_invoice', header=None, factor=1):
    result = Line()
    result.id = 1
    result._name = 'account.move.line'
    result.analytic_distribution = distribution
    result.seller_contract_id = None
    result.move_id = NS(seller_contract_id=header, _fields={'seller_contract_id'},
                        reversed_entry_id=False)
    result.order_id = result.move_id
    result.move_type = kind
    result.quantity = quantity
    result.qty_received = received
    result.product_uom_id = result.product_uom = Uom(factor)
    result.product_id = result.company_id = 1
    result.purchases = Records()
    return result


class TestAllocation(unittest.TestCase):
    def report(self, contract, invoices, purchases):
        report = Report(contract, invoices, purchases)
        report._compute_numbers()
        report._compute_qty_received()
        return report

    def test_matrix_and_no_double_count(self):
        for percentages, expected in [([100], [14000]), ([50, 50], [7000, 7000]),
                ([70, 30], [9800, 4200]), ([50, 30, 20], [7000, 4200, 2800])]:
            with self.subTest(percentages=percentages):
                distribution = {str(i+1): p for i, p in enumerate(percentages)}
                invoice = line(distribution)
                purchase = line(distribution, received=14000)
                reports = [self.report(i+1, [invoice], [purchase]) for i in range(len(expected))]
                self.assertEqual([r.in_invoice for r in reports], expected)
                self.assertEqual([r.qty_received for r in reports], expected)
                self.assertEqual([r.closed for r in reports], [p / 100 for p in percentages])
                self.assertEqual(sum(r.in_invoice for r in reports), 14000)

    def test_partial_receipt_different_distributions_and_edits(self):
        invoice = line({'1': 70, '2': 30})
        purchase = line({'1': 50, '2': 50})
        self.assertEqual([(self.report(i, [invoice], [purchase]).in_invoice,
                           self.report(i, [invoice], [purchase]).qty_received)
                          for i in [1, 2]], [(9800, 3000), (4200, 3000)])
        invoice.analytic_distribution = {'2': 100}
        self.assertEqual(self.report(1, [invoice], [purchase]).in_invoice, 0)
        self.assertEqual(self.report(2, [invoice], [purchase]).in_invoice, 14000)

    def test_header_fallback_and_line_priority(self):
        record = line({}, header=NS(id=1))
        self.assertEqual(record._get_demand_contract_shares(), {1: 1})
        record.analytic_distribution = {'2': 100}
        self.assertEqual(record._get_demand_contract_share(NS(id=1)), 0)
        self.assertEqual(record._get_demand_contract_share(NS(id=2)), 1)
        record.analytic_distribution = {'99': 100}  # another plan does not imply a contract
        self.assertEqual(record._get_demand_contract_share(NS(id=1)), 0)
        record.analytic_distribution = {'1': 0, '2': 100}
        self.assertEqual(record._get_demand_contract_share(NS(id=1)), 0)

    def test_composite_keys_sum_exact_accounts(self):
        record = line({'1,91': 20, '1,92': 50, '2,91': 30})
        self.assertEqual(record._get_demand_contract_share(NS(id=1)), .7)
        self.assertEqual(record._get_demand_contract_share(NS(id=2)), .3)
        self.assertEqual(record._get_demand_contract_share(NS(id=11)), 0)

    def test_uom_before_allocation_without_rounding(self):
        invoice = line({'1': 50, '2': 50}, quantity=1, factor=12)
        purchase = line({'1': 50, '2': 50}, received=1)
        report = self.report(1, [invoice], [purchase])
        self.assertEqual(report.in_invoice, 6)
        self.assertEqual(report.qty_received, .5)

    def test_kit_ratio_uom_variant_and_base_modules(self):
        component = NS(id=1, uom_id=Uom())
        kit = NS(id=2, uom_id=Uom(), _get_analog_rollup_products=lambda: True)
        bom = NS(product_id=Records([kit]),
                 product_tmpl_id=NS(product_variant_ids=Records([kit])),
                 product_qty=2, product_uom_id=Uom(),
                 bom_line_ids=Records([NS(product_id=component, product_qty=6,
                                         product_uom_id=Uom())]))
        invoice = line({'1': 70, '2': 30}, quantity=10)
        purchase = line({'1': 70, '2': 30}, quantity=10, received=4)
        invoice.product_id = purchase.product_id = kit
        invoice.move_id.state = 'posted'
        purchase.order_id.state = 'purchase'
        for contract, expected_invoice, expected_received in [(1, 21, 8.4), (2, 9, 3.6)]:
            report = Report(contract, [invoice], [purchase])
            report.product_id = component
            report.kit_bom_ids = [bom]
            report._get_direct_rollup_products = lambda: False
            kit_methods = methods('product_alternatives_vataga', 'models/product_alternative.py',
                                  'ProductAnalytic', ['_sum_kit_invoice_quantity', '_sum_kit_received_quantity'])
            for name, method in kit_methods.items():
                setattr(report, name, method.__get__(report))
            report._compute_numbers()
            report._compute_qty_received()
            self.assertAlmostEqual(report.in_invoice, expected_invoice)
            self.assertAlmostEqual(report.qty_received, expected_received)
            report.sale_contract_id.demand_move_line_ids = Records([invoice])
            report.sale_contract_id.demand_purchase_line_ids = Records([purchase])
            base_invoice = methods('sale_demand_vataga', 'models/product.py', 'ProductAnalytic', ['_compute_numbers'])['_compute_numbers']
            base_received = methods('purchase_demand_vataga', 'models/product.py', 'ProductAnalytic', ['_compute_qty_received'])['_compute_qty_received']
            base_invoice(report)
            base_received(report)
            self.assertAlmostEqual(report.in_invoice, expected_invoice)
            self.assertAlmostEqual(report.qty_received, expected_received)

    def test_reversal_and_negative_quantity(self):
        invoice = line({'1': 70, '2': 30})
        refund = line({'1': 70, '2': 30}, kind='in_refund')
        refund.id = 2
        refund.move_id.reversed_entry_id = True
        for contract in [1, 2]:
            self.assertEqual(self.report(contract, [invoice, refund], []).in_invoice, 0)
        invoice.quantity = -100
        self.assertEqual(self.report(1, [invoice], []).in_invoice, -70)

    def test_price_credit_does_not_reduce_quantity(self):
        invoice = line({'1': 50, '2': 50})
        refund = line({'1': 50, '2': 50}, kind='in_refund')
        refund.id = 2
        self.assertEqual(self.report(1, [invoice, refund], []).in_invoice, 7000)

    def test_supplier_returns_cap_shared_by_credit_notes(self):
        invoice = line({'1': 50, '2': 50})
        returned = NS(id=42, state='done', product_id=1, company_id=1,
                      location_id=NS(usage='internal'), location_dest_id=NS(usage='supplier'),
                      _is_purchase_return=lambda: True, product_uom=Uom(), quantity=4000,
                      returned_move_ids=Records())
        refunds = [line({'1': 50, '2': 50}, quantity=3000, kind='in_refund') for _ in range(2)]
        for index, refund in enumerate(refunds, 2):
            refund.id = index
            refund.purchases = Records([NS(id=50, product_id=1, company_id=1,
                                          move_ids=Records([returned]))])
        for contract in [1, 2]:
            self.assertEqual(self.report(contract, [invoice, *refunds], []).in_invoice, 5000)
        refunds[0].analytic_distribution = {'1': 100}
        refunds[1].analytic_distribution = {'2': 100}
        reports = [self.report(contract, [invoice, *refunds], []) for contract in [1, 2]]
        self.assertEqual([r.in_invoice for r in reports], [4000, 6000])
        self.assertEqual(sum(r.in_invoice for r in reports), 10000)

    def test_orm_dependencies_cover_all_contracts(self):
        for module, path in [('sale_demand_vataga', 'models/product.py'),
                             ('purchase_demand_vataga', 'models/product.py'),
                             ('product_alternatives_vataga', 'models/product_alternative.py')]:
            tree = ast.parse((ROOT / module / path).read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in ('_compute_numbers', '_compute_qty_received', '_get_invoice_quantity_dependencies'):
                    strings = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
                    self.assertFalse(any('seller_move_line_ids' in s or 'seller_purchase_line_ids' in s for s in strings))

    def test_reversal_create_preserves_split_and_normal_header_initialization(self):
        class Lines(Records):
            def filtered(self, predicate):
                return Lines(super().filtered(predicate))

            def _compute_analytic_distribution(self):
                for record in self:
                    record.analytic_distribution = {'1': 100}

        class Moves(Records):
            def filtered(self, predicate):
                return Moves(super().filtered(predicate))

            @property
            def invoice_line_ids(self):
                return Lines(line for move in self for line in move.invoice_line_ids)

        class Base:
            def create(self, vals_list):
                return self.moves

        tree = ast.parse((ROOT / 'account_vataga/models/account_move.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AccountMove')
        create = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'create')
        create.decorator_list = []
        cls.bases = [ast.Name(id='Base', ctx=ast.Load())]
        cls.body = [create]
        scope = {'Base': Base}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), 'account_move.py', 'exec'), scope)
        model = scope['AccountMove']()
        split = {'1,91': 50, '2,91': 50}
        reversed_line = NS(display_type='product', analytic_distribution=split.copy())
        regular_line = NS(display_type='product', analytic_distribution={})
        model.moves = Moves([
            NS(_has_analytic_header=lambda: True, reversed_entry_id=True, invoice_line_ids=Lines([reversed_line])),
            NS(_has_analytic_header=lambda: True, reversed_entry_id=False, invoice_line_ids=Lines([regular_line])),
        ])
        model.create([{}, {}])
        self.assertEqual(reversed_line.analytic_distribution, split)
        self.assertEqual(regular_line.analytic_distribution, {'1': 100})

    def test_all_changed_python_parses(self):
        for module in ['sale_demand_vataga', 'purchase_demand_vataga', 'product_alternatives_vataga', 'account_vataga']:
            for path in (ROOT / module).rglob('*.py'):
                ast.parse(path.read_text(encoding='utf-8'), str(path))

    def test_recompute_ui_preview_guard_and_integrity_failure(self):
        loaded = methods('sale_demand_vataga', 'wizard/demand_recompute.py',
                         'DemandRecomputeWizard', ['_run', '_signature', '_check_operator'])
        for method in loaded.values():
            method.__globals__.update({
                'time': time, 'threading': threading, 'hashlib': hashlib, 'json': json,
                'UserError': ValueError, 'AccessError': PermissionError, '_': lambda s: s,
                'fields': NS(Date=NS(to_string=str)),
            })
        class Wizard:
            _run = loaded['_run']
            _signature = loaded['_signature']
            _check_operator = loaded['_check_operator']
            ensure_one = lambda self: None
            _selected_rows = lambda self: NS(ids=[1, 2])
            _source_scope = lambda self, rows: {}
            def _snapshot(self, rows, scope):
                return self.snapshot
            def write(self, vals):
                for key, value in vals.items():
                    setattr(self, key, value)
        calls = []
        wizard = Wizard()
        wizard.id, wizard._name = 1, 'demand.recompute.wizard'
        wizard.row_limit, wizard.first_id, wizard.last_id = 25, 1, 0
        wizard.before_date, wizard.preview_signature = '2026-12-16', False
        wizard.snapshot = {'report_identity_and_demand': 1, 'selected_report': 2, 'sources': 3}
        model = NS(_recompute_demand_allocations=lambda *a, **kw: calls.append(kw) or {'changed': 0})
        class Env(dict):
            pass
        wizard.env = Env({'product.analytic': model})
        wizard.env.user = NS(has_group=lambda group: True)
        wizard.env.cr = NS(savepoint=contextlib.nullcontext)
        with self.assertRaisesRegex(ValueError, 'preview'):
            wizard._run(True)
        self.assertFalse(calls)
        wizard._run(False)
        self.assertTrue(calls[-1]['dry_run'])
        self.assertTrue(wizard.preview_signature)
        wizard._run(True)
        self.assertFalse(calls[-1]['dry_run'])
        self.assertFalse(wizard.preview_signature)
        wizard._run(False)
        def corrupt(*args, **kwargs):
            wizard.snapshot = dict(wizard.snapshot, sources=999)
            return {'changed': 1}
        model._recompute_demand_allocations = corrupt
        with self.assertRaisesRegex(ValueError, 'Integrity check failed'):
            wizard._run(True)
        wizard.env.user = NS(has_group=lambda group: False)
        with self.assertRaises(PermissionError):
            wizard._run(False)


if __name__ == '__main__':
    unittest.main(verbosity=2)
