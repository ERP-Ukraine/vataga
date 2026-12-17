/** @odoo-module **/

import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { MrpDisplaySearchModel } from "@mrp_workorder/mrp_display/search_model";
import { browser } from "@web/core/browser/browser";
import { patch } from "@web/core/utils/patch";
import { Domain } from "@web/core/domain";

export function completedShopFloorDomain(globalDomain, requestedDomain) {
    const requestsDone = requestedDomain.some((term) => Array.isArray(term) && term[0] === 'state'
        && (term[1] === '=' && term[2] === 'done'
            || term[1] === 'in' && Array.isArray(term[2]) && term[2].includes('done')));
    if (!requestsDone) {
        return globalDomain;
    }
    // Native Shop Floor hard-codes open MO states, contradicting its own
    // Completed filter. Extend ONLY that guard after an explicit user filter;
    // all requested domains, other restrictions and default rules stay intact.
    return globalDomain.map((term) => Array.isArray(term) && term[0] === 'state' && term[1] === 'in'
        && Array.isArray(term[2]) && term[2].length === 3
        && ['confirmed', 'progress', 'to_close'].every((state) => term[2].includes(state))
        ? ['state', 'in', [...term[2], 'done']] : term);
}

export function shopFloorStorageKey(env, context = {}) {
    const companies = env.services.company?.activeCompanyIds || [];
    // A forced center is the default for a NEW entry, not for every breadcrumb
    // return. Keep its saved selection/search separate from the general app
    // and from other workorder/dashboard entries.
    const entry = context.workcenter_id
        ? `.entry_${JSON.stringify([context.workcenter_id, context.active_model || "", context.active_id || false])}` : "";
    return `${env.localStorageName}.quality_shop_floor.v1.companies_${companies.join("-")}${entry}`;
}

export function readShopFloorState(env, context = {}) {
    try {
        const value = JSON.parse(browser.sessionStorage.getItem(shopFloorStorageKey(env, context)));
        if (value?.version !== 1 || !Number.isInteger(value.workcenter)
            || !Array.isArray(value.states) || typeof value.searchModel !== "string") {
            return null;
        }
        const search = JSON.parse(value.searchModel);
        return search && typeof search === "object" && Array.isArray(search.query) ? value : null;
    } catch {
        return null;
    }
}

export function saveShopFloorState(display) {
    try {
        browser.sessionStorage.setItem(shopFloorStorageKey(display.env, display.props.context), JSON.stringify({
            version: 1,
            workcenter: display.state.activeWorkcenter,
            offset: display.model.root.offset,
            limit: display.model.root.limit,
            states: display.env.searchModel.state.workorderFilters
                .filter((filter) => filter.isActive).map((filter) => filter.name),
            // Reuse WithSearch's own state format; do not rebuild search domains.
            searchModel: JSON.stringify(display.env.searchModel.exportState()),
        }));
    } catch {
        // Storage can be unavailable on a shared/private tablet. The live view
        // and server-side employee session must continue to work normally.
    }
}

patch(MrpDisplayAction.prototype, {
    get qualityWithSearchProps() {
        const props = this.withSearchProps;
        const saved = readShopFloorState(this.env, this.props.action.context);
        if (!saved) {
            return props;
        }
        return {
            ...props,
            globalState: props.globalState || { searchModel: saved.searchModel },
            searchModelArgs: { ...props.searchModelArgs, qualitySavedStates: saved.states },
        };
    },
});

patch(MrpDisplaySearchModel.prototype, {
    _getDomain(params = {}) {
        const requested = super._getDomain({ ...params, withGlobal: false, raw: true });
        if (params.withGlobal === false) {
            return params.raw ? requested : requested.toList(this.domainEvalContext);
        }
        const global = completedShopFloorDomain(new Domain(this.globalDomain).toList(this.domainEvalContext),
            requested.toList(this.domainEvalContext));
        const domain = Domain.and([global, requested]);
        return params.raw ? domain : domain.toList(this.domainEvalContext);
    },
    setup(services, args) {
        super.setup(...arguments);
        if (Array.isArray(args?.qualitySavedStates)) {
            for (const filter of this.state.workorderFilters) {
                filter.isActive = args.qualitySavedStates.includes(filter.name);
            }
        }
    },
});
