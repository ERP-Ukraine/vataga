// Compiler-only test; uses the exact native OWL bundle, not an imitation.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { JSDOM } = require(process.argv[2]);
const dom = new JSDOM('<!DOCTYPE html><html><body></body></html>', {
    runScripts: 'outside-only', pretendToBeVisual: true,
});
dom.window.eval(fs.readFileSync(process.argv[3], 'utf8'));
const { App, Component } = dom.window.owl;
class Root extends Component {}
Root.template = 'approvals_purchase_vataga.LineComment';
Root.props = ['record', 'name'];
const app = new App(Root, { templates: fs.readFileSync(process.argv[4], 'utf8') });
for (const name of ['LineComment', 'LineSupplier', 'LineRfqIssue']) {
    app.getTemplate(`approvals_purchase_vataga.${name}`);
    console.log(`NATIVE OWL COMPILE PASS: ${name}`);
}
async function checkCommentTemplate() {
    const data = { vataga_can_comment: true, vataga_comment: 'TEST saved comment' };
    let changed;
    Root.prototype.onChange = (event) => { changed = event.target.value; };
    const editable = new App(Root, { templates: fs.readFileSync(process.argv[4], 'utf8'),
        props: { record: { data }, name: 'vataga_comment' } });
    await editable.mount(dom.window.document.body);
    const input = dom.window.document.querySelector('textarea');
    assert.equal(input.value, 'TEST saved comment');
    input.value = 'TEST changed';
    input.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    assert.equal(changed, 'TEST changed');
    editable.destroy();
    const readonly = new App(Root, { templates: fs.readFileSync(process.argv[4], 'utf8'),
        props: { record: { data: { ...data, vataga_can_comment: false } }, name: 'vataga_comment' } });
    await readonly.mount(dom.window.document.body);
    assert.equal(dom.window.document.querySelector('textarea'), null);
    assert.ok(dom.window.document.body.textContent.includes('TEST saved comment'));
    readonly.destroy();
    console.log('NATIVE OWL RENDER PASS: comment value, change event, read-only rendering');

    // Only the child autocomplete is a tiny anchor fixture: the surrounding
    // Many2One template/inheritance and event modifiers are actual Odoo/OWL.
    // Native AutoComplete uses the same role=option href=# anchor (portable
    // XML regression separately checks the actual native source contract).
    class Options extends Component {}
    Options.template = dom.window.owl.xml`<a role="option" href="#">TEST vendor</a>`;
    Options.props = ['*'];
    class Supplier extends Component {
        static template = 'approvals_purchase_vataga.LineSupplier';
        static components = { Many2XAutocomplete: Options };
        static props = ['record', 'name'];
        get Many2XAutocompleteProps() { return {}; }
        get extraLines() { return []; }
    }
    const supplier = new App(Supplier, { templates: fs.readFileSync(process.argv[4], 'utf8'),
        props: { record: { data: { vataga_can_choose_supplier: true } }, name: 'vataga_supplier_id' } });
    await supplier.mount(dom.window.document.body);
    let bubbled = 0;
    const listener = () => { bubbled++; };
    dom.window.document.body.addEventListener('click', listener);
    const click = new dom.window.MouseEvent('click', { bubbles: true, cancelable: true });
    dom.window.document.querySelector('a[role=option]').dispatchEvent(click);
    assert.equal(click.defaultPrevented, true, 'supplier choice must not navigate to href=#');
    assert.equal(bubbled, 0, 'supplier choice must not open the readonly x2many row');
    dom.window.document.body.removeEventListener('click', listener);
    supplier.destroy();
    console.log('NATIVE OWL EVENT PASS: supplier stops row click and cancels anchor navigation');
    dom.window.close();
}
checkCommentTemplate().catch((error) => { console.error(error); dom.window.close(); process.exitCode = 1; });
