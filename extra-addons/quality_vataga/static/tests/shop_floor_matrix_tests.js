/** @odoo-module **/

import { MrpRegisterProductionDialog } from "@mrp_workorder/mrp_display/dialog/mrp_register_production_dialog";
import { MrpMenuDialog } from "@mrp_workorder/mrp_display/dialog/mrp_menu_dialog";
import { MrpDisplayRecord } from "@mrp_workorder/mrp_display/mrp_display_record";
import { QualityOutputRegistrationDialog } from "@quality_vataga/quality_quarantine_shop_floor";

QUnit.module("quality_vataga Shop Floor matrix entry", () => {
    function card() {
        const instance = Object.create(MrpDisplayRecord.prototype);
        const calls = [];
        const checks = [
            { resId: 71, data: { name: "QC71", production_id: [31], measurement_matrix_required: true, x_control_stage: "in_process" } },
            { resId: 72, data: { name: "QC72", production_id: [31], measurement_matrix_required: true, x_control_stage: "in_process" } },
            { resId: 73, data: { production_id: [32], measurement_matrix_required: true, x_control_stage: "in_process" } },
            { resId: 74, data: { production_id: [31], measurement_matrix_required: false, x_control_stage: "in_process" } },
            { resId: 75, data: { production_id: [31], measurement_matrix_required: true, x_control_stage: "incoming" } },
        ];
        const production = { resId: 31, data: { product_id: [2, "Cable"], qty_producing: 3, workorder_ids: { records: [] } } };
        production.update = async (values) => { Object.assign(production.data, values); };
        production.save = async () => {};
        Object.assign(instance, {
            props: { record: { resId: 17, data: { check_ids: { records: checks } } }, production },
            record: { qty_remaining: 3 },
            env: { model: { root: { records: [production] } },
                services: { action: { async doAction(action, options) { calls.push(["action", action, options]); } } },
                async reload(record) { calls.push(["reload", record.resId]); },
            },
            model: { orm: { async call(model, method, args) {
                calls.push([model, method, args]);
                return { type: "ir.actions.act_window", res_model: "quality.check", res_id: args[0][0], target: "new", views: [[99, "form"]] };
            } } },
            dialog: { add(Dialog, props, options) { calls.push(["dialog", Dialog, props, options]); } },
        });
        return { instance, calls, production };
    }

    QUnit.test("only this MO's in-process matrix checks become entry points", (assert) => {
        const { instance } = card();
        assert.deepEqual(instance.qualityMatrixChecks.map((c) => c.resId), [71, 72]);
        instance.props.record.data.check_ids = undefined;
        assert.deepEqual(instance.qualityMatrixChecks, [], "ordinary card has no added matrix actions");
    });

    QUnit.test("final matrix uses existing QC, independently of personal registration", async (assert) => {
        const { instance, production, calls } = card();
        production.data.quality_shop_floor_registration_required = true;
        const final = { resId: 76, data: { production_id: [31], measurement_matrix_required: true, x_control_stage: "final" } };
        const other = { resId: 77, data: { ...final.data, workorder_id: [18] } };
        const foreign = { resId: 78, data: { ...final.data, production_id: [32] } };
        production.data.check_ids = { records: [final, other, foreign] };
        instance.resModel = "mrp.workorder";
        instance.record.is_last_unfinished_wo = true;
        assert.deepEqual(instance.qualityMatrixChecks.map((c) => c.resId), [71, 72, 76]);
        instance.record.is_last_unfinished_wo = false;
        assert.deepEqual(instance.qualityMatrixChecks.map((c) => c.resId), [71, 72]);
        instance.props.record.data.check_ids.records.push(final);
        await instance.openQualityMatrix(76);
        assert.deepEqual(calls[0], ["quality.check", "action_open_shop_floor_matrix", [[76]]]);
        assert.strictEqual(calls[1][1].res_id, 76);
    });

    QUnit.test("open the selected existing QC in a modal and reload its parent on close", async (assert) => {
        const { instance, calls } = card();
        await instance.openQualityMatrix(72);
        assert.deepEqual(calls[0], ["quality.check", "action_open_shop_floor_matrix", [[72]]]);
        assert.strictEqual(calls[1][1].target, "new");
        assert.strictEqual(calls[1][1].res_id, 72);
        await calls[1][2].onClose();
        assert.deepEqual(calls[2], ["reload", 31]);
        assert.strictEqual(calls.length, 3, "opening and returning do not finish a WO or post inventory");
    });

    QUnit.test("unknown or foreign QC id never triggers an action", async (assert) => {
        const { instance, calls } = card();
        await instance.openQualityMatrix(73);
        await instance.openQualityMatrix(999);
        assert.deepEqual(calls, []);
    });

    QUnit.test("double-click coalesces one matrix action; failure permits retry", async (assert) => {
        const { instance, calls } = card();
        let resolve;
        instance.model.orm.call = () => new Promise((r) => { resolve = r; calls.push(["rpc"]); });
        const first = instance.openQualityMatrix(71);
        const second = instance.openQualityMatrix(71);
        assert.strictEqual(calls.length, 1);
        resolve({ target: "new" });
        await Promise.all([first, second]);
        assert.strictEqual(calls.filter((c) => c[0] === "action").length, 1);
        instance.model.orm.call = async () => { throw Error("Access denied"); };
        await assert.rejects(instance.openQualityMatrix(71), /Access denied/);
        assert.strictEqual(instance.qualityMatrixOpening, null);
    });

    QUnit.test("matrix requests reuse standard registration first; cancellation never finishes or opens QC", async (assert) => {
        const { instance, calls, production } = card();
        production.data.quality_shop_floor_registration_required = true;
        await instance.openQualityMatrix(71);
        await instance.openQualityMatrix(71);
        assert.strictEqual(calls.length, 1);
        assert.strictEqual(calls[0][1], QualityOutputRegistrationDialog);
        assert.strictEqual(calls[0][2].qtyToProduce, 3);
        calls[0][3].onClose();
        assert.strictEqual(instance.qualityRegistrationDialogOpen, false);
        assert.strictEqual(calls.length, 1, "cancel only closes the dialog");
        await instance.openQualityMatrix(71);
        assert.strictEqual(calls.length, 2);
        await calls[1][2].onRegistered();
        assert.strictEqual(calls.length, 2, "an unconfirmed quantity cannot open a matrix");
        production.data.quality_shop_floor_registration_required = false;
        await calls[1][2].onRegistered();
        assert.deepEqual(calls[2], ["quality.check", "action_open_shop_floor_matrix", [[71]]]);
        assert.strictEqual(calls.length, 4);
    });

    QUnit.test("registration opens the QC once when reload replaces the MO before the OWL props", async (assert) => {
        const { instance, calls, production } = card();
        production.data.quality_shop_floor_registration_required = true;
        instance.resModel = "mrp.workorder";
        instance.props.sessionOwner = { id: 8 };
        instance.props.record.data.vataga_employee_progress = { rows: [], total: 0 };
        await instance.openQualityMatrix(71);
        const [, Dialog, props, options] = calls[0];
        assert.strictEqual(Dialog, QualityOutputRegistrationDialog);
        assert.strictEqual(props.employee.id, 8);
        options.onClose();
        const fresh = {
            ...production,
            data: { ...production.data, quality_shop_floor_registration_required: false,
                qty_producing: 2, lot_producing_id: [81, "QA-R3"] },
        };
        instance.env.model.root.records = [fresh];
        await props.onRegistered();
        assert.strictEqual(calls.filter(([kind]) => kind === "dialog").length, 1, "no stale personal input");
        assert.deepEqual(calls[1], ["quality.check", "action_open_shop_floor_matrix", [[71]]]);
        assert.strictEqual(instance.props.production, production, "old card still awaiting the OWL render");
        await calls[2][2].onClose();
        assert.deepEqual(calls[3], ["reload", 31]);
    });

    QUnit.test("explicit quantity/lot registration uses the same dialog but never queues validation", async (assert) => {
        const { instance, calls, production } = card();
        instance.registerQualityProduction();
        production.data.quality_shop_floor_registration_required = false;
        await calls[0][2].onRegistered();
        assert.strictEqual(calls.length, 1, "no pre_record, do_finish or stock method");
    });

    QUnit.test("an unstarted MO proposes its plan while an entered fact and WO remainder take priority", (assert) => {
        const { instance, calls, production } = card();
        instance.resModel = "mrp.production";
        instance.record = { qty_remaining: 0 };
        production.data.qty_producing = 0;
        production.data.product_qty = 3;
        instance.registerQualityProduction();
        assert.strictEqual(production.data.qty_producing, 3, "native registerProduction prepares the actual input field");
        assert.strictEqual(calls[0][1], QualityOutputRegistrationDialog, "only the native dialog class is decorated");
        calls[0][3].onClose();
        production.data.qty_producing = 2;
        instance.registerQualityProduction();
        assert.strictEqual(production.data.qty_producing, 2, "existing partial fact is retained");
        calls[1][3].onClose();
        instance.resModel = "mrp.workorder";
        instance.props.sessionOwner = { id: 580, name: "QA operator" };
        instance.record.qty_remaining = 1;
        instance.registerQualityProduction();
        assert.strictEqual(calls[2][2].qtyToProduce, 1, "native WO remainder takes priority");
    });
});

