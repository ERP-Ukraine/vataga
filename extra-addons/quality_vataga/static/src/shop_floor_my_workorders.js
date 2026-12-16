/** @odoo-module **/

import { useEffect, useSubEnv, onWillDestroy } from "@odoo/owl";
import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { MrpWorkcenterDialog } from "@mrp_workorder/mrp_display/dialog/mrp_workcenter_dialog";
import { MrpMenuDialog } from "@mrp_workorder/mrp_display/dialog/mrp_menu_dialog";
import { ControlPanelButtons } from "@mrp_workorder/mrp_display/control_panel";
import { Domain } from "@web/core/domain";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { readShopFloorState, saveShopFloorState } from "@quality_vataga/shop_floor_state";

export function getShopFloorScope(display, domain = display.props.domain) {
    const { employees } = display.useEmployee;
    const employeeId = employees.admin.id || false;
    const employee = employees.connected.find(({ id }) => id === employeeId);
    const sessionWorkorders = (employee?.workorder || []).map(({ id }) => id).sort((a, b) => a - b);
    const search = display.env.searchModel;
    const states = search.state.workorderFilters.filter((f) => f.isActive && f.name !== "cancel")
        .map((f) => f.name);
    const station = Object.values(search.searchItems).find((s) => s.name === "shop_floor_this_station");
    const workcenters = station && search.query.some((q) => q.searchItemId === station.id)
        ? display.state.workcenters.map(({ id }) => id) : null;
    const workcenter = Number(display.state.activeWorkcenter) || 0;
    return {
        employeeId, sessionWorkorders, states, workcenters, workcenter,
        orderKey: JSON.stringify([workcenter, states, workcenters, domain, display.props.context]),
        key: JSON.stringify([workcenter, employeeId, sessionWorkorders, states, workcenters,
            domain, display.props.context]),
    };
}

export function createShopFloorReloader(display, isAlive = () => true) {
    let pending;
    let generation = 0;
    return () => {
        generation++;
        if (!pending) {
            pending = (async () => {
                while (isAlive()) {
                    const requestedGeneration = generation;
                    const root = display.model.root;
                    const requestedKey = display.shopFloorScope.key;
                    await root.load({ domain: display.props.domain,
                        offset: display.state.offset, limit: display.state.limit });
                    // A reload requested after a mutation cannot reuse a read
                    // started before that mutation, even when its scope matches.
                    if (requestedGeneration !== generation) continue;
                    if (!isAlive() || display.group_mrp_routings === false
                        || display.model.root.config.groupBy?.length) {
                        break;
                    }
                    // useModel replaces the root on a search change. A refresh
                    // already in flight belongs to its old root, and cannot
                    // satisfy a coalesced request for the new root or scope.
                    if (display.model.root === root
                        && root.config.qualityShopFloorPage?.key === display.shopFloorScope.key) {
                        break;
                    }
                    if (display.model.root === root && requestedKey === display.shopFloorScope.key) {
                        throw new Error("Shop Floor refresh returned stale scope metadata");
                    }
                    display.state.offset = 0;
                    display.invalidateRecordIdsCache();
                }
            })().finally(() => { pending = null; });
        }
        return pending;
    };
}

export function workorderDomain(config, scope, { mine = false, center = false, dispatch = true } = {}) {
    const parts = [
        [["production_id", "any", config.domain]],
        dispatch ? [["vataga_dispatch_state", scope.states.length ? "in" : "!=", scope.states.length ? scope.states : "cancel"]] : [],
        scope.workcenters ? [["workcenter_id", "in", scope.workcenters]] : [],
    ];
    if (mine) {
        // Preserve the existing assignment rule, including its unassigned
        // session fallback. Centers do NOT gain an employee filter.
        parts.push(scope.employeeId ? Domain.or([
            [["employee_assigned_ids", "in", [scope.employeeId]]],
            [["employee_assigned_ids", "=", false], ["id", "in", scope.sessionWorkorders]],
        ]) : [["id", "=", false]]);
    }
    if (center) {
        parts.push([["workcenter_id", "=", scope.workcenter]]);
    }
    return Domain.and(parts).toList();
}

