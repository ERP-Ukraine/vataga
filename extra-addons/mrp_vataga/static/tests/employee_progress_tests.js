/** @odoo-module **/
import { MrpDisplayRecord } from "@mrp_workorder/mrp_display/mrp_display_record";
import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { WorkcenterOperatorDialog } from "@mrp_vataga/shop_floor/dispatch";
import { employeeCounter } from "@mrp_vataga/shop_floor/employee_progress";

QUnit.module("mrp_vataga finished lot", () => {
    QUnit.test("use the server decision even when the client has incomplete quality data", (assert) => {
        function open(data) {
            const card = Object.create(MrpDisplayRecord.prototype);
            let dialogProps;
            Object.defineProperties(card, {
                resModel: {value: "mrp.workorder"},
                props: {value: {
                    production: {data: {product_tracking: "lot", product_id: [1, "QA"]}},
                    record: {data}, sessionOwner: {id: 1},
                }},
                record: {value: {qty_remaining: 1}},
                env: {value: {reload() {}}},
                dialog: {value: {add: (dialog, props) => { dialogProps = props; }}},
            });
            card.registerProduction();
            return dialogProps.requiresLot;
        }
        assert.strictEqual(open({vataga_requires_finished_lot: true}), true, ".24: no stage loaded");
        assert.strictEqual(open({vataga_requires_finished_lot: false}), false, "no matrix, intermediate");
        assert.strictEqual(open({vataga_requires_finished_lot: true, check_ids: {records: []}}), true,
            ".144: mandatory check not loaded on the client");
        assert.strictEqual(open({vataga_requires_finished_lot: false, check_ids: {records: [
            {data: {measurement_matrix_required: true, x_control_stage: "in_process"}},
        ]}}), false, "old nested data cannot override a fresh server decision");
        assert.strictEqual(open({}), true, "missing decision must not hide the lot input");
    });
});

QUnit.module("mrp_vataga employee counters", () => {
    QUnit.test("employee selection returns own quantity native duration and running state", (assert) => {
        const first = { id: 10, quantity: 40, minutes: 2, running: false };
        const second = { id: 20, quantity: 60, minutes: 1, running: true };
        const progress = { rows: [first, second], total: 100 };
        assert.strictEqual(employeeCounter(progress, 10), first);
        assert.strictEqual(employeeCounter(progress, 20), second);
        assert.strictEqual(employeeCounter(progress, 10).quantity + employeeCounter(progress, 20).quantity, 100);
        assert.strictEqual(employeeCounter(progress, 10).running, false);
        assert.strictEqual(employeeCounter(progress, 20).running, true);
    });
    QUnit.test("unrecorded employee starts at zero without taking somebody else's result", (assert) => {
        assert.deepEqual(employeeCounter({ rows: [{ id: 10, quantity: 40 }] }, 20), {
            id: 20, quantity: 0, minutes: 0, running: false,
        });
        assert.deepEqual(employeeCounter(null, 30), {
            id: 30, quantity: 0, minutes: 0, running: false,
        });
    });
});


QUnit.module("mrp_vataga operator center transition", () => {
    QUnit.test("operator choices await native employee refresh and use its completed center", async (assert) => {
        const display = Object.create(MrpDisplay.prototype);
        let finishSessionRefresh;
        const opened = [];
        Object.assign(display, {
            state: {activeWorkcenter: 106, activeResModel: "mrp.workorder"},
            processValidationStack: async () => ({success: true}),
            useEmployee: {getConnectedEmployees: () => new Promise((resolve) => { finishSessionRefresh = resolve; })},
            invalidateRecordIdsCache: () => {},
            dialogService: {add: (Dialog, props) => opened.push({Dialog, props})},
        });
        const changing = display.selectWorkcenter(107);
        const opening = display.openWorkcenterOperators();
        await Promise.resolve();
        assert.strictEqual(opened.length, 0, "do not expose the previous center's roster");
        finishSessionRefresh();
        await changing;
        await opening;
        assert.strictEqual(opened.length, 1);
        assert.strictEqual(opened[0].Dialog, WorkcenterOperatorDialog);
        assert.strictEqual(opened[0].props.workcenterId, 107);
        assert.strictEqual(display.vatagaWorkcenterSelection, null);
    });

    QUnit.test("employee barcode lookup waits for the selected center before either server request", async (assert) => {
        const display = Object.create(MrpDisplay.prototype);
        let finishSelection;
        const calls = [];
        // These are native computed getters, not assignable instance fields.
        Object.defineProperties(display, {
            productions: {value: []}, relevantRecords: {value: []},
        });
        Object.assign(display, {
            state: {activeWorkcenter: 106},
            vatagaWorkcenterSelection: new Promise((resolve) => { finishSelection = resolve; }),
            orm: {call: async (model, method, args) => {
                calls.push([model, method, args]);
                return method === "get_employee_barcode" ? 580 : {employees: [{id: 580, name: "QA39 test"}]};
            }},
            selectWorkcenterOperator: async (employee) => calls.push(["selected", employee.id]),
        });
        const scanning = display._onBarcodeScanned("QA39-TEST-BADGE");
        assert.strictEqual(calls.length, 0);
        display.state.activeWorkcenter = 107;
        finishSelection();
        await scanning;
        assert.deepEqual(calls, [
            ["mrp.workcenter", "get_employee_barcode", [107, "QA39-TEST-BADGE"]],
            ["mrp.workcenter", "get_shop_floor_operators", [107, "", 580]],
            ["selected", 580],
        ]);
    });
});
