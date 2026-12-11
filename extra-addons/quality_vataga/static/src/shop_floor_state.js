/** @odoo-module **/

import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { MrpDisplaySearchModel } from "@mrp_workorder/mrp_display/search_model";
import { browser } from "@web/core/browser/browser";
import { patch } from "@web/core/utils/patch";

export function shopFloorStorageKey(env) {
    const companies = env.services.company?.activeCompanyIds || [];
    return `${env.localStorageName}.quality_shop_floor.v1.companies_${companies.join("-")}`;
}

export function readShopFloorState(env) {
    try {
        const value = JSON.parse(browser.sessionStorage.getItem(shopFloorStorageKey(env)));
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
        browser.sessionStorage.setItem(shopFloorStorageKey(display.env), JSON.stringify({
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
        if (this.props.action.context.workcenter_id) {
            return props;
        }
        const saved = readShopFloorState(this.env);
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
    setup(services, args) {
        super.setup(...arguments);
        if (Array.isArray(args?.qualitySavedStates)) {
            for (const filter of this.state.workorderFilters) {
                filter.isActive = args.qualitySavedStates.includes(filter.name);
            }
        }
    },
});
