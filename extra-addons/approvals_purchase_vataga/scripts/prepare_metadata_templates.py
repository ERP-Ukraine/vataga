"""Apply actual native Odoo17 inheritance before the isolated OWL render test."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys

from lxml import etree

parser = argparse.ArgumentParser()
parser.add_argument('--odoo-source', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
sys.path.insert(0, str(args.odoo_source))
from odoo.addons.base.models import ir_ui_view  # Registers native hasclass XPath.
from odoo.tools.template_inheritance import apply_inheritance_specs

module = Path(__file__).resolve().parents[1]
native = etree.parse(str(args.odoo_source / 'addons/web/static/src/views/fields/many2one/many2one_field.xml'))
own = etree.parse(str(module / 'static/src/line_metadata.xml'))
output = etree.Element('templates')
for template in own.getroot():
    if template.get('t-inherit'):
        base, = native.xpath('//t[@t-name=$name]', name=template.get('t-inherit'))
        specs = etree.Element('data')
        for spec in template:
            specs.append(deepcopy(spec))
        combined = apply_inheritance_specs(deepcopy(base), specs)
        combined.set('t-name', template.get('t-name'))
        output.append(combined)
    else:
        output.append(deepcopy(template))
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_bytes(etree.tostring(output, encoding='UTF-8', xml_declaration=True))
print('PASS: actual native Odoo17 Many2One inheritance applied')