export async function loadWorkorderPage(model, config, scope) {
    const context = { ...config.context, current_company_id: config.currentCompanyId };
    const domain = workorderDomain(config, scope, {
        mine: scope.workcenter === -1, center: scope.workcenter > 0,
    });
    const limit = config.limit || model.initialLimit;
    const search = (offset) => model.orm.webSearchRead("mrp.workorder", domain, {
        specification: { production_id: {} }, order: "production_id, date_start, id", offset, limit,
        context: { ...context, vataga_dispatch_scope_domain: workorderDomain(config, scope, {
            mine: scope.workcenter === -1, center: scope.workcenter > 0, dispatch: false }) },
    });
    config.offset ||= 0;
    config.limit = limit;
    config.countLimit = Number.MAX_SAFE_INTEGER;
    let page = await search(config.offset);
    if (config.offset && !page.records.length) {
        config.offset = 0;
        page = await search(0);
    }
    const foundIds = page.records.map(({ id }) => id);
    const previous = config.qualityShopFloorPage;
    // Keep the position of cards that still belong to this page. Starting a
    // timer changes date_start; it must not move every visible card again.
    const orderKey = scope.orderKey || scope.key;
    const oldIds = previous?.key === scope.key || previous?.orderKey === orderKey ? previous.ids || [] : [];
    const ids = [...oldIds.filter((id) => foundIds.includes(id)),
        ...foundIds.filter((id) => !oldIds.includes(id))];
    // The native cards still receive the complete MO graph. Only the WO page
    // is selected first, so sibling operations cannot leak into this page.
    const productionIds = [...new Set(page.records.map(({ production_id }) => production_id))];
    const records = productionIds.length
        ? await model._loadRecords({ ...config, resIds: productionIds, context }) : [];
    return { records, length: page.length, ids };
}

export async function loadShopFloorData(model, config, scope, nativeLoad) {
    const context = { ...config.context, current_company_id: config.currentCompanyId };
    config.countLimit = Number.MAX_SAFE_INTEGER;
    const isMO = scope.workcenter === 0;
    const isMine = scope.workcenter === -1;
    const [page, groups, moCount, myCount] = await Promise.all([
        isMO ? nativeLoad(config) : loadWorkorderPage(model, config, scope),
        model.orm.readGroup("mrp.workorder", workorderDomain(config, scope),
            ["workcenter_id"], ["workcenter_id"], { lazy: false, context: { ...context,
                vataga_dispatch_scope_domain: workorderDomain(config, scope, { dispatch: false }) } }),
        isMO ? null : model.orm.searchCount("mrp.production", config.domain, { context }),
        isMine ? null : model.orm.searchCount("mrp.workorder",
            workorderDomain(config, scope, { mine: true }), { context: { ...context,
                vataga_dispatch_scope_domain: workorderDomain(config, scope, { mine: true, dispatch: false }) } }),
    ]);
    const centers = Object.fromEntries(groups.filter((g) => g.workcenter_id)
        .map((g) => [g.workcenter_id[0], g.__count]));
    // _updateConfig commits by Object.assign. A fresh value (not delete on its
    // temporary copy) is necessary when moving from WO paging back to MO.
    config.qualityShopFloorPage = {
        key: scope.key, orderKey: scope.orderKey || scope.key, ids: isMO ? null : page.ids,
        counts: { centers, productions: isMO ? page.length : moCount, mine: isMine ? page.length : myCount },
    };
    return { records: page.records, length: page.length };
}

ControlPanelButtons.props = { ...ControlPanelButtons.props, qualityCounts: { type: Object, optional: true } };
patch(ControlPanelButtons.prototype, {
    get workcenterButtons() {
        const buttons = super.workcenterButtons;
        const counts = this.props.qualityCounts;
        if (!counts) {
            return buttons;
        }
        return buttons.map(([id, button]) => [id, {
            ...button,
            count: counts.error ? "—" : counts.pending ? "…" : id === "0" ? counts.productions
                : id === "-1" ? counts.mine : counts.centers[id] || 0,
        }]);
    },
});

