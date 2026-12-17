/** @odoo-module **/
import { Component, useState, useEffect, useRef } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { View } from "@web/views/view";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { ControlPanelButtons } from "@mrp_workorder/mrp_display/control_panel";
import { MrpDisplaySearchModel } from "@mrp_workorder/mrp_display/search_model";
import { MrpDisplayRecord } from "@mrp_workorder/mrp_display/mrp_display_record";

export class OrderComponentsDialog extends Component {
    static template = "mrp_vataga.OrderComponentsDialog";
    static components = { Dialog, View };
    static props = { close: Function, action: Object };
    get viewProps() {
        return { resModel: "stock.move", type: "list", viewId: this.props.action.views[0][0],
            domain: this.props.action.domain, context: this.props.action.context,
            editable: false, selectRecord: () => {}, noBreadcrumbs: true,
            showButtons: false, display: { controlPanel: false } };
    }
}

export class WorkcenterOperatorDialog extends Component {
    static template = "mrp_vataga.WorkcenterOperatorDialog";
    static components = { Dialog, AutoComplete };
    static props = { close: Function, workcenterId: Number, onSelect: Function };
    setup() {
        this.orm = useService("orm");
        this.state = useState({ message: "", query: "", busy: false });
        this.sources = [{ options: this.load.bind(this) }];
        this.sequence = 0;
    }
    async load(query) {
        const sequence = ++this.sequence;
        const result = await this.orm.call("mrp.workcenter", "get_shop_floor_operators", [this.props.workcenterId, query]);
        if (sequence !== this.sequence) return [];
        this.state.message = result.message;
        return result.employees.map((employee) => ({ id: employee.id, label: employee.name, employee }));
    }
    async select(option) {
        if (this.state.busy) return;
        this.state.busy = true;
        try {
            await this.props.onSelect(option.employee);
            this.props.close();
        } finally { this.state.busy = false; }
    }
}

patch(MrpDisplayAction.prototype, {
    get fieldsStructure() {
        const fields = super.fieldsStructure;
        fields["mrp.workorder"].push("vataga_dispatch_state", "vataga_dispatch_detail");
        return fields;
    },
});
patch(MrpDisplay.prototype, {
    setup() {
        super.setup();
        // Replace the exposed callback, preserving native login/PIN handling
        // and all connected employees and their timers across center switches.
        this.useEmployee.popupAddEmployee = () => this.openWorkcenterOperators();
    },
    selectWorkcenter(...args) {
        // Native selection awaits validation and employee-session refresh
        // before changing activeWorkcenter. A fast Add/scan must not capture
        // the previous center while that native operation is still pending.
        const selection = Promise.resolve(super.selectWorkcenter(...args));
        this.vatagaWorkcenterSelection = selection;
        return selection.finally(() => {
            if (this.vatagaWorkcenterSelection === selection) this.vatagaWorkcenterSelection = null;
        });
    },
    async openWorkcenterOperators() {
        await this.vatagaWorkcenterSelection;
        const workcenterId = Number(this.state.activeWorkcenter);
        if (workcenterId <= 0) {
            this.notification.add(_t("Спочатку виберіть конкретний робочий центр."), { type: "warning" });
            return;
        }
        this.dialogService.add(WorkcenterOperatorDialog, {
            workcenterId,
            onSelect: async (employee) => {
                await this.selectWorkcenterOperator(employee);
                this.invalidateRecordIdsCache();
            },
        });
    },
    async selectWorkcenterOperator(employee) {
        const all = this.useEmployee.employees.all;
        if (!all.some((row) => row.id === employee.id)) all.push(employee);
        const connected = this.useEmployee.employees.connected.some((row) => row.id === employee.id);
        if (connected) await this.useEmployee.setSessionOwner(employee.id);
        else await this.useEmployee.selectEmployee(employee.id);
    },
    async _onBarcodeScanned(barcode) {
        if (barcode.startsWith("O-BTN.") || barcode.startsWith("O-CMD.")
            || this.productions.some((mo) => mo.data.name === barcode)
            || this.relevantRecords.some((wo) => wo.resModel === "mrp.workorder" && wo.data.barcode === barcode)) {
            return super._onBarcodeScanned(barcode);
        }
        await this.vatagaWorkcenterSelection;
        const center = Number(this.state.activeWorkcenter);
        if (center <= 0) return;
        const employeeId = await this.orm.call("mrp.workcenter", "get_employee_barcode", [center, barcode]);
        const result = employeeId && await this.orm.call("mrp.workcenter", "get_shop_floor_operators", [center, "", employeeId]);
        const employee = result?.employees?.[0];
        if (!employee) {
            this.notification.add(_t("Цей працівник не входить до дозволених операторів центру."), { type: "warning" });
            return;
        }
        return this.selectWorkcenterOperator(employee);
    },
});
patch(MrpDisplayRecord.prototype, {
    async openOrderComponents() {
        const action = await this.model.orm.call("mrp.workorder", "action_shop_floor_components", [[this.props.record.resId]]);
        this.dialog.add(OrderComponentsDialog, { action });
    },
});

// Presentation only: readiness and all start/registration guards stay on the server.
export function dispatchCaption(state) {
    return {ready: _t("Готова до роботи"), progress: _t("У роботі"),
        pending: _t("Очікує попередньої операції"), waiting: _t("Недостатньо компонентів"),
        done: _t("Завершена"), cancel: _t("Скасована")}[state] || "";
}
patch(MrpDisplayRecord.prototype, {
    get vatagaReadinessCaption() { return dispatchCaption(this.props.record.data.vataga_dispatch_state); },
});
patch(ControlPanelButtons.prototype, {
    setup() {
        super.setup();
        const centers = useRef("vatagaCenters");
        useEffect(() => {
            const root = centers.el;
            const reveal = () => {
                const selected = root?.querySelector("button.active");
                if (!selected) return;
                const container = root.getBoundingClientRect();
                const item = selected.getBoundingClientRect();
                if (item.left < container.left) root.scrollLeft += item.left - container.left;
                else if (item.right > container.right - 42) root.scrollLeft += item.right - container.right + 42;
            };
            reveal();
            const observer = new ResizeObserver(reveal);
            if (root) observer.observe(root);
            return () => observer.disconnect();
        }, () => [this.props.activeWorkcenter, this.props.workcenters.length]);
    },
    get workcenterButtons() {
        return super.workcenterButtons.map(([id, item]) => [id, {...item,
            name: id === "0" ? _t("Усі замовлення") : id === "-1" ? _t("Мої операції") : item.name}]);
    },
});
patch(MrpDisplaySearchModel.prototype, {
    setup() {
        super.setup(...arguments);
        for (const filter of this.state.workorderFilters) filter.string = dispatchCaption(filter.name);
    },
    _importState() {
        const result = super._importState(...arguments);
        // Saved native search state includes captions as well as domains.
        // Refresh only known captions; retain every query/domain/assignment.
        const labels = {todo: _t("Незавершені замовлення"), filter_done: _t("Виконані замовлення"),
            filter_ready: _t("Забезпечені замовлення")};
        for (const item of Object.values(this.searchItems || {})) {
            if (labels[item.name]) item.description = labels[item.name];
        }
        return result;
    },
    _getFacets() {
        return super._getFacets().map(facet => facet.groupId === 0 && facet.separator === "or"
            ? {...facet, separator: _t("або")} : facet);
    },
});