QUnit.module("quality_vataga registration lot refresh", () => {
    QUnit.test("generated lot updates the same dialog record and retains unsaved actual quantity", async (assert) => {
        const dialog = Object.create(MrpRegisterProductionDialog.prototype);
        const calls = [];
        let finish;
        const pending = new Promise((resolve) => { finish = resolve; });
        const record = { resModel:"mrp.production",resId:41,data:{qty_producing:2,lot_producing_id:false},
            model:{orm:{call:(...args)=>{calls.push(args);return pending;}},notify:()=>calls.push("notify")},
            load:async()=>{record.data={qty_producing:3,lot_producing_id:[99,"Lot99"]};calls.push("load");},
            update:async(values)=>{Object.assign(record.data,values);calls.push(["update",values]);} };
        dialog.props={record,reload:()=>assert.ok(false,"page reload would orphan the dialog record")};
        const first=dialog.actionGenerateSerial();
        assert.strictEqual(dialog.actionGenerateSerial(),first,"only one lot is generated on repeated clicks");
        finish(true);await first;
        assert.strictEqual(dialog.props.record,record);
        assert.deepEqual(record.data,{qty_producing:2,lot_producing_id:[99,"Lot99"]});
        assert.deepEqual(calls,[["mrp.production","action_generate_serial",[41]],"load",["update",{qty_producing:2}],"notify"]);
        assert.strictEqual(dialog.qualityGeneratingLot,null);
    });
    QUnit.test("failed generation leaves entered quantity intact and permits retry", async (assert) => {
        const dialog=Object.create(MrpRegisterProductionDialog.prototype);
        let attempts=0;
        const record={resModel:"mrp.production",resId:41,data:{qty_producing:2},
            model:{orm:{call:async()=>{if(++attempts===1)throw Error("denied");}},notify:()=>{}},
            load:async()=>{record.data.lot_producing_id=[99,"Lot99"];},update:async()=>{}};
        dialog.props={record};
        await assert.rejects(dialog.actionGenerateSerial(),/denied/);
        assert.strictEqual(record.data.qty_producing,2);
        assert.strictEqual(dialog.qualityGeneratingLot,null);
        await dialog.actionGenerateSerial();assert.strictEqual(attempts,2);
    });
    QUnit.test("completed and cancelled productions offer no finishing action or barcode callback", (assert) => {
        for(const state of ["done","cancel"]){
            const instance=Object.create(MrpDisplayRecord.prototype);
            instance.props={production:{data:{state}}};
            assert.strictEqual(instance.displayDoneButton,false);
            assert.strictEqual(instance.displayCloseProductionButton,false);
            assert.strictEqual(instance.onClickValidateButton(),undefined);
            assert.strictEqual(instance.onClickCloseProduction(),undefined);
        }
    });
});


QUnit.test("quality native menu hides disposal without available bad stock", (assert) => {
    const production = {resId: 31, resModel: "mrp.production", data: {
        quality_native_operations: true, quality_native_can_scrap: false}};
    const menu = Object.create(MrpMenuDialog.prototype);
    menu.props = {record: production};
    assert.strictEqual(menu.qualityCanScrap, false, "fully good or exhausted scope has no scrap action");
    menu.props.record = {resModel: "mrp.workorder", data: {production_id: [31]},
        model: {root: {records: [production]}}};
    assert.strictEqual(menu.qualityCanScrap, false, "WO menu uses the same parent scope");
    production.data.quality_native_can_scrap = true;
    assert.strictEqual(menu.qualityCanScrap, true, "available confirmed bad stock retains native entry");
    production.data = {};
    assert.strictEqual(menu.qualityCanScrap, true, "ordinary production keeps standard scrap");
});
