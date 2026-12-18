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
    dom.window.close();
}
checkCommentTemplate().catch((error) => { console.error(error); dom.window.close(); process.exitCode = 1; });
