/** @odoo-module **/
import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { browser, makeRAMLocalStorage } from "@web/core/browser/browser";
import { BarcodeDialog } from "@web/webclient/barcode/barcode_scanner";
import { click, destroy, getFixture, mount, patchWithCleanup } from "@web/../tests/helpers/utils";
import { OperatorBarcodeScanner, OperatorIdentityDialog } from "@mrp_vataga/shop_floor/operator_identity";
import { PinPopup } from "@mrp_workorder/components/pin_popup";

QUnit.module("mrp_vataga badge camera", (hooks) => {
    let fixture;
    hooks.beforeEach(() => { fixture = getFixture(); });
    function setupCamera(storage = makeRAMLocalStorage(), mediaDevices = {getUserMedia() {}}) {
        patchWithCleanup(browser, {localStorage: storage, navigator: {mediaDevices}});
        const requests = [];
        const warnings = [];
        const env = {services: {
            notification: {add: (message) => warnings.push(message)},
            dialog: {add: (Dialog, props) => requests.push({Dialog, props})},
        }};
        return {
            requests, warnings,
            mountScanner: () => mount(OperatorBarcodeScanner, fixture, {
                env, props: {onBarcodeScanned() {}},
            }),
        };
    }

    QUnit.test("front by default, rear saved across dialogs, front selectable again", async (assert) => {
        const {requests, mountScanner} = setupCamera();
        const selected = () => fixture.querySelector('[aria-pressed="true"]').textContent.trim();
        const scanner = await mountScanner();
        assert.strictEqual(selected(), "Фронтальна");
        assert.strictEqual(requests.length, 0, "selecting a camera does not open it");
        await click(fixture, "button.btn-primary");
        assert.strictEqual(requests[0].Dialog, BarcodeDialog);
        assert.strictEqual(requests[0].props.facingMode, "user");
        await click(fixture, ".btn-group button:last-child");
        assert.strictEqual(requests.length, 1);
        destroy(scanner);
        const reopened = await mountScanner();
        assert.strictEqual(selected(), "Задня");
        await click(fixture, "button.btn-primary");
        assert.strictEqual(requests[1].props.facingMode, "environment");
        await click(fixture, ".btn-group button:first-child");
        destroy(reopened);
        await mountScanner();
        assert.strictEqual(selected(), "Фронтальна");
    });

    QUnit.test("blocked storage keeps the choice usable during scanning", async (assert) => {
        const {requests, mountScanner} = setupCamera({
            getItem() { throw new Error("storage denied"); },
            setItem() { throw new Error("quota exceeded"); },
        });
        const scanner = await mountScanner();
        assert.strictEqual(scanner.facingMode, "user");
        await click(fixture, ".btn-group button:last-child");
        await click(fixture, "button.btn-primary");
        assert.strictEqual(requests[0].props.facingMode, "environment");
    });

    QUnit.test("camera failure leaves rear selection available without a second permission request", async (assert) => {
        const {requests, warnings, mountScanner} = setupCamera();
        const scanner = await mountScanner();
        const pending = scanner.openMobileScanner();
        assert.strictEqual(requests[0].props.facingMode, "user", "a soft preference, never exact");
        requests[0].props.onError(new Error("No camera available"));
        await pending;
        assert.strictEqual(requests.length, 1);
        assert.deepEqual(warnings, ["No camera available"]);
        await click(fixture, ".btn-group button:last-child");
        await click(fixture, "button.btn-primary");
        assert.strictEqual(requests[1].props.facingMode, "environment");
    });

    QUnit.test("missing camera API leaves the non-camera options available", async (assert) => {
        const {mountScanner} = setupCamera(makeRAMLocalStorage(), null);
        await mountScanner();
        assert.containsNone(fixture, "button");
        assert.ok(fixture.textContent.includes("Камера недоступна"));
    });
});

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
        assert.ok(p.pin.props.Component === PinPopup || p.pin.props.Component.prototype instanceof PinPopup);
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
    QUnit.test("native Dialog header and Escape cannot dismiss a pending identity verification", async assert => {
        const p = prompt(), calls = [];
        const frame = Object.create(OperatorIdentityDialog.components.Dialog.prototype);
        frame.env = {operatorIdentityCanDismiss: () => !p.state.busy};
        frame.data = {dismiss: async () => calls.push("dismiss"), close: () => calls.push("close")};
        p.state.busy = true;
        await frame.dismiss();await frame.onEscape();
        assert.deepEqual(calls, [], "neither header nor Escape may bypass the busy guard");
        p.state.busy = false;calls.length = 0;
        await frame.dismiss();await frame.onEscape();
        assert.deepEqual(calls, ["dismiss", "close", "dismiss", "close"], "idle uses native dismissal");
    });
    QUnit.test("PIN header, Escape and cancel cannot close a pending verification", async assert => {
        const p = prompt();p.askPin("BADGE");p.state.busy = true;
        const NativePin = p.pin.props.Component;
        const pin = Object.create(NativePin.prototype);
        pin.props = p.pin.props.componentProps;
        pin.employee = pin.props.popupData.employee;pin.state = {buffer: "1234"};
        await pin.cancel();pin._onKeyUp({key: "Escape"});
        assert.ok(p.state.pinOpen, "PIN cancel cannot close before server reply");
        const calls = [], frame = Object.create(NativePin.components.Dialog.prototype);
        frame.env = {operatorIdentityCanDismiss: () => !p.state.busy};
        frame.data = {close: () => calls.push("close")};
        await frame.dismiss();await frame.onEscape();
        assert.deepEqual(calls, [], "PIN header and native Escape also respect busy");
    });
    QUnit.test("native PIN confirmation remains single-flight and retains correct/wrong handling", async assert => {
        let finish, calls = 0;
        const p = prompt(async (code, pin) => {
            calls++;assert.strictEqual(code, "BADGE");assert.strictEqual(pin, "1234");
            return new Promise(resolve => {finish = resolve;});
        });
        p.askPin("BADGE");
        const NativePin = p.pin.props.Component, pin = Object.create(NativePin.prototype);
        pin.props = p.pin.props.componentProps;pin.employee = {id: 20};pin.state = {buffer: "1234"};
        const first = pin.confirm();await pin.confirm();
        assert.strictEqual(calls, 1);
        assert.strictEqual(pin.state.buffer, "1234", "a second Enter cannot clear an in-flight PIN");
        finish(false);await first;
        assert.notOk(p.closed);assert.strictEqual(pin.state.buffer, "");
        p.props.verify = async () => true;
        pin.state.buffer = "1234";await pin.confirm();
        assert.ok(p.closed);assert.strictEqual(pin.state.buffer, "");
    });
    QUnit.test("a late badge lookup cannot authenticate after its workcenter changed", async assert => {
        const d = display();let finish;
        Object.defineProperties(d, {productions: {value: []}, relevantRecords: {value: []}});
        d.orm.call = async (model, method) => {
            d.calls.push(method);
            return method === "get_employee_barcode" ? new Promise(resolve => {finish = resolve;}) : {employees: [{id: 20, name: "Second"}]};
        };
        d.selectWorkcenterOperator = () => d.calls.push("selected");
        const scan = d._onBarcodeScanned("BADGE");await Promise.resolve();
        d.state.activeWorkcenter = 107;finish(20);await scan;
        assert.deepEqual(d.calls, ["get_employee_barcode"], "discard the old response before roster/login");
    });
    QUnit.test("a late roster response cannot authenticate after switching away and back", async assert => {
        const d = display();let finish, started;
        const rosterStarted = new Promise(resolve => {started = resolve;});
        Object.defineProperties(d, {productions: {value: []}, relevantRecords: {value: []}});
        d.orm.call = async (model, method) => method === "get_employee_barcode" ? 20 : new Promise(resolve => {finish = resolve;started();});
        d.selectWorkcenterOperator = () => d.calls.push("selected");
        const scan = d._onBarcodeScanned("BADGE");await rosterStarted;
        await d.selectWorkcenter(107);await d.selectWorkcenter(106);
        finish({employees: [{id: 20, name: "Second"}]});await scan;
        assert.notOk(d.calls.includes("selected"), "same center ID is not the same selection generation");
    });
    QUnit.test("dialog cancel does not submit proof", assert => {
        let calls = 0;const p = prompt(async () => {calls++;return true;});
        p.cancel();assert.ok(p.closed);assert.strictEqual(calls, 0);assert.notOk(p.confirmed);
    });
});
