/** @odoo-module **/

import { click, getFixture, triggerEvent } from "@web/../tests/helpers/utils";
import { makeView, setupViewRegistries } from "@web/../tests/views/helpers";
import { QualityMeasurementMatrix } from "@quality_vataga/components/measurement_matrix/measurement_matrix";

QUnit.module("quality_vataga measurement matrix completion", (hooks) => {
    hooks.beforeEach(() => setupViewRegistries());

    QUnit.test("native completion flushes an input that has not blurred", async (assert) => {
        const target = getFixture(), calls = [];
        let value = "", completed = false;
        await makeView({
            type: "form", resModel: "quality.check", resId: 1,
            serverData: { models: { "quality.check": {
                fields: { quality_state: { type: "selection", selection: [["none", "To Do"], ["pass", "Pass"]] }, measurement_matrix_data: { type: "json" } },
                records: [{ id: 1, quality_state: "none", measurement_matrix_data: { quality_check_id: 1 } }],
            } } },
            arch: `<form><header><button type="object" name="do_pass" string="Complete"/></header><field name="quality_state" invisible="1"/><field name="measurement_matrix_data" widget="quality_measurement_matrix"/></form>`,
            async mockRPC(route, args, performRPC) {
                if (args.method === "update_measurement_value") { calls.push("save"); value = args.args[2].numeric_input; }
                if (args.method === "do_pass") { calls.push("complete"); assert.strictEqual(value, "15", "server sees the latest unblurred value"); completed = true; return false; }
                if (["get_measurement_matrix_data", "update_measurement_value"].includes(args.method)) {
                    return { editable: !completed, columns: [{ id: 1, parameter_name: "Voltage" }],
                        samples: [{ id: 1, visual_result: "yes", display_name: "Sample 1", cells: [{ id: 2, parameter_type: "numeric", numeric_input: value }] }] };
                }
                if (args.method === "web_read") {
                    const rows = await performRPC(route, args);
                    return rows.map(row => ({ ...row, quality_state: completed ? "pass" : "none" }));
                }
            },
        });
        const selector = ".o_quality_measurement_matrix tbody input";
        target.querySelector(selector).value = "15";
        await triggerEvent(target, selector, "input");
        await click(target, 'button[name="do_pass"]');
        assert.deepEqual(calls, ["save", "complete"]);
        assert.containsOnce(target, `${selector}:disabled`);
    });

    for (const result of ["pass", "fail"]) {
        QUnit.test(`the same matrix becomes read-only after ${result}`, async (assert) => {
            const target = getFixture();
            let qualityState = "none";
            let matrixValue = "15";
            await makeView({
                type: "form",
                resModel: "quality.check",
                resId: 1,
                serverData: {
                    models: {
                        "quality.check": {
                            fields: {
                                quality_state: {
                                    string: "Status",
                                    type: "selection",
                                    selection: [
                                        ["none", "To Do"], ["pass", "Pass"], ["fail", "Fail"],
                                    ],
                                },
                                measurement_matrix_data: { type: "json", string: "Measurements" },
                            },
                            records: [{ id: 1, quality_state: "none", measurement_matrix_data: { quality_check_id: 1 } }],
                        },
                    },
                },
                arch: `<form>
                    <header>
                        <button type="object" name="do_${result}" string="Complete"/>
                        <field name="quality_state" widget="statusbar"/>
                    </header>
                    <field name="measurement_matrix_data" widget="quality_measurement_matrix"/>
                </form>`,
                async mockRPC(route, args, performRPC) {
                    if (args.method === `do_${result}`) {
                        qualityState = result;
                        matrixValue = "16";
                        return false;
                    }
                    if (args.method === "web_read") {
                        const [record] = await performRPC(route, args);
                        return [{ ...record, quality_state: qualityState,
                            measurement_matrix_data: { quality_check_id: 1 } }];
                    }
                    if (args.method === "get_measurement_matrix_data") {
                        return {
                            editable: true,
                            manual_samples: true,
                            columns: [{ id: 1, parameter_name: "Voltage" }],
                            samples: [{
                                id: 1,
                                visual_result: "yes",
                                display_name: "Sample 1",
                                cells: [{ id: 1, parameter_type: "numeric", numeric_input: matrixValue }],
                            }],
                        };
                    }
                },
            });
            const input = ".o_quality_measurement_matrix tbody input";
            assert.containsOnce(target, `${input}:enabled`);
            assert.containsOnce(target, ".o_quality_measurement_sample_controls");
            await click(target, `button[name="do_${result}"]`);
            assert.containsOnce(target, `${input}:disabled`);
            assert.containsOnce(target, ".o_quality_measurement_matrix tbody select:disabled");
            assert.containsNone(target, ".o_quality_measurement_sample_controls");
            assert.strictEqual(target.querySelector(input).value, "16", "completed QC shows the fresh server matrix");
        });
    }

    QUnit.test("external scan refreshes the same pending QC without changing its state", async (assert) => {
        const target = getFixture();
        let scanned = false;
        await makeView({
            type: "form",
            resModel: "quality.check",
            resId: 1,
            serverData: {
                models: {
                    "quality.check": {
                        fields: {
                            quality_state: { type: "selection", selection: [["none", "To Do"], ["pass", "Pass"]] },
                            measurement_matrix_data: { type: "json" },
                        },
                        records: [{ id: 1, quality_state: "none", measurement_matrix_data: { quality_check_id: 1 } }],
                    },
                },
            },
            arch: `<form>
                <header><button type="object" name="external_scan" string="External scan"/></header>
                <field name="quality_state" invisible="1"/>
                <field name="measurement_matrix_data" widget="quality_measurement_matrix"/>
            </form>`,
            async mockRPC(route, args, performRPC) {
                // The scanner changes samples externally; the normal form
                // reloads the same record after that action/modal closes.
                if (args.method === "external_scan") {
                    scanned = true;
                    return false;
                }
                if (args.method === "web_read") {
                    const [record] = await performRPC(route, args);
                    return [{ ...record, measurement_matrix_data: { quality_check_id: 1 } }];
                }
                if (args.method === "get_measurement_matrix_data") {
                    return {
                        editable: true, manual_samples: false, columns: [],
                        samples: [{ id: 1, display_name: "Sample 1", unit_name: scanned ? "0000271-001" : "",
                            visual_result: scanned ? "yes" : false, sample_result: scanned ? "pass" : "pending", cells: [] }],
                    };
                }
            },
        });
        assert.strictEqual(target.querySelector("tbody select").value, "");
        await click(target, 'button[name="external_scan"]');
        assert.strictEqual(target.querySelector("tbody select").value, "yes");
        assert.ok(target.querySelector("tbody").textContent.includes("0000271-001"));
        assert.ok(target.querySelector("tbody").textContent.includes("PASS"));
        assert.containsOnce(target, "tbody select:enabled", "scan did not complete the QC");
    });

    QUnit.test("late matrix response cannot replace the newer QC data", async (assert) => {
        const matrix = Object.create(QualityMeasurementMatrix.prototype);
        matrix.state = { loading: false, data: {} };
        matrix.loadRequestId = 0;
        const replies = [];
        matrix.orm = { call: () => new Promise((resolve) => replies.push(resolve)) };
        const first = matrix.load(1);
        const second = matrix.load(2);
        replies[1]({ quality_check_id: 2, samples: [{ unit_name: "second physical part" }] });
        await second;
        assert.strictEqual(matrix.state.data.quality_check_id, 2);
        replies[0]({ quality_check_id: 1, samples: [{ unit_name: "first physical part" }] });
        await first;
        assert.strictEqual(matrix.state.data.quality_check_id, 2, "old response cannot cross physical scopes");
        assert.strictEqual(matrix.state.loading, false);
    });
});
