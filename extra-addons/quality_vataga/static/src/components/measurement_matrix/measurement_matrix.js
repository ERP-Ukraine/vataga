/** @odoo-module **/

import {
    Component,
    onWillDestroy,
    useState,
} from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { useRecordObserver } from "@web/model/relational_model/utils";

export class QualityMeasurementMatrix extends Component {
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.loadRequestId = 0;
        this.editRevision = 0;
        this.pendingSave = null;
        this.destroyed = false;
        this.state = useState({
            loading: true,
            saving: false,
            finishing: false,
            drafts: {},
            saveError: false,
            sampleCount: 1,
            addingSamples: false,
            removingSamples: false,
            data: {
                columns: [],
                samples: [],
                editable: false,
                has_failure: false,
                is_complete: false,
                equipment_complete: false,
            },
        });
        onWillDestroy(() => { this.destroyed = true; });
        // Native FormController saves before object buttons and before leaving.
        // Join the same local-change barrier as standard Odoo input fields.
        useBus(this.props.record.model.bus, "NEED_LOCAL_CHANGES", (ev) => {
            ev.detail.proms.push(this.flushChanges());
        });
        // The normal form reloads its computed JSON field after closing a
        // scanner or completing QC, including when resId did not change.
        useRecordObserver((record) => this.load(
            record.data[this.props.name]?.quality_check_id || record.resId
        ));
    }

    get checkId() {
        return Number(this.props.record.resId) || false;
    }

    get isEditable() {
        return this.props.record.data.quality_state === "none" && this.state.data.editable;
    }

    async load(checkId = this.checkId) {
        const requestId = ++this.loadRequestId;
        const revision = this.editRevision;
        if (!checkId) {
            this.state.loading = false;
            return;
        }
        this.state.loading = !this.state.data.samples?.length;
        try {
            const data = await this.orm.call(
                "quality.check",
                "get_measurement_matrix_data",
                [[checkId]]
            );
            if (requestId === this.loadRequestId && revision === this.editRevision
                && !this.state.saving && !Object.keys(this.state.drafts || {}).length) {
                this.state.data = data;
            }
        } finally {
            if (requestId === this.loadRequestId) {
                this.state.loading = false;
            }
        }
    }

    onSampleCountInput(ev) {
        this.state.sampleCount = ev.target.value;
    }

    async addSamples() {
        if (
            !this.checkId ||
            !this.isEditable ||
            this.state.addingSamples ||
            this.state.removingSamples ||
            this.state.saving || Object.keys(this.state.drafts).length
        ) {
            return;
        }
        const count = Number(this.state.sampleCount);
        if (!Number.isInteger(count) || count < 1) {
            this.notification.add(
                "Кількість зразків повинна бути цілим числом " +
                    "більшим за нуль.",
                { type: "warning" }
            );
            return;
        }

        this.state.addingSamples = true;
        try {
            this.state.data = await this.orm.call(
                "quality.check",
                "add_measurement_samples",
                [[this.checkId], count]
            );
            this.state.sampleCount = 1;
        } finally {
            this.state.addingSamples = false;
        }
    }

    async removeSamples() {
        if (
            !this.checkId ||
            !this.isEditable ||
            this.state.addingSamples ||
            this.state.removingSamples ||
            this.state.saving || Object.keys(this.state.drafts).length
        ) {
            return;
        }
        const count = Number(this.state.sampleCount);
        if (!Number.isInteger(count) || count < 1) {
            this.notification.add(
                "Кількість зразків повинна бути цілим числом " +
                    "більшим за нуль.",
                { type: "warning" }
            );
            return;
        }
        if (count > this.state.data.samples.length) {
            this.notification.add(
                "Неможливо прибрати більше зразків, ніж зараз є у матриці.",
                { type: "warning" }
            );
            return;
        }

        this.state.removingSamples = true;
        try {
            this.state.data = await this.orm.call(
                "quality.check",
                "remove_measurement_samples",
                [[this.checkId], count]
            );
            this.state.sampleCount = 1;
        } finally {
            this.state.removingSamples = false;
        }
    }

    async updateVisualResult(sampleId, ev) {
        await this.applyServerUpdate(
            "update_measurement_visual_result",
            [sampleId, ev.target.value || false]
        );
    }

    async updateNumericValue(cell, ev) {
        this.rememberValue(cell, "numeric_input", ev);
        await this.drainChanges();
    }

    async updateBooleanValue(cell, ev) {
        await this.applyServerUpdate("update_measurement_value", [
            cell.id,
            { boolean_value: ev.target.value || false },
        ]);
    }

    async updateStringValue(cell, ev) {
        this.rememberValue(cell, "string_value", ev);
        await this.drainChanges();
    }

    async updateManualResult(cell, ev) {
        await this.applyServerUpdate("update_measurement_value", [
            cell.id,
            {
                string_value: this.cellValue(cell, "string_value") || "",
                manual_result: ev.target.value || false,
            },
        ]);
    }

    cellValue(cell, field) {
        const draft = this.state.drafts[`value:${cell.id}`];
        return draft && Object.hasOwn(draft.args[1], field) ? draft.args[1][field] : cell[field];
    }

    visualValue(sample) {
        const draft = this.state.drafts[`visual:${sample.id}`];
        return draft ? draft.args[1] : sample.visual_result;
    }

    rememberValue(cell, field, ev) {
        if (!this.checkId || !this.isEditable) {
            return;
        }
        const values = { [field]: ev.target.value };
        if (field === "string_value") {
            values.manual_result = this.cellValue(cell, "manual_result") || false;
        }
        this.rememberChange("update_measurement_value", [cell.id, values]);
    }

    rememberChange(method, args) {
        const key = `${method === "update_measurement_value" ? "value" : "visual"}:${args[0]}`;
        this.state.drafts[key] = { method, args, revision: ++this.editRevision };
        this.props.record.model?.bus?.trigger("FIELD_IS_DIRTY", true);
    }

    async applyServerUpdate(method, args) {
        if (!this.checkId || !this.isEditable) {
            return;
        }
        this.rememberChange(method, args);
        return this.drainChanges();
    }

    drainChanges() {
        if (this.pendingSave) {
            return this.pendingSave;
        }
        this.pendingSave = this.saveChanges().finally(() => {
            this.pendingSave = null;
            if (!this.destroyed && !this.state.saveError && Object.keys(this.state.drafts).length) {
                return this.drainChanges();
            }
        });
        return this.pendingSave;
    }

    async saveChanges() {
        const record = this.props.record;
        const checkId = this.checkId;
        ++this.loadRequestId; // An older read must never erase a newer edit.
        this.state.saving = true;
        this.state.saveError = false;
        try {
            while (!this.destroyed && Object.keys(this.state.drafts).length) {
                if (record !== this.props.record || checkId !== this.checkId || !this.isEditable) {
                    throw new Error("Перевірку вже змінено або завершено.");
                }
                const [key, draft] = Object.entries(this.state.drafts)[0];
                const data = await this.orm.call("quality.check", draft.method, [[checkId], ...draft.args]);
                if (record === this.props.record && !this.destroyed) {
                    this.state.data = data;
                    if (this.state.drafts[key]?.revision === draft.revision) {
                        delete this.state.drafts[key];
                    }
                }
            }
            this.props.record.model?.bus?.trigger("FIELD_IS_DIRTY", false);
            return true;
        } catch (error) {
            // Retain every unsaved draft and block native completion until retry.
            this.state.saveError = "Не вдалося зберегти показники. Введені значення залишено у формі. Повторіть збереження; перевірку ще не можна завершити.";
            const reason = error?.data?.message || error?.message;
            if (reason) this.state.saveError += " Причина: " + reason;
            this.notification.add(this.state.saveError, { type: "danger" });
            return false;
        } finally {
            this.state.saving = false;
        }
    }

    async flushChanges() {
        if (!Object.keys(this.state.drafts).length && !this.pendingSave) {
            return;
        }
        if (!await this.drainChanges()) {
            throw new Error(this.state.saveError);
        }
    }

    retryChanges() {
        return this.drainChanges();
    }

    async completeControl() {
        if (this.state.finishing) {
            return;
        }
        this.state.finishing = true;
        try {
            await this.flushChanges();
            if (!await this.props.record.save()) {
                return;
            }
            const action = await this.orm.call("quality.check", "action_complete_measurement_matrix", [[this.checkId]]);
            if (!this.destroyed) {
                await this.props.record.load();
                if (action && typeof action === "object" && action.type) {
                    await this.action.doAction(action);
                }
            }
        } finally {
            if (!this.destroyed) {
                this.state.finishing = false;
            }
        }
    }

    cellClass(cell) {
        return [
            "o_quality_measurement_cell",
            `o_quality_measurement_${cell.result || "pending"}`,
        ].join(" ");
    }

    resultClass(result) {
        return [
            "o_quality_measurement_result",
            `o_quality_measurement_${result || "pending"}`,
        ].join(" ");
    }

    resultLabel(result) {
        if (result === "pass") {
            return "PASS";
        }
        if (result === "fail") {
            return "FAIL";
        }
        return "НЕ ЗАПОВНЕНО";
    }
}

QualityMeasurementMatrix.template =
    "quality_vataga.QualityMeasurementMatrix";
QualityMeasurementMatrix.props = {
    ...standardFieldProps,
};

registry.category("fields").add("quality_measurement_matrix", {
    component: QualityMeasurementMatrix,
    supportedTypes: ["json"],
    fieldDependencies: [{ name: "quality_state", type: "selection" }],
});