patch(MrpDisplay.prototype, {
    setup() {
        super.setup();
        const saved = !this.props.context.workcenter_id && readShopFloorState(this.env);
        if (saved && (saved.workcenter === 0 || saved.workcenter === -1
            || this.state.workcenters.some(({ id }) => id === saved.workcenter))) {
            this.state.activeWorkcenter = saved.workcenter;
            this.state.activeResModel = saved.workcenter ? "mrp.workorder" : "mrp.production";
            if (Number.isInteger(saved.limit) && saved.limit > 0 && saved.limit <= 200) {
                this.state.limit = saved.limit;
                this.model.config.limit = saved.limit;
            }
            if (Number.isInteger(saved.offset) && saved.offset >= 0) {
                this.state.offset = saved.offset;
                this.model.config.offset = saved.offset;
            }
        }
        const display = this;
        let alive = true;
        onWillDestroy(() => { alive = false; });
        // Wait for the native session owner before the first page/counts.
        // Reuse the same initial login request when native onWillStart calls it.
        const getEmployees = this.useEmployee.getConnectedEmployees;
        const employeeReady = getEmployees(true);
        // useModel and the native group initialization run concurrently in
        // onWillStart. Resolve the cached group check before choosing WO paging.
        const routingReady = this.userService.hasGroup("mrp.group_mrp_routings");
        this.useEmployee.getConnectedEmployees = (login = false) => login
            ? employeeReady : employeeReady.then(() => getEmployees());
        patch(this.model, {
            async _loadData(config) {
                if (config.isRoot && !config.isMonoRecord && !config.resIds && !config.groupBy?.length
                    && display.group_mrp_routings !== false) {
                    await employeeReady;
                    if (!await routingReady) {
                        return super._loadData(config);
                    }
                    // During useModel.onWillUpdateProps, props still describe
                    // the old search; config already contains the next domain.
                    const scope = getShopFloorScope(display, config.domain);
                    const data = await loadShopFloorData(this, config, scope, (c) => super._loadData(c));
                    // A view switch can happen during RPC. Model.load has KeepLast,
                    // root.load uses the native mutex; neither applies stale page
                    // metadata to a different scope in the rendering getter.
                    return data;
                }
                return super._loadData(config);
            },
        });
        this.reloadShopFloorPage = createShopFloorReloader(this, () => alive);
        const nativeReload = this.env.reload;
        useSubEnv({
            reload: async (record = false) => {
                if (record && alive) {
                    // A single page load already refreshes the complete MO graph
                    // and counters. A preceding parent load doubled the work.
                    await this.reloadShopFloorPage();
                } else {
                    await nativeReload(record);
                }
            },
        });
        useEffect(() => {
            const root = this.model.root;
            if (!root || root.config.groupBy?.length || this.group_mrp_routings === false) {
                return;
            }
            if (root.config.qualityShopFloorPage?.key !== this.shopFloorScope.key) {
                this.state.offset = 0;
                this.state.qualityLoadError = false;
                this.invalidateRecordIdsCache();
                this.reloadShopFloorPage().catch(() => {
                    if (alive) {
                        this.state.qualityLoadError = true;
                        this.notification.add(_t("Не вдалося оновити операції. Натисніть «Оновити», щоб повторити."), { type: "danger" });
                    }
                });
            } else {
                this.state.qualityLoadError = false;
            }
        }, () => [this.shopFloorScope.key, this.model.root?.config.qualityShopFloorPage?.key]);
        useEffect(() => {
            if (this.model.root && !this.qualityPageLoading) {
                this.state.offset = this.model.root.offset;
                saveShopFloorState(this);
            }
        }, () => [this.shopFloorScope.key, this.model.root?.config.qualityShopFloorPage?.key,
            this.model.root?.offset, this.model.root?.limit,
            JSON.stringify(this.env.searchModel.exportState())]);
    },

    get shopFloorScope() {
        return getShopFloorScope(this);
    },

    get qualityPageLoading() {
        return this.group_mrp_routings !== false && !this.state.qualityLoadError && !this.model.root?.config.groupBy?.length
            && this.model.root?.config.qualityShopFloorPage?.key !== this.shopFloorScope.key;
    },

    get qualityShopFloorCounts() {
        if (this.group_mrp_routings === false || this.model.root?.config.groupBy?.length) {
            return undefined;
        }
        const page = this.model.root?.config.qualityShopFloorPage;
        return page?.key === this.shopFloorScope.key ? page.counts
            : this.state.qualityLoadError ? { error: true } : { pending: true };
    },

    get filteredWorkorders() {
        const states = this.shopFloorScope.states;
        const workorders = this.workorders.filter((wo) => !states.length
            || states.includes(wo.data.vataga_dispatch_state || wo.data.state));
        const page = this.model.root?.config.qualityShopFloorPage;
        if (!page || this.model.root.config.groupBy?.length) {
            return workorders;
        }
        if (page.key !== this.shopFloorScope.key) {
            return [];
        }
        if (page.ids === null) {
            return workorders;
        }
        const byId = new Map(workorders.map((record) => [record.resId, record]));
        return page.ids.map((id) => byId.get(id)).filter(Boolean);
    },

    get productions() {
        const page = this.model.root?.config.qualityShopFloorPage;
        return page && page.key !== this.shopFloorScope.key ? [] : super.productions;
    },

    get relevantRecords() {
        // Native onWillRender can cache an empty selection while a new search
        // root and its scope metadata are being committed. Resolve with the
        // same native selector at read time; never duplicate its filter rules.
        const page = this.model.root?.config.qualityShopFloorPage;
        const scope = this.shopFloorScope;
        const stable = page?.key === scope.key && Array.isArray(page.ids);
        const orderKey = scope.orderKey || scope.key;
        if (stable && this.qualityCardOrder?.key === orderKey) {
            this.recordCacheIds = this.qualityCardOrder.ids.filter((id) => page.ids.includes(id));
        }
        const records = this.defineRelevantRecords();
        // Use the production's standard priority, retaining native/cached order
        // within each priority. Timer changes alone must not reshuffle cards.
        const priorities = new Map((this.model.root.records || []).flatMap((production) =>
            (production.data.workorder_ids?.records || []).map((wo) => [wo.resId, Number(production.data.priority) || 0])));
        records.sort((a, b) => (priorities.get(b.resId) || 0) - (priorities.get(a.resId) || 0));
        this.recordCacheIds = records.map(({ resId }) => resId);
        if (stable) {
            this.qualityCardOrder = { key: orderKey, ids: records.map(({ resId }) => resId) };
        }
        return records;
    },
});

// The native menu relies on an action-close callback after unblock(). The
// method returns True, not a window action, and the card may retain its old
// working_state. Refresh explicitly after the standard server operation.
patch(MrpMenuDialog.prototype, {
    moveToWorkcenter() {
        this.dialogService.add(MrpWorkcenterDialog, {
            title: _t("Select a new work center"),
            radioMode: true,
            workcenters: this.props.params.workcenters.filter((wc) => wc[0] !== this.props.record.data.workcenter_id[0]),
            confirm: async (workcenters) => {
                const center = workcenters[0];
                await this.props.record.update({ workcenter_id: [center.id, center.display_name] }, { save: true });
                this.props.removeFromCache(this.props.record.resId);
                await this.props.reload(this.props.record);
                this.props.close();
            },
        });
    },
    unblock() {
        if (!this.qualityUnblocking) {
            this.qualityUnblocking = (async () => {
                await this.orm.call("mrp.workcenter", "unblock",
                    [[this.props.record.data.workcenter_id[0]]]);
                await this.props.reload(this.props.record);
                this.props.close();
            })().finally(() => { this.qualityUnblocking = null; });
        }
        return this.qualityUnblocking;
    },
});
