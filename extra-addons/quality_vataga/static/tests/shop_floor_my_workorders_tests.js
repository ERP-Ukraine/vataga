/** @odoo-module **/

import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { MrpMenuDialog } from "@mrp_workorder/mrp_display/dialog/mrp_menu_dialog";
import { ControlPanelButtons } from "@mrp_workorder/mrp_display/control_panel";
import { Domain } from "@web/core/domain";
import { browser } from "@web/core/browser/browser";
import { getShopFloorScope, createShopFloorReloader, workorderDomain, loadWorkorderPage, loadShopFloorData }
    from "@quality_vataga/shop_floor_my_workorders";
import { readShopFloorState, saveShopFloorState, shopFloorStorageKey }
    from "@quality_vataga/shop_floor_state";

QUnit.module("quality_vataga Shop Floor pages and counters", () => {
    function scope(values = {}) {
        return { employeeId: 7, sessionWorkorders: [249, 250], states: ["ready"],
            workcenters: null, workcenter: -1, key: "scope", ...values };
    }
    function makeDisplay() {
        const display = Object.create(MrpDisplay.prototype);
        Object.assign(display, {
            recordCacheIds: [],
            state: { activeWorkcenter: -1, workcenters: [{ id: 1 }, { id: 2 }], limit: 40 },
            props: { domain: [], context: { allowed_company_ids: [1] } },
            env: { localStorageName: "quality-test-db-user", services: { company: { activeCompanyIds: [1] } }, searchModel: {
                state: { workorderFilters: [{ name: "ready", isActive: true }] },
                searchItems: {}, query: [], exportState: () => ({ query: [] }),
            } },
            useEmployee: { employees: { admin: { id: 7 }, connected: [{ id: 7, workorder: [{ id: 249 }] }] } },
            model: { root: { config: {}, records: [], count: 0, offset: 0, limit: 40 } },
        });
        return display;
    }
    function fixture() {
        // Assignments are intentionally beyond the first forty parent MOs.
        const productions = Array.from({ length: 65 }, (_, i) => ({ id: i + 1, name: `MO${i + 1}`, company_id: 1 }));
        const rows = Array.from({ length: 250 }, (_, i) => ({ id: i + 1,
            production_id: productions[Math.floor(i / 4)],
            workcenter_id: i < 180 ? 1 : 2,
            state: i === 247 ? "cancel" : "ready",
            employee_assigned_ids: i >= 243 && i < 248 ? [7, 8] : i === 248 ? [8] : [],
        }));
        rows.forEach((row) => Object.defineProperty(row, "vataga_dispatch_state", {
            get: () => row.dispatch_state || row.state,
        }));
        const calls = [];
        function matches(row, domain) {
            // Domain.contains handles ordinary operators. Resolve the relational
            // `any` predicate against the parent fixture, as the ORM would.
            const normalized = new Domain(domain).toList().map((leaf) => {
                if (!Array.isArray(leaf)) return leaf;
                if (leaf[1] === "any") return [Number(matches(row[leaf[0]], leaf[2])), "=", 1];
                if (leaf[1] === "=" && leaf[2] === false && Array.isArray(row[leaf[0]])) {
                    return [Number(row[leaf[0]].length === 0), "=", 1];
                }
                return leaf;
            });
            return new Domain(normalized).contains(row);
        }
        const context = { allowed_company_ids: [1] };
        const model = {
            initialLimit: 40,
            orm: {
                async webSearchRead(name, domain, kwargs) {
                    calls.push({ name, method: "webSearchRead", domain, kwargs });
                    const selected = rows.filter((row) => matches(row, domain));
                    return { records: selected.slice(kwargs.offset, kwargs.offset + kwargs.limit)
                        .map((row) => ({ id: row.id, production_id: row.production_id.id })), length: selected.length };
                },
                async readGroup(name, domain, fields, groupby, kwargs) {
                    calls.push({ name, method: "readGroup", domain, kwargs });
                    const grouped = {};
                    rows.filter((row) => matches(row, domain)).forEach((row) => {
                        grouped[row.workcenter_id] = (grouped[row.workcenter_id] || 0) + 1;
                    });
                    return Object.entries(grouped).map(([id, count]) => ({ workcenter_id: [Number(id), "Center"], __count: count }));
                },
                async searchCount(name, domain, kwargs) {
                    calls.push({ name, method: "searchCount", domain, kwargs });
                    return (name === "mrp.workorder" ? rows : productions).filter((row) => matches(row, domain)).length;
                },
            },
            async _loadRecords(config) {
                calls.push({ method: "parents", ids: config.resIds });
                return config.resIds.map((id) => ({ id }));
            },
        };
        return { model, rows, calls, config: { domain: [], context, currentCompanyId: 1, offset: 0, limit: 40 } };
    }

    QUnit.test("my WO domain keeps assignment and unassigned session rules; centers are not employee-scoped", (assert) => {
        const config = { domain: [["company_id", "=", 1]] };
        const mine = workorderDomain(config, scope(), { mine: true });
        assert.ok(mine.some((leaf) => Array.isArray(leaf) && leaf[0] === "employee_assigned_ids"));
        assert.ok(mine.some((leaf) => Array.isArray(leaf) && leaf[0] === "production_id" && leaf[1] === "any"));
        const center = workorderDomain(config, scope({ workcenter: 2 }), { center: true });
        assert.notOk(center.some((leaf) => Array.isArray(leaf) && leaf[0] === "employee_assigned_ids"));
        assert.ok(center.some((leaf) => Array.isArray(leaf) && leaf[0] === "workcenter_id" && leaf[2] === 2));
    });

    QUnit.test("250 WOs: my assignments beyond MO page one, session fallback and unique parent batching", async (assert) => {
        const { model, config, calls } = fixture();
        const page = await loadWorkorderPage(model, config, scope());
        assert.deepEqual(page.ids, [244, 245, 246, 247, 250], "cancelled excluded, foreign assignment in session excluded");
        assert.strictEqual(page.length, 5);
        assert.deepEqual(calls.find((c) => c.method === "parents").ids, [61, 62, 63]);
        assert.strictEqual(calls.filter((c) => c.method === "parents").length, 1);
        assert.strictEqual(calls[0].kwargs.order, "production_id, date_start, id", "ORM uses native production priority before pagination");
        assert.deepEqual(calls[0].kwargs.context.allowed_company_ids, [1]);
        assert.strictEqual(calls[0].kwargs.context.current_company_id, 1);
        assert.notOk(calls[0].kwargs.context.vataga_dispatch_scope_domain.some((leaf) =>
            Array.isArray(leaf) && leaf[0] === "vataga_dispatch_state"), "candidate scope cannot recurse into dispatch search");
    });

    QUnit.test("a center pages WOs, not forty parent MOs, and never leaks siblings", async (assert) => {
        const { model, config } = fixture();
        const result = await loadShopFloorData(model, config, scope({ workcenter: 2 }), () => { throw Error("MO paging must not run"); });
        assert.strictEqual(result.length, 69);
        assert.strictEqual(config.qualityShopFloorPage.ids.length, 40);
        assert.strictEqual(config.qualityShopFloorPage.ids[0], 181);
        const display = makeDisplay();
        display.state.activeWorkcenter = 2;
        const wo = (id, center) => ({ resId: id, data: { state: "ready", workcenter_id: [center], employee_assigned_ids: { resIds: [] } } });
        display.model.root.records = [{ data: { workorder_ids: { records: [wo(180, 1), wo(181, 2), wo(221, 2)] } } }];
        display.model.root.config.qualityShopFloorPage = { ...config.qualityShopFloorPage, key: display.shopFloorScope.key };
        assert.deepEqual(display.filteredWorkorders.map((r) => r.resId), [181]);
    });

    QUnit.test("physical shortage removes a native-ready WO from both page and center count", async (assert) => {
        const { model, config, rows } = fixture();
        rows[180].dispatch_state = "waiting";
        rows[181].dispatch_state = "waiting";
        await loadShopFloorData(model, config, scope({ workcenter: 2 }), () => {});
        assert.strictEqual(config.qualityShopFloorPage.counts.centers[2], 67);
        assert.notOk(config.qualityShopFloorPage.ids.includes(181));
        const waiting = await loadWorkorderPage(model, config, scope({ states: ["waiting"], workcenter: 2 }));
        assert.deepEqual(waiting.ids, [181, 182]);
        rows[180].dispatch_state = "ready";
        config.offset = 0;
        await loadShopFloorData(model, config, scope({ workcenter: 2 }), () => {});
        assert.strictEqual(config.qualityShopFloorPage.counts.centers[2], 68, "normal refresh picks up supplied materials");
    });

    QUnit.test("all inactive counts are complete and independent of current page", async (assert) => {
        const { model, config } = fixture();
        await loadShopFloorData(model, config, scope({ workcenter: 2 }), () => {});
        assert.deepEqual(config.qualityShopFloorPage.counts, { centers: { 1: 180, 2: 69 }, productions: 65, mine: 5 });
        config.offset = 40;
        await loadShopFloorData(model, config, scope({ workcenter: 2 }), () => {});
        assert.deepEqual(config.qualityShopFloorPage.counts, { centers: { 1: 180, 2: 69 }, productions: 65, mine: 5 });
        assert.strictEqual(config.qualityShopFloorPage.ids.length, 29);
    });

    QUnit.test("empty late WO page returns to zero without parent RPC or reload loop", async (assert) => {
        const { model, config, calls } = fixture();
        config.offset = 999;
        const result = await loadWorkorderPage(model, config, scope());
        assert.strictEqual(config.offset, 0);
        assert.strictEqual(result.length, 5);
        assert.strictEqual(calls.filter((c) => c.method === "webSearchRead").length, 2);
        assert.strictEqual(calls.filter((c) => c.method === "parents").length, 1);
    });

    QUnit.test("refresh keeps surviving card order without retaining removed operations", async (assert) => {
        const { model, config, rows } = fixture();
        config.qualityShopFloorPage = { key: "scope", ids: [250, 247, 244, 246, 245] };
        const first = await loadWorkorderPage(model, config, scope());
        assert.deepEqual(first.ids, [250, 247, 244, 246, 245]);
        rows[246].state = "done";
        const next = await loadWorkorderPage(model, config, scope());
        assert.deepEqual(next.ids, [250, 244, 246, 245], "completed WO removed, other cards retain their positions");
    });

    QUnit.test("starting a second card preserves native displayed order across employee-session refresh", (assert) => {
        const display = makeDisplay();
        display.state.activeWorkcenter = 2;
        display.state.activeResModel = "mrp.workorder";
        display.env.searchModel.state.workorderFilters.push({ name: "progress", isActive: true });
        const workorders = [181, 182].map((id) => ({ resId: id, data: {
            state: "ready", date_start: id, workcenter_id: [2], employee_assigned_ids: { resIds: [] },
        } }));
        display.model.root.records = [{ resId: 1, data: { workorder_ids: { records: workorders } } }];
        display.model.root.config.qualityShopFloorPage = { key: display.shopFloorScope.key, ids: [181, 182] };
        assert.deepEqual(display.relevantRecords.map(({ resId }) => resId), [181, 182]);
        workorders[1].data.state = "progress";
        display.useEmployee.employees.connected[0].workorder.push({ id: 182 });
        display.recordCacheIds = [];
        display.model.root.config.qualityShopFloorPage = { key: display.shopFloorScope.key, ids: [182, 181] };
        assert.deepEqual(display.relevantRecords.map(({ resId }) => resId), [181, 182],
            "native progress sorting must not move the active card after its first render");
    });

    QUnit.test("production priority raises a later card while equal priorities stay stable", (assert) => {
        const display = makeDisplay();
        display.state.activeWorkcenter = 2;
        display.state.activeResModel = "mrp.workorder";
        const wo = (id) => ({ resId: id, data: { state: "ready", date_start: id,
            workcenter_id: [2], employee_assigned_ids: { resIds: [] } } });
        const productions = [181, 182, 183].map((id) => ({ resId: id, data: {
            priority: "0", workorder_ids: { records: [wo(id)] } } }));
        display.model.root.records = productions;
        display.model.root.config.qualityShopFloorPage = { key: display.shopFloorScope.key, ids: [181, 182, 183] };
        assert.deepEqual(display.relevantRecords.map(({resId}) => resId), [181, 182, 183]);
        productions[2].data.priority = "1";
        assert.deepEqual(display.relevantRecords.map(({resId}) => resId), [183, 181, 182]);
        productions[1].data.workorder_ids.records[0].data.date_start = 0;
        assert.deepEqual(display.relevantRecords.map(({resId}) => resId), [183, 181, 182]);
        productions[0].data.priority = "1";
        assert.deepEqual(display.relevantRecords.map(({resId}) => resId), [183, 181, 182]);
    });

    QUnit.test("no employee yields no my WOs, while the center still has its operations", async (assert) => {
        const { model, config, calls } = fixture();
        assert.strictEqual((await loadWorkorderPage(model, config, scope({ employeeId: false }))).length, 0);
        assert.notOk(calls.some((c) => c.method === "parents"));
        assert.strictEqual((await loadWorkorderPage(model, config, scope({ employeeId: false, workcenter: 2 }))).length, 69);
    });

    QUnit.test("station, MO search and state filters apply to page and counters", async (assert) => {
        const { model, config } = fixture();
        config.domain = [["name", "=", "MO62"]];
        await loadShopFloorData(model, config, scope({ workcenters: [2], workcenter: 2 }), () => {});
        assert.strictEqual(config.qualityShopFloorPage.counts.productions, 1);
        assert.strictEqual(config.qualityShopFloorPage.counts.centers[2], 3);
        assert.strictEqual(config.qualityShopFloorPage.counts.mine, 3);
        assert.deepEqual(config.qualityShopFloorPage.ids, [245, 246, 247]);
        await loadShopFloorData(model, config, scope({ states: ["progress"], workcenter: 2 }), () => {});
        assert.deepEqual(config.qualityShopFloorPage.counts.centers, {});
        assert.strictEqual(config.qualityShopFloorPage.counts.mine, 0);
    });

    QUnit.test("WO to All MO restores native paging and explicitly clears WO ids on config commit", async (assert) => {
        const { model, config } = fixture();
        await loadShopFloorData(model, config, scope(), () => {});
        const committed = { ...config };
        const next = { ...committed };
        let nativeCalls = 0;
        const result = await loadShopFloorData(model, next, scope({ workcenter: 0 }), async () => {
            nativeCalls++;
            return { records: [{ id: 1 }], length: 65 };
        });
        Object.assign(committed, next); // Actual RelationalModel commit semantics.
        assert.strictEqual(nativeCalls, 1);
        assert.strictEqual(committed.qualityShopFloorPage.ids, null);
        assert.strictEqual(result.length, 65);
        assert.strictEqual(committed.qualityShopFloorPage.counts.productions, 65);
    });

    QUnit.test("stale scope never renders an old page; changing employee and search changes the key", (assert) => {
        const display = makeDisplay();
        const before = display.shopFloorScope.key;
        display.model.root.config.qualityShopFloorPage = { key: before, ids: [1], counts: {} };
        display.useEmployee.employees.admin.id = 8;
        assert.notEqual(display.shopFloorScope.key, before);
        assert.deepEqual(display.filteredWorkorders, []);
        assert.deepEqual(display.productions, []);
        assert.strictEqual(display.qualityPageLoading, true);
        assert.deepEqual(display.qualityShopFloorCounts, { pending: true });
        const second = display.shopFloorScope.key;
        display.props.domain = [["name", "=", "MO1"]];
        assert.notEqual(display.shopFloorScope.key, second);
    });

    QUnit.test("counter DOM inputs do not count only loaded cards or show false zero while changing scope", (assert) => {
        const panel = Object.create(ControlPanelButtons.prototype);
        panel.props = { workcenters: [{ id: 1, display_name: "C1" }, { id: 2, display_name: "C2" }],
            productionCount: 1, workorders: [], adminWorkorders: [], relevantCount: 0, activeWorkcenter: 2,
            qualityCounts: { centers: { 1: 180, 2: 69 }, productions: 65, mine: 5 } };
        assert.deepEqual(panel.workcenterButtons.map(([, b]) => b.count), [65, 5, 180, 69]);
        panel.props.qualityCounts = { pending: true };
        assert.deepEqual(panel.workcenterButtons.map(([, b]) => b.count), ["…", "…", "…", "…"]);
    });

    QUnit.test("refresh state is separated by database/user/action/company; no employee is logged in from storage", (assert) => {
        const display = makeDisplay();
        const key = shopFloorStorageKey(display.env);
        try {
            display.model.root.offset = 40;
            saveShopFloorState(display);
            assert.strictEqual(readShopFloorState(display.env).workcenter, -1);
            assert.strictEqual(readShopFloorState(display.env).offset, 40);
            assert.notOk("employeeId" in readShopFloorState(display.env));
            display.env.services.company.activeCompanyIds = [2];
            assert.strictEqual(readShopFloorState(display.env), null);
            display.env.services.company.activeCompanyIds = [1];
            browser.sessionStorage.setItem(key, "{bad");
            assert.strictEqual(readShopFloorState(display.env), null);
        } finally {
            browser.sessionStorage.removeItem(key);
        }
    });

    QUnit.test("coalesced refresh drains a replacement native root instead of losing its pending search", async (assert) => {
        const display = makeDisplay();
        let release;
        const olderResponse = new Promise((resolve) => { release = resolve; });
        const oldRoot = display.model.root;
        oldRoot.load = async () => { await olderResponse; };
        const reload = createShopFloorReloader(display);
        const first = reload();
        let calls = 0;
        display.props.domain = [["name", "=", "MO2"]];
        display.model.root = { config: {}, async load(params) {
            calls++;
            assert.deepEqual(params.domain, display.props.domain, "latest domain is forwarded to native root.load");
            this.config.qualityShopFloorPage = { key: display.shopFloorScope.key };
        } };
        assert.strictEqual(reload(), first, "one coordinator owns the in-flight requests");
        release();
        await first;
        assert.strictEqual(calls, 1, "replacement root is loaded once after the old response");
        assert.strictEqual(display.model.root.config.qualityShopFloorPage.key, display.shopFloorScope.key);
    });

    QUnit.test("a pending native props update stamps metadata with the actual requested search domain", (assert) => {
        const display = makeDisplay();
        const nextDomain = [["name", "=", "MO2"]];
        const actual = getShopFloorScope(display, nextDomain);
        assert.notEqual(actual.key, display.shopFloorScope.key, "old props cannot label the next search result");
        display.props.domain = nextDomain;
        assert.strictEqual(actual.key, display.shopFloorScope.key, "metadata matches once native props commit");
    });

    QUnit.test("stable stale metadata fails once instead of issuing an unbounded request loop", async (assert) => {
        const display = makeDisplay();
        let calls = 0;
        display.model.root.load = async () => { calls++; };
        await assert.rejects(createShopFloorReloader(display)(), /stale scope metadata/);
        assert.strictEqual(calls, 1);
    });

    QUnit.test("cards use the current search root when native render cached the previous selection", (assert) => {
        const display = makeDisplay();
        display.state.activeWorkcenter = 0;
        display.state.activeResModel = "mrp.production";
        // Native relational records always carry data, including the WO
        // relation used by the existing priority-preserving selector.
        display._relevantRecords = [{ resId: 41, data: { priority: "0", workorder_ids: { records: [] } } }];
        display.model.root.records = [{ resId: 42, data: { priority: "0", workorder_ids: { records: [] } } }];
        display.model.root.config.qualityShopFloorPage = { key: display.shopFloorScope.key, ids: null };
        assert.deepEqual(display.relevantRecords.map((record) => record.resId), [42],
            "one counted MO must display its actual card rather than stale native demo placeholders");
    });

    QUnit.test("an ordinary MO view with no selected center remains the native MO mode", (assert) => {
        const display = makeDisplay();
        display.state.activeWorkcenter = false;
        assert.strictEqual(getShopFloorScope(display).workcenter, 0);
        display.group_mrp_routings = false;
        assert.strictEqual(display.qualityPageLoading, false);
        assert.strictEqual(display.qualityShopFloorCounts, undefined, "native counters are retained outside WO mode");
    });

    QUnit.test("a workorder entry restores All/Done after a native document without leaking another entry", (assert) => {
        const display = makeDisplay();
        const context = {workcenter_id: 106, active_model: "mrp.workorder", active_id: 1213};
        display.props.context = context;
        display.state.activeWorkcenter = 0;
        display.env.searchModel.exportState = () => ({query: [{searchItemId: 12}], searchItems: [[12, {name: "filter_done"}]]});
        display.env.searchModel.state.workorderFilters = [{name: "done", isActive: true}];
        const key = shopFloorStorageKey(display.env, context);
        const action = Object.create(MrpDisplayAction.prototype);
        Object.assign(action, {env: display.env, props: {action: {context}},
            withSearchProps: {context, searchModelArgs: {}}});
        try {
            assert.strictEqual(action.qualityWithSearchProps, action.withSearchProps, "first entry keeps native defaults");
            saveShopFloorState(display);
            const restored = action.qualityWithSearchProps;
            assert.strictEqual(readShopFloorState(display.env, context).workcenter, 0, "All survives, not the forced default center");
            assert.deepEqual(JSON.parse(restored.globalState.searchModel), display.env.searchModel.exportState(), "Done/search use native state");
            assert.deepEqual(restored.searchModelArgs.qualitySavedStates, ["done"]);
            assert.strictEqual(readShopFloorState(display.env, {...context, active_id: 1214}), null, "another order retains its own defaults");
            assert.notEqual(key, shopFloorStorageKey(display.env), "normal app storage is separate");
            assert.notEqual(key, shopFloorStorageKey(display.env, {...context, workcenter_id: 107}));
        } finally { browser.sessionStorage.removeItem(key); }
    });

    QUnit.test("refresh reuses the native WithSearch state; an explicit dashboard center takes priority", (assert) => {
        const display = makeDisplay();
        const key = shopFloorStorageKey(display.env);
        display.env.searchModel.exportState = () => ({ query: [{ searchItemId: 12 }], searchItems: [[12, { name: "MO filter" }]] });
        try {
            saveShopFloorState(display);
            const action = Object.create(MrpDisplayAction.prototype);
            Object.assign(action, { env: display.env, props: { action: { context: {} } },
                withSearchProps: { context: { allowed_company_ids: [1] }, searchModelArgs: {} } });
            const restored = action.qualityWithSearchProps;
            assert.deepEqual(JSON.parse(restored.globalState.searchModel), display.env.searchModel.exportState());
            assert.deepEqual(restored.searchModelArgs.qualitySavedStates, ["ready"]);
            assert.deepEqual(restored.context, { allowed_company_ids: [1] });
            action.props.action.context.workcenter_id = 2;
            assert.strictEqual(action.qualityWithSearchProps, action.withSearchProps);
        } finally {
            browser.sessionStorage.removeItem(key);
        }
    });
});

