/** @odoo-module **/

import "@product_alternatives_vataga/fields/product_analog_marker";
import { click, editInput, getFixture, nextTick } from "@web/../tests/helpers/utils";
import { makeView, setupViewRegistries } from "@web/../tests/views/helpers";

QUnit.module("Product analog manufacturing form", (hooks) => {
    let target;
    let serverData;
    hooks.beforeEach(() => {
        setupViewRegistries();
        target = getFixture();
        serverData = {
            models: {
                "mrp.production": {
                    fields: {
                        origin: { type: "char" },
                        qty_producing: { type: "float" },
                        move_raw_ids: { type: "one2many", relation: "stock.move", relation_field: "raw_material_production_id" },
                    },
                    records: [{ id: 1, origin: "TEST", qty_producing: 0, move_raw_ids: [11, 12] }],
                },
                "stock.move": {
                    fields: {
                        raw_material_production_id: { type: "many2one", relation: "mrp.production" },
                        product_id: { type: "many2one", relation: "product.product" },
                        product_uom: { type: "many2one", relation: "uom.uom" },
                        quantity: { type: "float" },
                        picked: { type: "boolean" },
                        analog_marker: { type: "text" },
                        analog_product_data: { type: "json" },
                        raw_material_production_state: { type: "char" },
                    },
                    records: [
                        { id: 11, raw_material_production_id: 1, product_id: 1, product_uom: 1,
                            quantity: 2, picked: false, analog_marker: "(A)",
                            analog_product_data: [{ id: 2, display_name: "Analog B" }],
                            raw_material_production_state: "confirmed" },
                        { id: 12, raw_material_production_id: 1, product_id: 4, product_uom: 1,
                            quantity: 3, picked: false, analog_marker: "", analog_product_data: [],
                            raw_material_production_state: "confirmed" },
                    ],
                },
                "product.product": {
                    fields: { name: { type: "char" } },
                    records: [{ id: 1, name: "Original A" }, { id: 2, name: "Analog B" },
                        { id: 3, name: "Analog C" }, { id: 4, name: "Other component" }],
                },
                "uom.uom": { fields: { name: { type: "char" } }, records: [{ id: 1, name: "Units" }] },
            },
        };
    });

    async function makeForm(mockRPC) {
        await makeView({
            type: "form", resModel: "mrp.production", resId: 1, serverData, mockRPC,
            arch: `<form><field name="origin" required="1"/><field name="qty_producing"/>
                <field name="move_raw_ids"><tree editable="bottom">
                    <field name="product_id"/><field name="product_uom"/>
                    <field name="analog_product_data" column_invisible="1"/>
                    <field name="raw_material_production_state" column_invisible="1"/>
                    <field name="analog_marker" widget="product_analog_marker"
                        options="{'mode': 'select', 'targetModel': 'stock.move'}"/>
                    <field name="quantity"/><field name="picked"/>
                </tree></field></form>`,
        });
    }

    async function checkComponent(row) {
        await click(target, `.o_data_row:nth-child(${row}) [name="quantity"]`);
        await click(target, `.o_data_row:nth-child(${row}) [name="picked"] input`);
    }

    QUnit.test("flushes header and active component edits before replacement and reload", async (assert) => {
        let replacements = 0;
        await makeForm(async (route, args, performRPC) => {
            if (args.method === "web_save") {
                const result = await performRPC(route, args);
                if (args.kwargs.specification.move_raw_ids) {
                    // A real MO may reorder components after manual consumption changes.
                    result[0].move_raw_ids.reverse();
                }
                return result;
            }
            if (args.method === "action_replace_with_analog_product") {
                assert.deepEqual(args.args[0], [11], "the originally selected component is replaced");
                const [production] = await performRPC(route, {
                    model: "mrp.production", method: "read", args: [[1], ["origin", "qty_producing"]], kwargs: {},
                });
                const [move, other] = await performRPC(route, {
                    model: "stock.move", method: "read", args: [[11, 12], ["quantity", "picked"]], kwargs: {},
                });
                assert.strictEqual(production.origin, "TEST unsaved header");
                assert.strictEqual(production.qty_producing, 1);
                assert.strictEqual(other.quantity, 4.5);
                assert.strictEqual(other.picked, true, "sibling checkbox was saved before the RPC");
                assert.strictEqual(move.picked, true, "target checkbox was saved before the RPC");
                const productId = args.args[1];
                assert.strictEqual(productId, replacements ? 3 : 2);
                replacements++;
                const name = productId === 2 ? "Analog B" : "Analog C";
                const analogs = [{ id: 3, display_name: "Analog C" }];
                await performRPC(route, { model: "stock.move", method: "write", kwargs: {},
                    args: [[11], { product_id: productId, picked: false, analog_product_data: analogs }] });
                // Let the save's render finish before the network reply arrives.
                await nextTick();
                return { product_id: productId, product_display_name: name,
                    product_uom_id: 1, product_uom_name: "Units", analog_marker: "(A)",
                    analog_product_data: analogs };
            }
        });
        await editInput(target, '.o_field_widget[name="origin"] input', "TEST unsaved header");
        await editInput(target, '.o_field_widget[name="qty_producing"] input', "1");
        await checkComponent(2);
        await editInput(target, '.o_data_row:nth-child(2) .o_field_float input', "4.5");
        await checkComponent(1);
        await click(target, '.o_product_analog_marker_button');
        await click(target, '.o_product_analog_marker_select');
        await nextTick();
        assert.strictEqual(replacements, 1);
        assert.strictEqual(target.querySelector('.o_data_row:nth-child(1) [name="product_id"]').textContent.trim(), "Analog B");
        assert.strictEqual(target.querySelector('.o_field_widget[name="origin"] input').value, "TEST unsaved header");
        assert.containsOnce(target, '.o_data_row:nth-child(2) input:checked');
        assert.containsNone(target, '.o_data_row:nth-child(1) input:checked', "analog is not marked consumed");
        assert.strictEqual(target.querySelector('.o_data_row:nth-child(2) [name="quantity"]').textContent.trim(), "4.50");

        // The next selection uses the refreshed row and preserves the same edits.
        await checkComponent(1);
        await click(target, '.o_product_analog_marker_button');
        await click(target, '.o_product_analog_marker_select');
        await nextTick();
        assert.strictEqual(replacements, 2);
        assert.containsOnce(target, '.o_data_row:nth-child(2) input:checked');
    });

    QUnit.test("invalid form keeps pending edits and does not replace the component", async (assert) => {
        let replacements = 0;
        await makeForm((route, args) => {
            if (args.method === "action_replace_with_analog_product") {
                replacements++;
            }
        });
        await editInput(target, '.o_field_widget[name="origin"] input', "");
        await checkComponent(2);
        await click(target, '.o_product_analog_marker_button');
        await click(target, '.o_product_analog_marker_select');
        assert.strictEqual(replacements, 0);
        assert.containsOnce(target, '.o_data_row:nth-child(2) input:checked');
        assert.strictEqual(target.querySelector('.o_field_widget[name="origin"] input').value, "");
    });
});
