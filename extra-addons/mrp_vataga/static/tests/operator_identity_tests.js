/** @odoo-module **/
import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { OperatorIdentityDialog } from "@mrp_vataga/shop_floor/operator_identity";
import { PinPopup } from "@mrp_workorder/components/pin_popup";

QUnit.module("mrp_vataga operator identity", () => {
    function display() {
        const result = Object.create(MrpDisplay.prototype), calls = [];
        Object.assign(result, {
            state: {activeWorkcenter: 106, activeResModel: "mrp.workorder"},
            useEmployee: {employees: {admin: {id: 10}, connected: [{id: 10, name: "First"}, {id: 20, name: "Second"}], all: [{id: 10, name: "First"}]},
                getConnectedEmployees: async () => calls.push("refresh")},
            notification: {add: () => {}}, invalidateRecordIdsCache: () => calls.push("invalidate"),
            processValidationStack: async () => ({success: true}),
            orm: {call: async (...args) => {calls.push(args);return true;}},
            dialogService: {add: (Component, props, options) => {
                result.opened = {Component, props, options};
                return () => options.onClose();
            }},
        });
        result.calls = calls;
        return result;
    }
    function prompt(verify = async () => true) {
        const result = Object.create(OperatorIdentityDialog.prototype);
        Object.assign(result, {alive: true, confirmed: false,
            state: {busy: false, pinOpen: false, error: "", code: ""},
            props: {employee: {id: 20, name: "Second"}, isCurrent: () => true, verify,
                close: () => {result.closed = true;}},
            notification: {add: () => {}},
            dialog: {add: (Component, props) => {result.pin = {Component, props};return () => {};}}
        });
        return result;
    }
    QUnit.test("clicking another connected worker waits for proof; cancel makes no login", async assert => {
        const d = display();
        const choosing = d.changeAdmin(20);
        await Promise.resolve();
        assert.strictEqual(d.opened.Component, OperatorIdentityDialog);
        assert.strictEqual(d.opened.props.employee.id, 20);
        assert.deepEqual(d.calls, []);
        d.opened.options.onClose();
        assert.strictEqual(await choosing, false);
        assert.strictEqual(d.useEmployee.employees.admin.id, 10);
    });
    QUnit.test("native login receives selected employee, center, badge and PIN; no logout or timer call", async assert => {
        const d = display();
        const choosing = d.selectWorkcenterOperator({id: 20, name: "Second"});
        await Promise.resolve();
        assert.ok(await d.opened.props.verify("TEST-BADGE", "1234"));
        assert.deepEqual(d.calls[0], ["hr.employee", "login", [20, "1234"], {vataga_workcenter_id: 106, vataga_barcode: "TEST-BADGE"}]);
        assert.deepEqual(d.calls.slice(1), ["refresh", "invalidate"]);
        assert.strictEqual(d.useEmployee.employees.all.length, 2);
        d.opened.options.onClose();
        assert.strictEqual(await choosing, true);
    });
    QUnit.test("choosing the existing owner is a no-op", async assert => {
        const d = display();await d.changeAdmin(10);
        assert.notOk(d.opened);assert.deepEqual(d.calls, []);
    });
    QUnit.test("repeated badge of the active owner neither logs out nor submits another login", async assert => {
        const d = display();
        assert.strictEqual(await d.selectWorkcenterOperator({id: 10, name: "First"}, "FIRST-BADGE"), true);
        assert.notOk(d.opened);assert.deepEqual(d.calls, []);
    });
    QUnit.test("center switch cancels old prompt and invalidates its scanner", async assert => {
        const d = display(), choosing = d.selectWorkcenterOperator({id: 20, name: "Second"});
        await Promise.resolve();const props = d.opened.props;
        await d.selectWorkcenter(107);
        assert.strictEqual(await choosing, false);
        assert.notOk(props.isCurrent());
        assert.strictEqual(d.state.activeWorkcenter, 107);
        assert.deepEqual(d.calls, ["refresh", "invalidate"]);
    });
    QUnit.test("unknown or other badge leaves dialog open and does not ask for PIN", async assert => {
        const p = prompt(async () => {throw {data: {message: "Посвідчення не відповідає працівнику"}};});
        await p.submitBarcode("WRONG");
        assert.strictEqual(p.state.error, "Посвідчення не відповідає працівнику");
        assert.notOk(p.closed);assert.notOk(p.pin);assert.notOk(p.confirmed);
    });
    QUnit.test("double scanning submits one login and waits for its result", async assert => {
        let finish, calls = 0;
        const p = prompt(() => {calls++;return new Promise(resolve => {finish = resolve;});});
        const first = p.submitBarcode("BADGE");await p.submitBarcode("BADGE");
        assert.strictEqual(calls, 1);assert.notOk(p.closed);
        p.cancel();assert.notOk(p.closed, "cannot cancel a login already submitted");
        finish(true);await first;assert.ok(p.closed);assert.ok(p.confirmed);
    });
    QUnit.test("changed center rejects scan before RPC", async assert => {
        let calls = 0;const p = prompt(async () => {calls++;return true;});
        p.props.isCurrent = () => false;await p.submitBarcode("BADGE");
        assert.strictEqual(calls, 0);assert.ok(p.state.error);assert.notOk(p.closed);
    });
    QUnit.test("native PIN popup is retained; cancellation does not confirm employee", async assert => {
        const p = prompt(async () => false);await p.submitBarcode("BADGE");
        assert.strictEqual(p.pin.props.Component, PinPopup);
        assert.strictEqual(p.pin.props.componentProps.popupData.employee.id, 20);
        assert.strictEqual(await p.pin.props.componentProps.onPinValidate(30, "1234"), false);
        p.pin.props.componentProps.onClosePopup();
        assert.notOk(p.confirmed);assert.notOk(p.closed);assert.notOk(p.state.pinOpen);
    });
    QUnit.test("native production/workorder/command barcodes do not enter employee authentication", async assert => {
        const d = display(), wo = {resModel: "mrp.workorder", data: {barcode: "TEST-WO"}};
        Object.defineProperties(d, {
            productions: {value: [{data: {name: "TEST-MO"}}]}, relevantRecords: {value: [wo]},
        });
        d._onProductionBarcodeScanned = code => d.calls.push(["production", code]);
        d._onWorkorderBarcodeScanned = record => d.calls.push(["workorder", record]);
        await d._onBarcodeScanned("O-BTN.START");await d._onBarcodeScanned("O-CMD.PAUSE");
        await d._onBarcodeScanned("TEST-MO");await d._onBarcodeScanned("TEST-WO");
        assert.deepEqual(d.calls, [["production", "TEST-MO"], ["workorder", wo]]);
    });
    QUnit.test("the active identity dialog exclusively owns its badge event", async assert => {
        const d = display();d.vatagaIdentity = {};
        await d._onBarcodeScanned("BADGE");
        assert.deepEqual(d.calls, [], "parent must not process the same scan in parallel");
    });
    QUnit.test("dialog cancel does not submit proof", assert => {
        let calls = 0;const p = prompt(async () => {calls++;return true;});
        p.cancel();assert.ok(p.closed);assert.strictEqual(calls, 0);assert.notOk(p.confirmed);
    });
});
