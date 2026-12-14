/** @odoo-module **/
import { employeeCounter } from "@mrp_vataga/shop_floor/employee_progress";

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
