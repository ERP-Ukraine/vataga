/** @odoo-module **/

import { MrpDisplayAction } from "@mrp_workorder/mrp_display/mrp_display_action";
import { MrpDisplayRecord } from "@mrp_workorder/mrp_display/mrp_display_record";
import { MrpMenuDialog } from "@mrp_workorder/mrp_display/dialog/mrp_menu_dialog";
import { MrpRegisterProductionDialog } from "@mrp_workorder/mrp_display/dialog/mrp_register_production_dialog";
import { EmployeeRegistrationDialog } from "@mrp_vataga/shop_floor/employee_progress";
import { browser } from "@web/core/browser/browser";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";

// Keep the open dialog's native Record alive: a page reload replaces its MO
// graph and leaves the lot widget pointing at the previous record. Preserve
// the operator's entered quantity while reloading this same record in place.
patch(MrpRegisterProductionDialog.prototype, {
    actionGenerateSerial() {
        if (!this.qualityGeneratingLot) {
            const record = this.props.record;
            const quantity = record.data.qty_producing;
            this.qualityGeneratingLot = (async () => {
                await record.model.orm.call(record.resModel, "action_generate_serial", [record.resId]);
                await record.load();
                if (record.data.qty_producing !== quantity) {
                    await record.update({ qty_producing: quantity });
                }
                record.model.notify();
            })().finally(() => { this.qualityGeneratingLot = null; });
        }
        return this.qualityGeneratingLot;
    },
});

export class QualityOutputRegistrationDialog extends EmployeeRegistrationDialog {
    static props = { ...EmployeeRegistrationDialog.props, onRegistered: Function };

    setup() {
        super.setup();
        this.qualityNotification = useService("notification");
    }

    async doActionAndClose(action, saveModel = true, reloadChecks = false) {
        if (saveModel && (!this.props.workorder || this.props.requiresLot !== false)
            && this.props.record.data.product_tracking === "lot"
            && !this.props.record.data.lot_producing_id) {
            this.state.disabled = false;
            this.qualityNotification.add("Вкажіть партію готового виробу перед підтвердженням виробництва.", { type: "warning" });
            return false;
        }
        const { onRegistered } = this.props;
        await super.doActionAndClose(action, saveModel, reloadChecks);
        if (saveModel) {
            await onRegistered();
        }
    }
}

patch(MrpDisplayAction.prototype, {
    get fieldsStructure() {
        const fields = super.fieldsStructure;
        return {
            ...fields,
            "mrp.production": [...fields["mrp.production"], "priority", "quality_shop_floor_registration_required",
                "quality_has_production_defect", "quality_shop_floor_can_print_labels", "quality_native_operations",
                "quality_native_can_scrap", "quality_native_can_unbuild", "quality_native_can_repair"],
            "quality.check": [...new Set([...fields["quality.check"], "workorder_id"]), "quality_quarantine_deferred", "measurement_matrix_required", "x_control_stage", "quality_shop_floor_label"],
        };
    },
});

