/** @odoo-module **/
import { Component, onMounted, onWillUnmount, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useBus, useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { BarcodeScanner } from "@barcodes/components/barcode_scanner";
import { DialogWrapper } from "@mrp_workorder/components/dialog_wrapper";
import { PinPopup } from "@mrp_workorder/components/pin_popup";

// Same camera scanner used by Attendance, with a scoped Ukrainian caption.
export class OperatorBarcodeScanner extends BarcodeScanner {
    static template = "mrp_vataga.OperatorBarcodeScanner";
}

export class OperatorIdentityDialog extends Component {
    static template = "mrp_vataga.OperatorIdentityDialog";
    static components = { Dialog, OperatorBarcodeScanner };
    static props = { close: Function, employee: Object, isCurrent: Function,
        verify: Function, initialBarcode: {type: String, optional: true} };
    setup() {
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.barcode = useService("barcode");
        this.state = useState({busy: false, error: "", code: "", pinOpen: false});
        this.alive = true;
        this.confirmed = false;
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
            this.closePin?.();
            this.closePin = null;
            if (this.alive) {
                this.state.pinOpen = false;
                if (this.confirmed) this.props.close();
            }
        };
        this.closePin = this.dialog.add(DialogWrapper, {
            Component: PinPopup,
            componentProps: {
                popupData: {employee: this.props.employee},
                onClosePopup,
                onPinValidate: (id, pin) => id === this.props.employee.id
                    ? this.verify(code, pin, true) : false,
            },
        }, {onClose: () => { if (this.alive) this.state.pinOpen = false; }});
    }
}
