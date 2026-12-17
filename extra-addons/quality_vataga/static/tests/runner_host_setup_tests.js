/** @odoo-module **/
import { placeRunnerHostMarkup } from "@quality_vataga/../tests/runner_host_setup";

QUnit.module("quality_vataga runner hosting", () => {
    QUnit.test("host warning stays visible and analytics stays loaded outside per-test body", (assert) => {
        const doc = document.implementation.createHTMLDocument();
        doc.body.innerHTML = '<div id="qunit"></div><div><span id="oe_neutralize_banner">Test database</span></div><script src="https://static.cloudflareinsights.com/beacon.min.js/test"></script>';
        const banner = doc.getElementById("oe_neutralize_banner");
        const script = doc.querySelector("script");
        placeRunnerHostMarkup(doc);
        assert.strictEqual(banner.parentElement.parentElement.id, "qunit");
        assert.strictEqual(banner.textContent, "Test database");
        assert.strictEqual(script.parentElement, doc.head, "same script, not removed or disabled");
        assert.strictEqual(doc.body.children.length, 1);
    });
    QUnit.test("unexpected markup and unrelated scripts remain exposed to native cleanup", (assert) => {
        const doc = document.implementation.createHTMLDocument();
        doc.body.innerHTML = '<div id="qunit"></div><div id="test-leak"></div><script src="https://example.invalid/leak.js"></script>';
        const leak = doc.getElementById("test-leak"), script = doc.querySelector("script");
        placeRunnerHostMarkup(doc);
        assert.strictEqual(leak.parentElement, doc.body);
        assert.strictEqual(script.parentElement, doc.body);
        assert.strictEqual(doc.body.children.length, 3, "no generic whitelist or cleanup bypass");
    });
});
