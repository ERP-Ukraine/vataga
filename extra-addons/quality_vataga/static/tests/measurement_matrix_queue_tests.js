/** @odoo-module **/
import { QualityMeasurementMatrix } from "@quality_vataga/components/measurement_matrix/measurement_matrix";

function fixture(call) {
    const widget = Object.create(QualityMeasurementMatrix.prototype);
    widget.loadRequestId = 0;
    widget.editRevision = 0;
    widget.destroyed = false;
    widget.pendingSave = null;
    widget.state = { saving: false, loading: false, drafts: {}, saveError: false,
        data: { editable: true, samples: [], columns: [] } };
    widget.props = { record: { resId: 9, data: { quality_state: "none" }, model: { bus: { trigger() {} } } } };
    widget.notification = { add() {} };
    widget.orm = { call };
    return widget;
}

QUnit.module("quality_vataga matrix pending input", () => {
    QUnit.test("completion flushes local input and coalesces a double click", async (assert) => {
        const events = [];
        let release;
        const reply = new Promise((resolve) => { release = resolve; });
        const widget = fixture(async (_model, method) => { events.push(method); await reply; return true; });
        widget.flushChanges = async () => { events.push("flush"); };
        widget.props.record.save = async () => { events.push("save"); return true; };
        widget.props.record.load = async () => { events.push("reload"); };
        const first = widget.completeControl();
        await Promise.resolve();
        await Promise.resolve();
        const second = widget.completeControl();
        release();
        await Promise.all([first, second]);
        assert.deepEqual(events, ["flush", "save", "action_complete_measurement_matrix", "reload"]);
        assert.notOk(widget.state.finishing);
    });

    QUnit.test("failed local input save never submits completion", async (assert) => {
        let submissions = 0;
        const widget = fixture(async () => { submissions++; });
        widget.flushChanges = async () => { throw new Error("unsaved input"); };
        await assert.rejects(widget.completeControl(), /unsaved input/);
        assert.strictEqual(submissions, 0);
        assert.notOk(widget.state.finishing);
    });

    QUnit.test("completion preserves a native follow-up action", async (assert) => {
        const action = { type: "ir.actions.act_window", res_model: "quality.alert" };
        const widget = fixture(async () => action);
        widget.flushChanges = async () => {};
        widget.props.record.save = async () => true;
        widget.props.record.load = async () => {};
        let opened;
        widget.action = { doAction: async (value) => { opened = value; } };
        await widget.completeControl();
        assert.strictEqual(opened, action);
    });

    QUnit.test("closing a matrix during completion never reloads its destroyed record", async (assert) => {
        const widget = fixture(async () => { widget.destroyed = true; return true; });
        widget.flushChanges = async () => {};
        widget.props.record.save = async () => true;
        let reloads = 0;
        widget.props.record.load = async () => { reloads++; };
        await widget.completeControl();
        assert.strictEqual(reloads, 0);
    });

    QUnit.test("successive fields serialize and the native save barrier waits", async (assert) => {
        const calls = [], replies = [];
        const widget = fixture((model, method, args) => {
            calls.push([method, args]);
            return new Promise(resolve => replies.push(resolve));
        });
        const first = widget.applyServerUpdate("update_measurement_visual_result", [1, "yes"]);
        widget.rememberValue({ id: 2 }, "numeric_input", { target: { value: "15" } });
        const flushed = widget.flushChanges();
        assert.strictEqual(calls.length, 1, "one server mutation at a time");
        replies.shift()({ editable: true, samples: [], columns: [] });
        await Promise.resolve(); await Promise.resolve();
        assert.strictEqual(calls.length, 2, "the second input was not dropped");
        assert.strictEqual(calls[1][1][2].numeric_input, "15");
        replies.shift()({ editable: true, samples: [], columns: [] });
        await first; await flushed;
        assert.deepEqual(widget.state.drafts, {});
    });

    QUnit.test("a late response cannot erase a newer draft in the same cell", async (assert) => {
        const replies = [], inputs = [];
        const widget = fixture((_model, _method, args) => {
            inputs.push(args[2].numeric_input);
            return new Promise(resolve => replies.push(resolve));
        });
        const cell = { id: 2, numeric_input: "" };
        const first = widget.updateNumericValue(cell, { target: { value: "1" } });
        widget.rememberValue(cell, "numeric_input", { target: { value: "15" } });
        replies.shift()({ editable: true, samples: [], columns: [] });
        await Promise.resolve(); await Promise.resolve();
        assert.strictEqual(widget.cellValue(cell, "numeric_input"), "15");
        assert.deepEqual(inputs, ["1", "15"]);
        replies.shift()({ editable: true, samples: [], columns: [] });
        await first;
        assert.deepEqual(widget.state.drafts, {});
    });

    QUnit.test("failed saves retain input, block completion and allow an explicit retry", async (assert) => {
        let fail = true;
        const widget = fixture(async () => {
            if (fail) { throw new Error("offline"); }
            return { editable: true, samples: [], columns: [] };
        });
        const cell = { id: 2, numeric_input: "" };
        await widget.updateNumericValue(cell, { target: { value: "15" } });
        assert.ok(widget.state.saveError);
        assert.strictEqual(widget.cellValue(cell, "numeric_input"), "15");
        await assert.rejects(widget.flushChanges());
        fail = false;
        await widget.retryChanges();
        assert.notOk(widget.state.saveError);
        assert.deepEqual(widget.state.drafts, {});
    });
});
