/** @odoo-module **/

import { Component, useState, onWillStart, onWillUpdateProps, onWillDestroy } from "@odoo/owl";
import { MrpTimer } from "@mrp/widgets/timer";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { MrpDisplayRecord } from "@mrp_workorder/mrp_display/mrp_display_record";
import { MrpRegisterProductionDialog } from "@mrp_workorder/mrp_display/dialog/mrp_register_production_dialog";

export function employeeCounter(progress, employeeId) {
    return progress?.rows?.find((row) => row.id === employeeId)
        || { id: employeeId, quantity: 0, minutes: 0, running: false };
}

// The native timer starts two self-rescheduling timeouts but retains only one
// handle. Use one elapsed-time clock, stop it on pause/destroy, and resync from
// the native productivity journal on every server snapshot.
patch(MrpTimer.prototype, {
    setup() {
        this.state = useState({ duration: this.props.value });
        this.ongoing = this.props.ongoing;
        this.lastDateTime = Date.now();
        const sync = (props) => {
            clearTimeout(this.timer);
            this.state.duration = props.value;
            this.ongoing = props.ongoing;
            this.lastDateTime = Date.now();
            if (this.ongoing) this._runTimer();
        };
        onWillStart(() => sync(this.props));
        onWillUpdateProps(sync);
        onWillDestroy(() => { this.ongoing = false; clearTimeout(this.timer); });
    },
    _runTimer() {
        clearTimeout(this.timer);
        this.timer = setTimeout(() => {
            if (!this.ongoing) return;
            const now = Date.now();
            this.state.duration += Math.max(0, now - this.lastDateTime) / 60000;
            this.lastDateTime = now;
            this._runTimer();
        }, 1000);
    },
});

export class EmployeeRegistrationDialog extends MrpRegisterProductionDialog {
    static template = "mrp_vataga.EmployeeRegistrationDialog";
    static props = { ...MrpRegisterProductionDialog.props,
        workorder: { type: Object, optional: true }, employee: { type: Object, optional: true },
        requiresLot: { type: Boolean, optional: true } };
    setup() {
        super.setup();
        const own = employeeCounter(this.props.workorder?.data.vataga_employee_progress, this.props.employee?.id);
        this.previousQuantity = own.quantity;
        this.employeeState = useState({ quantity: String(own.quantity), error: "" });
    }
    get employeeTotal() {
        const total = this.props.workorder?.data.vataga_employee_progress?.total || 0;
        return total - this.previousQuantity + (Number(this.employeeState.quantity.replace(",", ".")) || 0);
    }
    async doActionAndClose(action, saveModel = true, reloadChecks = false) {
        if (!this.props.workorder || !saveModel) return super.doActionAndClose(action, saveModel, reloadChecks);
        if (this.state.disabled) return;
        const text = this.employeeState.quantity.trim().replace(",", ".");
        const quantity = Number(text);
        if (!text || !Number.isFinite(quantity) || quantity < 0) {
            this.employeeState.error = _t("Вкажіть невід’ємну кількість.");
            return;
        }
        this.state.disabled = true;
        try {
            // Never save the old relational MO graph: a native split can have
            // replaced its stock moves while this dialog was open.
            await this.props.record.model.orm.call("mrp.workorder", "register_employee_production", [
                [this.props.workorder.resId], this.props.employee.id, quantity,
                this.previousQuantity, this.props.record.data.lot_producing_id?.[0] || false,
            ]);
            await this.props.reload(this.props.record);
            this.props.close();
        } finally {
            this.state.disabled = false;
        }
    }
}

export class EmployeeProgress extends Component {
    static template = "mrp_vataga.EmployeeProgress";
    static components = { MrpTimer };
    static props = { record: Object, sessionOwner: Object };
    get progress() { return this.props.record.data.vataga_employee_progress || { rows: [], total: 0 }; }
    get rows() { return this.progress.rows || []; }
    get employee() { return this.props.sessionOwner; }
    get ownRow() { return employeeCounter(this.progress, this.employee.id); }
    formatQuantity(value) { return String(Number((value || 0).toFixed(4))).replace(".", ","); }
}

MrpDisplayRecord.components = { ...MrpDisplayRecord.components, EmployeeProgress };
patch(MrpDisplayAction.prototype, {
    get fieldsStructure() {
        const structure = super.fieldsStructure;
        structure["mrp.workorder"].push("vataga_employee_progress");
        return structure;
    },
});
patch(MrpDisplayRecord.prototype, {
    registerProduction() {
        if (this.resModel !== "mrp.workorder" || this.props.production.data.product_tracking === "serial") {
            return super.registerProduction();
        }
        if (!this.props.sessionOwner.id || this.employeeRegistrationOpen) return;
        this.employeeRegistrationOpen = true;
        this.dialog.add(EmployeeRegistrationDialog, {
            body: "", title: _t("Register Production: %s", this.props.production.data.product_id[1]),
            record: this.props.production, reload: this.env.reload.bind(this),
            qtyToProduce: this.record.qty_remaining, workorder: this.props.record,
            employee: this.props.sessionOwner,
            requiresLot: this.record.is_last_unfinished_wo || this.props.record.data.is_last_unfinished_wo
                || (this.props.record.data.check_ids?.records || []).some((check) =>
                    check.data.measurement_matrix_required && check.data.x_control_stage === "in_process"),
        }, { onClose: () => { this.employeeRegistrationOpen = false; } });
    },
    quickRegisterProduction() {
        return this.resModel === "mrp.workorder" ? this.registerProduction() : super.quickRegisterProduction();
    },
    generateSerialNumber() {
        if (this.resModel === "mrp.workorder" && this.props.production.data.product_tracking === "lot") {
            return this.registerProduction();
        }
        return super.generateSerialNumber();
    },
    async workorderValidation(skipRemoveFromStack = false) {
        const { resId, resModel } = this.props.record;
        const context = { no_start_next: true, mrp_display: true };
        if (this.validatingEmployee) context.employee_id = this.validatingEmployee;
        await this.model.orm.call(resModel, "do_finish", [resId], { context });
        if (!skipRemoveFromStack) await this.props.removeFromValidationStack(this.props.record);
        await this.env.reload(this.props.production);
        this.state.validated = true;
    },
    async onClickCloseProduction() {
        await this.props.removeFromValidationStack(this.props.record);
        await this.workorderValidation(true);
        const params = {};
        let method = "pre_button_mark_done";
        if (this.trackingMode === "mass_produce") {
            method = "action_serial_mass_produce_wizard";
            params.mark_as_done = true;
        }
        const action = await this.model.orm.call("mrp.production", method, [this.props.production.resId], params);
        if (action && typeof action === "object") {
            action.context.skip_redirection = true;
            return this._doAction(action);
        }
        await this.productionValidation();
        // Native code splices the old parent root by index after a reload;
        // index -1 can remove an unrelated order. Let the server page own it.
        await this.env.reload(this.props.production);
    },
});
