/** @odoo-module **/

// Hosting markup already present before the first test is runner scaffolding,
// not a leak produced by that test. Keep the neutralization warning visible
// inside QUnit and the hosting analytics script in head, its normal location.
// Do this ONCE at begin; native per-test DOM leak assertions remain unchanged.
export function placeRunnerHostMarkup(doc) {
    const runner = doc.getElementById("qunit");
    if (!runner) return;
    const banner = doc.getElementById("oe_neutralize_banner");
    const wrapper = banner?.parentElement;
    if (wrapper?.parentElement === doc.body && wrapper.children.length === 1) {
        runner.prepend(wrapper);
    }
    for (const script of doc.querySelectorAll("body > script[src]")) {
        const url = new URL(script.src, doc.baseURI);
        if (url.origin === "https://static.cloudflareinsights.com"
            && (url.pathname === "/beacon.min.js" || url.pathname.startsWith("/beacon.min.js/"))) {
            doc.head.append(script);
        }
    }
}

QUnit.begin(() => placeRunnerHostMarkup(document));
