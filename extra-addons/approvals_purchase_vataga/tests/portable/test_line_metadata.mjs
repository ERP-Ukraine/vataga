// Tests the actual client write handlers, not the Odoo UI/server workflow.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const path = new URL('../../static/src/line_metadata.js', import.meta.url);
const source = fs.readFileSync(path, 'utf8').replace(/^import .*;\r?$/gm, '')
    .replaceAll('export class ', 'class ');
const context = vm.createContext({
    Component: class {}, Many2OneField: class {}, standardFieldProps: {},
    many2OneField: { extractProps: () => ({}) },
    registry: { category: () => ({ add() {} }) }, useService: () => {},
});
vm.runInContext(source + '\nthis.handlers = { LineCommentField, LineSupplierField };', context);
const { LineCommentField, LineSupplierField } = context.handlers;
let assertions = 0;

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