patch(MrpDisplayRecord.prototype, {
    get displayDoneButton() {
        return !["done", "cancel"].includes(this.props.production?.data?.state) && super.displayDoneButton;
    },

    get displayCloseProductionButton() {
        return !["done", "cancel"].includes(this.props.production?.data?.state) && super.displayCloseProductionButton;
    },

    async openNativeDefectOperation(kind) {
        const methods = { scrap: 'action_open_defect_scrap', unbuild: 'action_open_defect_unbuild', repair: 'action_open_defect_repair' };
        if (!methods[kind] || this.qualityOpeningDefect) {
            return this.qualityOpeningDefect;
        }
        this.qualityOpeningDefect = (async () => {
            return this.env.services.action.doActionButton({
                type: 'object', resModel: 'mrp.production', resId: this.props.production.resId,
                name: methods[kind], context: this.env.services.user.context,
                onClose: () => this.env.reload(this.props.production),
            });
        })().finally(() => { this.qualityOpeningDefect = null; });
        return this.qualityOpeningDefect;
    },

    async openQualityDefectDocument() {
        if (this.qualityOpeningDefect) {
            return this.qualityOpeningDefect;
        }
        this.qualityOpeningDefect = (async () => {
            return this.env.services.action.doActionButton({
                type: 'object', resModel: 'mrp.production', resId: this.props.production.resId,
                name: 'action_open_native_quality_document', context: this.env.services.user.context,
                onClose: () => this.env.reload(this.props.production),
            });
        })().finally(() => { this.qualityOpeningDefect = null; });
        return this.qualityOpeningDefect;
    },

    async printQualityLabels() {
        const action = await this.model.orm.call("mrp.production", "action_print_quality_unit_labels", [[this.props.production.resId]]);
        if (action) {
            return this.model.action.doAction(action);
        }
    },

    get qualityMatrixChecks() {
        const checks = this.props.record.data.check_ids?.records || [];
        // Operation-bound checks belong to their own card. A final check
        // without an operation belongs to the MO, also visible on its last WO.
        const candidates = new Map(checks.map((check) => [check.resId, check]));
        if (this.resModel === "mrp.workorder" && this.record.is_last_unfinished_wo) {
            for (const check of this.props.production.data.check_ids?.records || []) {
                if (check.data.x_control_stage === "final" && !check.data.workorder_id) {
                    candidates.set(check.resId, check);
                }
            }
        }
        return [...candidates.values()].filter(({ data }) => data.measurement_matrix_required
            && ["in_process", "final"].includes(data.x_control_stage)
            && data.production_id?.[0] === this.props.production.resId);
    },

    registerQualityProduction(onRegistered = async () => {}) {
        if (this.qualityRegistrationDialogOpen) {
            return;
        }
        this.qualityRegistrationDialogOpen = true;
        const production = this.props.production;
        const nativeDialog = this.dialog;
        const onConfirmed = async () => {
            const current = this.env.model.root.records.find((r) => r.resId === production.resId);
            if (current && !current.data.quality_shop_floor_registration_required) {
                await onRegistered(current);
            }
        };
        // The native method prepares qty_producing (the actual input field).
        // qtyToProduce only controls the dialog's planned-quantity caption.
        // Decorate this card's dialog call without modifying the shared service.
        this.dialog = {
            ...nativeDialog,
            add: (Dialog, props, options = {}) => {
                if (Dialog !== MrpRegisterProductionDialog && Dialog !== EmployeeRegistrationDialog) {
                    return nativeDialog.add(Dialog, props, options);
                }
                return nativeDialog.add(QualityOutputRegistrationDialog,
                    { ...props, onRegistered: onConfirmed },
                    { ...options, onClose: (...args) => {
                        this.qualityRegistrationDialogOpen = false;
                        options.onClose?.(...args);
                    } });
            },
        };
        try {
            return this.registerProduction();
        } catch (error) {
            this.qualityRegistrationDialogOpen = false;
            throw error;
        } finally {
            this.dialog = nativeDialog;
        }
    },

    async openQualityMatrix(checkId) {
        const selected = this.qualityMatrixChecks.find((check) => check.resId === checkId);
        if (!selected) {
            return;
        }
        if (selected.data.x_control_stage === "in_process"
            && this.props.production.data.quality_shop_floor_registration_required) {
            // reload can replace the MO before Owl updates this card's props.
            // Continue with the confirmed record instead of requesting a second personal entry.
            return this.registerQualityProduction((current) => this._openRegisteredMatrix(checkId, current));
        }
        return this._openRegisteredMatrix(checkId, this.props.production);
    },

    async _openRegisteredMatrix(checkId, production) {
        if (this.qualityMatrixOpening) {
            return this.qualityMatrixOpening;
        }
        this.qualityMatrixOpening = (async () => {
            const action = await this.model.orm.call("quality.check", "action_open_shop_floor_matrix", [[checkId]]);
            return this.env.services.action.doAction(action, {
                onClose: () => this.env.reload(production),
            });
        })();
        try {
            return await this.qualityMatrixOpening;
        } finally {
            this.qualityMatrixOpening = null;
        }
    },

    generateSerialNumber() {
        if (this.props.production.data.quality_shop_floor_registration_required) {
            return this.registerProduction();
        }
        return super.generateSerialNumber();
    },

    async validate() {
        const production = this.props.production;
        if (this.resModel === "mrp.workorder" && this.record.is_last_unfinished_wo
            && production.data.quality_shop_floor_registration_required) {
            this.registerQualityProduction(async (currentProduction) => {
                await new Promise((resolve) => browser.requestAnimationFrame(resolve));
                const currentWorkorder = currentProduction.data.workorder_ids.records.find(
                    (record) => record.resId === this.props.record.resId
                );
                await currentWorkorder?.component?.validate();
            });
            return;
        }
        return super.validate();
    },

    get cssClass() {
        const cssClass = super.cssClass;
        if (this.resModel === "mrp.workorder" && this.record.is_last_unfinished_wo
            && this.state.underValidation && !this.state.validated) {
            // The native animation-end handler also validates the last work order.
            return `${cssClass} o_fadeout_animation`;
        }
        return cssClass;
    },

    onClickValidateButton() {
        if (!["done", "cancel"].includes(this.props.production?.data?.state) && !this.qualityWorkorderValidation) {
            return super.onClickValidateButton();
        }
    },

    onClickCloseProduction() {
        if (!["done", "cancel"].includes(this.props.production?.data?.state) && !this.qualityWorkorderValidation) {
            return super.onClickCloseProduction();
        }
    },

    async workorderValidation(skipRemoveFromStack = false) {
        if (this.qualityWorkorderValidation) {
            return this.qualityWorkorderValidation;
        }
        const validation = super.workorderValidation(skipRemoveFromStack);
        this.qualityWorkorderValidation = validation;
        try {
            return await validation;
        } catch (error) {
            if (this.state.underValidation) {
                this.state.underValidation = false;
                if (!skipRemoveFromStack) {
                    await this.props.removeFromValidationStack(this.props.record, false);
                }
            }
            throw error;
        } finally {
            this.qualityWorkorderValidation = null;
        }
    },

    _workorderDisplayDoneButton() {
        const checks = this.record.check_ids.records;
        if (!checks.some(({ data }) => data.quality_quarantine_deferred)) {
            return super._workorderDisplayDoneButton();
        }
        return ["pending", "waiting", "ready", "progress"].includes(this.record.state)
            && checks.every(({ data }) =>
                data.quality_quarantine_deferred || ["pass", "fail"].includes(data.quality_state)
            );
    },
});


patch(MrpMenuDialog.prototype, {
    get qualityCanScrap() {
        const record = this.props.record;
        const production = record.resModel === "mrp.production" ? record
            : record.model.root.records.find((row) => row.resId === record.data.production_id?.[0]);
        const data = production?.data;
        return !data?.quality_native_operations || Boolean(data.quality_native_can_scrap);
    },
});
