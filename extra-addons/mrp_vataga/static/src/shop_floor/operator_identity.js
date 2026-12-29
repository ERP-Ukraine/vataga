/** @odoo-module **/
import { Component, onMounted, onWillUnmount, useChildSubEnv, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { Dialog } from "@web/core/dialog/dialog";
import { useBus, useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { BarcodeScanner } from "@barcodes/components/barcode_scanner";
import { DialogWrapper } from "@mrp_workorder/components/dialog_wrapper";
import { PinPopup } from "@mrp_workorder/components/pin_popup";

const BADGE_CAMERA_KEY = "mrp_vataga.operator_badge.facingMode";
export class OperatorBarcodeScanner extends BarcodeScanner {
    static template = "mrp_vataga.OperatorBarcodeScanner";

    setup() {
        super.setup();
        this.camera = useState({ mode: "user" });
        try {
            if (browser.localStorage.getItem(BADGE_CAMERA_KEY) === "environment") {
                this.camera.mode = "environment";
            }
        } catch {
            // This browser may block site storage.
        }
    }

    get facingMode() {
        // Odoo passes a preference, not an exact constraint. A rear-only
        // device can supply its camera without a second permission request.
        return this.camera.mode;
    }

    selectCamera(mode) {
        this.camera.mode = mode;
        try {
            browser.localStorage.setItem(BADGE_CAMERA_KEY, mode);
        } catch {
            // Keep the selection usable for this dialog even if storage is full.
        }
    }
}

// Odoo 17 Dialog has no close prop. Both header and Escape go through
// dismiss(); keep the real dialogData/stack and guard only this local frame.
export class OperatorIdentityFrame extends Dialog {
    async dismiss() {
        if (this.env.operatorIdentityCanDismiss?.() === false) return;
        return super.dismiss();
    }
}

// Reuse native PIN entry and validation. Guard its keyboard cancel and its
// nested Dialog too, so Escape cannot close it during an in-flight login.
export class OperatorPinPopup extends PinPopup {
    static components = {...PinPopup.components, Dialog: OperatorIdentityFrame};
    static props = {...PinPopup.props, canDismiss: Function};
    setup() {
        super.setup();
        useChildSubEnv({operatorIdentityCanDismiss: () => this.canDismiss()});
    }
    canDismiss() { return !this.confirming && this.props.canDismiss(); }
    async cancel() { if (this.canDismiss()) return super.cancel(); }
    async confirm() {
        if (!this.canDismiss()) return;
        this.confirming = true;
        try { return await super.confirm(); }
        finally { this.confirming = false; }
    }
}

export class OperatorIdentityDialog extends Component {
    static template = "mrp_vataga.OperatorIdentityDialog";
    static components = { Dialog: OperatorIdentityFrame, OperatorBarcodeScanner };
    static props = { close: Function, employee: Object, isCurrent: Function,
        verify: Function, initialBarcode: {type: String, optional: true} };
    setup() {
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.barcode = useService("barcode");
        this.state = useState({busy: false, error: "", code: "", pinOpen: false});
        this.alive = true;
        this.confirmed = false;
        useChildSubEnv({operatorIdentityCanDismiss: () => !this.state.busy});
        useBus(this.barcode.bus, "barcode_scanned", ev => this.submitBarcode(ev.detail.barcode));
        onMounted(() => { if (this.props.initialBarcode) this.submitBarcode(this.props.initialBarcode); });
        onWillUnmount(() => { this.alive = false; this.closePin?.(); });
    }
    get title() { return _t("Підтвердження оператора"); }
    cancel() { if (!this.state.busy) this.props.close(); }
    async submitManual(ev) {
        ev?.preventDefault();
        const code = this.state.code;
        this.state.code = "";
        return this.submitBarcode(code);
    }
    async submitBarcode(code) {
        if (this.state.busy || this.state.pinOpen || !this.alive) return;
        if (!this.props.isCurrent()) {
            this.state.error = _t("Робочий центр змінено. Оберіть працівника ще раз.");
            return;
        }
        if (!code) return;
        const result = await this.verify(code, false);
        if (result === false && this.alive && this.props.isCurrent()) this.askPin(code);
    }
    async verify(code, pin, fromPin = false) {
        if (this.state.busy || !this.alive || !this.props.isCurrent()) return null;
        this.state.busy = true;
        this.state.error = "";
        try {
            const valid = await this.props.verify(code, pin);
            if (!this.alive) return null;
            if (valid) {
                this.confirmed = true;
                if (!fromPin) this.props.close();
            } else if (fromPin) {
                this.notification.add(_t("Неправильний PIN-код."), {type: "danger"});
            }
            return valid;
        } catch (error) {
            if (this.alive) this.state.error = error.data?.message || _t("Не вдалося підтвердити працівника. Спробуйте ще раз.");
            return null;
        } finally { if (this.alive) this.state.busy = false; }
    }
    askPin(code) {
        this.state.pinOpen = true;
        const onClosePopup = () => {
            if (this.state.busy) return;
            this.closePin?.();
            this.closePin = null;
            if (this.alive) {
                this.state.pinOpen = false;
                if (this.confirmed) this.props.close();
            }
        };
        this.closePin = this.dialog.add(DialogWrapper, {
            Component: OperatorPinPopup,
            componentProps: {
                canDismiss: () => !this.state.busy,
                popupData: {employee: this.props.employee},
                onClosePopup,
                onPinValidate: (id, pin) => id === this.props.employee.id
                    ? this.verify(code, pin, true) : false,
            },
        }, {onClose: () => { if (this.alive) this.state.pinOpen = false; }});
    }
}
