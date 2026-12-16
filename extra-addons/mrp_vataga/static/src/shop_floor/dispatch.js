/** @odoo-module **/
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { View } from "@web/views/view";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { MrpDisplay } from "@mrp_workorder/mrp_display/mrp_display";
import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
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
        fields["mrp.workorder"].push("vataga_dispatch_state");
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
    openWorkcenterOperators() {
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
