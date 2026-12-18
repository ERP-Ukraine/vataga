"""Compile the new templates with the actual local Odoo17 OWL bundle.

Requires lxml and a separate test-only installation of jsdom@26.1.0.
This is a compiler test, not a substitute for browser acceptance.
"""
import argparse
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile

from lxml import etree

parser = argparse.ArgumentParser()
parser.add_argument('--odoo-source', required=True, type=Path)
parser.add_argument('--node', required=True)
parser.add_argument('--jsdom', required=True)
args = parser.parse_args()
sys.path.insert(0, str(args.odoo_source))
from odoo.tools.template_inheritance import apply_inheritance_specs
import odoo.addons.base.models.ir_ui_view  # registers native hasclass XPath helper

root = Path(__file__).resolve().parents[1]
source = etree.parse(str(args.odoo_source / 'addons/web/static/src/views/fields/many2one/many2one_field.xml'))
own = etree.parse(str(root / 'static/src/line_metadata.xml'))
child = own.xpath('//t[@t-inherit]')[0]
specs = etree.Element('data')
specs.extend(deepcopy(list(child)))
merged = apply_inheritance_specs(source.xpath('//t[@t-name="web.Many2OneField"]')[0], specs)
merged.set('t-name', child.get('t-name'))
child.getparent().replace(child, merged)
with tempfile.TemporaryDirectory(prefix='vataga-owl-') as directory:
    template_file = Path(directory) / 'templates.xml'
    template_file.write_bytes(etree.tostring(own, encoding='utf8'))
    subprocess.run([args.node, str(root / 'scripts/test_metadata_templates.cjs'),
                    args.jsdom, str(args.odoo_source / 'addons/web/static/lib/owl/owl.js'),
                    str(template_file)], check=True)
