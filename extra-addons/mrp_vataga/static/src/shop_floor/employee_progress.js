/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { MrpTimer } from "@mrp/widgets/timer";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { MrpDisplayRecord } from "@mrp_workorder/mrp_display/mrp_display_record";

export function employeeCounter(progress, employeeId) {
    return progress?.rows?.find((row) => row.id === employeeId)
        || { id: employeeId, quantity: 0, minutes: 0, running: false };
}

class EmployeeOutputDialog extends Component {
    static template = "mrp_vataga.EmployeeOutputDialog";
    static components = { Dialog };
    static props = { close: Function, record: Object, employee: Object, quantity: Number };
    setup() {
        this.state = useState({ quantity: String(this.props.quantity), saving: false, error: "" });
    }
    async save() {
        if (this.state.saving) return;
        const text = this.state.quantity.trim().replace(",", ".");
        const quantity = Number(text);
        if (!text || !Number.isFinite(quantity) || quantity < 0) {
            this.state.error = _t("Вкажіть невід’ємну кількість.");
            return;
        }
        this.state.saving = true;
        try {
            const record = this.props.record;
            await record.model.orm.call("mrp.workorder", "set_employee_output", [
                [record.resId], this.props.employee.id, quantity, this.props.quantity,
            ]);
            // Keep this card and the selected center; quantity does not change the queue.
            await record.load();
            record.model.notify();
            this.props.close();
        } finally {
            this.state.saving = false;
        }
    }
}

export class EmployeeProgress extends Component {
    static template = "mrp_vataga.EmployeeProgress";
    static components = { MrpTimer };
    static props = { record: Object, sessionOwner: Object, dialog: Object };
    get progress() { return this.props.record.data.vataga_employee_progress || { rows: [], total: 0 }; }
    get rows() { return this.progress.rows || []; }
    get employee() { return this.props.sessionOwner; }
    get ownRow() { return employeeCounter(this.progress, this.employee.id); }
    get ownQuantity() { return this.ownRow?.quantity || 0; }
    get canEdit() { return this.employee.id && ["ready", "progress"].includes(this.props.record.data.state); }
    formatQuantity(value) { return String(Number((value || 0).toFixed(4))).replace(".", ","); }
    edit() {
        this.props.dialog.add(EmployeeOutputDialog, {
            record: this.props.record, employee: this.employee, quantity: this.ownQuantity,
        });
    }
}

MrpDisplayRecord.components = { ...MrpDisplayRecord.components, EmployeeProgress };
patch(MrpDisplayAction.prototype, {
    get fieldsStructure() {
        const structure = super.fieldsStructure;
        structure["mrp.workorder"].push("vataga_employee_progress");
        return structure;
    },
});