QUnit.module("quality_vataga workcenter unblock refresh", () => {
    QUnit.test("one standard unblock precedes one refresh and close on double click", async (assert) => {
        const calls = [];
        let finish;
        const rpc = new Promise((resolve) => { finish = resolve; });
        const record = { data: { workcenter_id: [106, "Demo"] } };
        const menu = Object.create(MrpMenuDialog.prototype);
        menu.orm = { call: (...args) => { calls.push(args); return rpc; } };
        menu.props = { record,
            reload: async (value) => { assert.strictEqual(value, record); calls.push("reload"); },
            close: () => calls.push("close") };
        const first = menu.unblock();
        assert.strictEqual(menu.unblock(), first, "repeated click shares the in-flight request");
        assert.deepEqual(calls, [["mrp.workcenter", "unblock", [[106]]]]);
        finish(true);
        await first;
        assert.deepEqual(calls.slice(1), ["reload", "close"]);
        assert.strictEqual(menu.qualityUnblocking, null);
    });
    QUnit.test("server failure does not close or refresh and permits retry", async (assert) => {
        const menu = Object.create(MrpMenuDialog.prototype);
        let attempts = 0;
        const calls = [];
        menu.orm = { call: async () => { if (++attempts === 1) throw new Error("Access denied"); } };
        menu.props = { record: { data: { workcenter_id: [106] } },
            reload: async () => calls.push("reload"), close: () => calls.push("close") };
        await assert.rejects(menu.unblock(), /Access denied/);
        assert.deepEqual(calls, []);
        assert.strictEqual(menu.qualityUnblocking, null);
        await menu.unblock();
        assert.strictEqual(attempts, 2);
        assert.deepEqual(calls, ["reload", "close"]);
    });
});

