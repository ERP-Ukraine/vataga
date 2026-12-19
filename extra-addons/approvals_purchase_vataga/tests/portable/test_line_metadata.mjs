// Tests the actual client write handlers, not the Odoo UI/server workflow.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { join } from 'node:path';

const path = new URL('../../static/src/line_metadata.js', import.meta.url);
const source = fs.readFileSync(path, 'utf8').replace(/^import .*;\r?$/gm, '')
    .replaceAll('export class ', 'class ');
const widgets = {};
let nativeMany2One = { extractProps: (args, dynamicInfo) => {
    assert.ok(dynamicInfo, 'native Many2OneField requires dynamicInfo');
    return { domain: dynamicInfo.domain, context: args.context };
} };
if (process.env.VATAGA_ODOO_SOURCE) {
    const nativeSource = fs.readFileSync(join(process.env.VATAGA_ODOO_SOURCE,
        'addons/web/static/src/views/fields/many2one/many2one_field.js'), 'utf8');
    const start = nativeSource.indexOf('export const many2OneField = {');
    const end = nativeSource.indexOf('\nregistry.category("fields").add("many2one"', start);
    assert.ok(start >= 0 && end > start, 'native Odoo17 many2one descriptor must be located');
    nativeMany2One = vm.runInNewContext(nativeSource.slice(start, end).replace('export const ', 'const ')
        + '\nmany2OneField;', { Many2OneField: class {}, _t: text => text });
}
const context = vm.createContext({
    Component: class {}, Many2OneField: class {}, standardFieldProps: {},
    many2OneField: nativeMany2One,
    registry: { category: () => ({ add(name, widget) { widgets[name] = widget; } }) }, useService: () => {},
});
vm.runInContext(source + '\nthis.handlers = { LineCommentField, LineSupplierField };', context);
const { LineCommentField, LineSupplierField } = context.handlers;
let assertions = 0;
const dynamicDomain = () => [['active', '=', true]];
const nativeContext = { res_partner_search_mode: 'supplier', allowed_company_ids: [1] };
const supplierProps = widgets.vataga_line_supplier.extractProps(
    { attrs: {}, options: {}, context: nativeContext }, { domain: dynamicDomain });
assert.equal(supplierProps.domain, dynamicDomain);
assert.equal(supplierProps.context, nativeContext);
for (const flag of ['canOpen', 'canCreate', 'canWrite', 'canQuickCreate', 'canCreateEdit']) {
    assert.equal(supplierProps[flag], false);
}
assertions++;

function fixture({ locked = false, operator = false, id = 51, dirty = false, saved = true } = {}) {
    const calls = [];
    const root = { data: { vataga_lines_locked: locked, vataga_purchase_terms_readonly: operator },
        isDirty: async () => dirty, save: async () => { calls.push(['save']); return saved; } };
    const record = { resId: id, resModel: 'approval.product.line', context: { allowed_company_ids: [1] },
        model: { root, load: async () => { calls.push(['load']); } },
        update: async (values) => { calls.push(['update', JSON.parse(JSON.stringify(values))]); } };
    const orm = { write: async (...args) => { calls.push(['write', ...JSON.parse(JSON.stringify(args))]); } };
    return { record, calls, orm };
}

for (const args of [{}, { id: false }]) {
    const f = fixture(args);
    await LineCommentField.prototype.persist.call({ props: { record: f.record, name: 'vataga_comment' }, orm: f.orm }, 'TEST');
    assert.deepEqual(f.calls, [['update', { vataga_comment: 'TEST' }]]);
    assertions++;
}
for (const args of [{ locked: true }, { operator: true }]) {
    const f = fixture(args);
    await LineCommentField.prototype.persist.call({ props: { record: f.record, name: 'vataga_comment' }, orm: f.orm }, 'TEST');
    assert.deepEqual(f.calls, [['write', 'approval.product.line', [51], { vataga_comment: 'TEST' },
        { context: { allowed_company_ids: [1] } }], ['load']]);
    assertions++;
}
for (const Handler of [LineCommentField, LineSupplierField]) {
    const supplier = Handler === LineSupplierField;
    const f = fixture({ locked: true, dirty: true, saved: false });
    const instance = { props: { record: f.record, name: supplier ? 'vataga_supplier_id' : 'vataga_comment' }, orm: f.orm };
    await Handler.prototype[supplier ? 'updateRecord' : 'persist'].call(instance, supplier ? [27, 'TEST Supplier'] : 'TEST');
    assert.deepEqual(f.calls, [['save']]);
    assertions++;
}
const supplier = fixture({ locked: true, dirty: true });
await LineSupplierField.prototype.updateRecord.call({ props: { record: supplier.record, name: 'vataga_supplier_id' }, orm: supplier.orm }, [27, 'TEST Supplier']);
assert.deepEqual(supplier.calls, [['save'], ['write', 'approval.product.line', [51], { vataga_supplier_id: 27 },
    { context: { allowed_company_ids: [1] } }], ['load']]);
assertions++;
const clearing = fixture({ locked: true });
await LineCommentField.prototype.onChange.call({ persist: (value) => { clearing.calls.push(value); } }, { target: { value: '' } });
assert.deepEqual(clearing.calls, [false]);
assertions++;
console.log(`PASS: ${assertions} line-metadata client handler scenarios`);
