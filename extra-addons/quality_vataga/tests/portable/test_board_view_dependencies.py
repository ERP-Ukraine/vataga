"""Run directly with unittest discovery; no Odoo registry or database required.

An upgrade from .24 validates the board before the new production-case child
view exists. The parent's own modifiers must not rely on that later child.
This checks source architecture, not the complete Enterprise combined view.
"""
import ast
from copy import deepcopy
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET


MODULE = Path(__file__).resolve().parents[2]
MODIFIERS = {'invisible', 'readonly', 'required', 'column_invisible'}
# Match Odoo17 view_validation predefined symbols (plus its implicit id/parent).
CONTEXT_NAMES = {'uid', 'id', 'self', 'context', 'parent', 'today', 'now',
                 'True', 'False', 'None', 'context_today', 'allowed_company_ids',
                 'current_company_id', 'time', 'datetime', 'relativedelta',
                 'current_date', 'abs', 'len', 'bool', 'float', 'str', 'unicode', 'set'}


def root_dependencies(arch):
    fields, references = set(), set()

    def visit(node):
        if node.tag == 'field' and node.get('name'):
            fields.add(node.get('name'))
        expressions = [value for key, value in node.attrib.items()
                       if key in MODIFIERS or key.startswith('decoration-')]
        if node.tag == 'attribute' and node.get('name') in MODIFIERS:
            expressions.append(node.text or '')
        for expression in expressions:
            if expression.strip():
                tree = ast.parse(expression.strip(), mode='eval')
                references.update(node.id for node in ast.walk(tree)
                                  if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load))
        # Relational subviews use another model and cannot supply root fields.
        if node.tag != 'field' or node.get('name') == 'arch':
            for child in node:
                visit(child)

    visit(arch)
    return references - CONTEXT_NAMES - fields


class BoardViewDependencies(unittest.TestCase):
    def setUp(self):
        self.source = MODULE / 'views' / 'quality_alert_views.xml'
        self.board = ET.parse(self.source).find(".//record[@id='quality_alert_board_form']/field[@name='arch']")

    def test_board_modifiers_are_independent_of_future_child_views(self):
        self.assertEqual(root_dependencies(self.board), set())

    def test_historical_architecture_reproduces_missing_dependency(self):
        historical = deepcopy(self.board)
        for parent in historical.iter():
            for node in list(parent):
                if node.tag == 'field' and node.get('name') == 'production_case_mo_id':
                    parent.remove(node)
        self.assertEqual(root_dependencies(historical), {'production_case_mo_id'})

    def test_dependency_is_hidden_and_not_group_restricted(self):
        nodes = self.board.findall(".//field[@name='production_case_mo_id']")
        self.assertTrue(nodes)
        self.assertTrue(any(node.get('invisible') == '1' and not node.get('groups') for node in nodes))

    def test_manifest_loads_parent_before_production_case_child(self):
        manifest = ast.literal_eval((MODULE / '__manifest__.py').read_text(encoding='utf-8-sig'))
        self.assertLess(manifest['data'].index('views/quality_alert_views.xml'),
                        manifest['data'].index('views/production_case_views.xml'))

    def test_inline_subview_modifiers_have_their_own_fields(self):
        manifest = ast.literal_eval((MODULE / '__manifest__.py').read_text(encoding='utf-8-sig'))
        count = 0
        for path in manifest['data']:
            if not path.endswith('.xml'):
                continue
            for field in ET.parse(MODULE / path).findall(".//field[@name='arch']//field"):
                for subview in field:
                    if subview.tag in ('tree', 'form', 'kanban'):
                        count += 1
                        with self.subTest(path=path, field=field.get('name')):
                            self.assertEqual(root_dependencies(subview), set())
        self.assertGreaterEqual(count, 34)

    def test_all_manifest_xml_and_modifier_expressions_parse(self):
        manifest = ast.literal_eval((MODULE / '__manifest__.py').read_text(encoding='utf-8-sig'))
        count = 0
        for path in manifest['data']:
            if not path.endswith('.xml'):
                continue
            tree = ET.parse(MODULE / path)
            for record in tree.findall(".//record[@model='ir.ui.view']"):
                arch = record.find("field[@name='arch']")
                if arch is None:
                    continue
                count += 1
                for node in arch.iter():
                    expressions = [value for key, value in node.attrib.items()
                                   if key in MODIFIERS or key.startswith('decoration-')
                                   or key in ('context', 'domain')]
                    if node.tag == 'attribute' and node.get('name') in MODIFIERS | {'context', 'domain'}:
                        expressions.append(node.text or '')
                        if node.get('add'):
                            expressions.append(node.get('add'))
                    for expression in expressions:
                        if expression.strip():
                            expression = re.sub(r'%\([\w.]+\)[ds]', '0', expression)
                            with self.subTest(view=record.get('id'), expression=expression):
                                ast.parse(expression.strip(), mode='eval')
        self.assertGreaterEqual(count, 91)


if __name__ == '__main__':
    unittest.main()
