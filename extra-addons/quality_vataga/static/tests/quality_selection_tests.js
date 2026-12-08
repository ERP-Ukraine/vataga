/** @odoo-module **/
import { getFixture } from "@web/../tests/helpers/utils";
import { makeView, setupViewRegistries } from "@web/../tests/views/helpers";

QUnit.module("quality_vataga supported decision options", (hooks) => {
    hooks.beforeEach(() => setupViewRegistries());
    for (const [model, managed, readonly, expected] of [
        ["quality.alert", false, false, false],
        ["quality.alert", true, false, true],
        ["other.case", false, false, true],
        ["quality.alert", false, true, true],
    ]) {
        QUnit.test(`${model} managed=${managed} readonly=${readonly}`, async (assert) => {
            await makeView({
                type: "form", resModel: model, resId: 1,
                serverData: { models: { [model]: {
                    fields: {
                        decision_type: { type: "selection", selection: [["scrap", "Списання"], ["repair", "Ремонт"]] },
                        production_case_mo_id: { type: "boolean" },
                    },
                    records: [{ id: 1, decision_type: readonly ? "repair" : "scrap", production_case_mo_id: managed }],
                } } },
                arch: `<form><field name="production_case_mo_id" invisible="1"/><field name="decision_type" readonly="${readonly ? 1 : 0}"/></form>`,
            });
            const target = getFixture();
            if (readonly) {
                assert.strictEqual(target.querySelector('[name="decision_type"]').textContent.trim(), "Ремонт", "Historical value remains readable");
            } else {
                assert.strictEqual(!!target.querySelector('option[value=\'"repair"\']'), expected, "Only supported native options are rendered");
                assert.ok(target.querySelector('option[value=\'"scrap"\']'), "Other decisions remain available");
            }
        });
    }
    for (const managed of [false, true]) {
        QUnit.test(`quarantine decisions managed=${managed}`, async (assert) => {
            await makeView({
                type: "form", resModel: "quality.alert", resId: 1,
                serverData: { models: { "quality.alert": {
                    fields: {
                        decision_type: { type: "selection", selection: [["scrap", "Списання"], ["unbuild", "Розбирання"], ["return_supplier", "Повернення"]] },
                        production_case_mo_id: { type: "boolean" }, board_is_quarantine_case: { type: "boolean" },
                    }, records: [{ id: 1, decision_type: "scrap", production_case_mo_id: managed, board_is_quarantine_case: true }],
                } } },
                arch: '<form><field name="production_case_mo_id" invisible="1"/><field name="board_is_quarantine_case" invisible="1"/><field name="decision_type"/></form>',
            });
            const target = getFixture();
            for (const option of ["unbuild", "return_supplier"]) {
                assert.strictEqual(!!target.querySelector(`option[value='"${option}"']`), managed);
            }
            assert.ok(target.querySelector('option[value=\'"scrap"\']'));
        });
    }
});