QUnit.module("quality_vataga workcenter move refresh", () => {
    QUnit.test("standard update completes before counter refresh and close", async (assert) => {
        const menu = Object.create(MrpMenuDialog.prototype);
        const calls = [];
        let params;
        menu.dialogService = { add: (Dialog, options) => { params = options; } };
        const record = { resId: 12, data: { workcenter_id: [106] },
            update: async (...args) => calls.push(["update", ...args]) };
        menu.props = { record, params: { workcenters: [[106,"A"],[107,"B"]] },
            removeFromCache: (id) => calls.push(["remove",id]),
            reload: async (value) => { assert.strictEqual(value, record); calls.push("reload"); },
            close: () => calls.push("close") };
        menu.moveToWorkcenter();
        assert.deepEqual(params.workcenters, [[107,"B"]]);
        await params.confirm([{id:107,display_name:"B"}]);
        assert.deepEqual(calls, [["update",{workcenter_id:[107,"B"]},{save:true}],["remove",12],"reload","close"]);
    });
    QUnit.test("server rejection keeps the menu and does not refresh or remove the card", async (assert) => {
        const menu = Object.create(MrpMenuDialog.prototype);
        let params;
        menu.dialogService = { add: (Dialog, options) => { params = options; } };
        const calls = [];
        menu.props = { record: { data: { workcenter_id:[106] }, update: async () => { throw Error("in progress"); } },
            params: {workcenters:[[106,"A"],[107,"B"]]}, removeFromCache: () => calls.push("remove"),
            reload: async () => calls.push("reload"), close: () => calls.push("close") };
        menu.moveToWorkcenter();
        await assert.rejects(params.confirm([{id:107,display_name:"B"}]), /in progress/);
        assert.deepEqual(calls, []);
    });
});
