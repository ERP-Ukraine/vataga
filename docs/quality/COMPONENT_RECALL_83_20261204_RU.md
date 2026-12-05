# C10–C11: кандидат 17.0.2.83

04.12.2026. База .82 / b0e0f9cb9. Только staging/CAB/прежний opt-in. Архитектура и отдельно оставленные GAP: [решения C10–C11](COMPONENT_RECALL_C10_C11_ARCHITECTURE_20261204_RU.md).

## Реализация и ревью

Подтверждённый bad после component recall передаётся в существующие incoming disposition/repair, с реальной isolation line вместо нового поступления. Исходные production FAIL, supplier receipt, принятие A и предыдущие решения не переписываются. Supplier return доступен только при однозначной доказанной supplier line, с native return wizard и origin_returned_move_id. Остальные действия сохраняют существующие права и native Stock/Repair/Approvals. Для изготовленных компонентов точно сохраняется ID в движении, списании, ремонте и выпуске.

При одном QCP/одном источнике mixed lot разделяется по завершённой полной матрице; при явных ID используется существующий assigned engine. Несколько QCP без ID и mixed результат не сопоставляются по номерам строк. Любой незавершённый обязательный QC блокирует обработку. Если один обязательный QCP полностью FAIL, весь scope доказанно bad независимо от порядка строк остальных QCP. All-PASS остаётся на прежнем маршруте.

Нет новых постоянных моделей, групп, зависимостей, JS или quant-регистра. Новый outcome и source-поля нужны для защиты новой обработки от исходной исторической приёмки. SQL exclusive source/unique, private tokens, root/hold/quant locks и active claims защищают origin, повторные и конкурирующие операции. Managed native Repair не разрешает неподдержанные parts/recycle. Исторические документы массово не изменяются.

## Автоматические результаты

Артефакты в `output/quality-component-disposition-20261204/` (локальные, в Git не включены).

| Проверка | Результат | Доказательство |
|---|---|---|
| Native Community upgrade, declared EE boundary | PASS258, 0/0 | native83-upgrade-regression.log |
| Чистая native Community установка | PASS258, 0/0 | native83-clean-regression.log |
| Новый срез | PASS27: 10 новых +17 базовых recall | native83-target4.log |
| Pure planner regression | PASS104 | pure-*.log: 32+15+18+20+19 |
| Новые concurrent transactions | PASS6 | native83-races.log и component_disposition_races83.json |
| Прежние concurrent regressions | PASS56 +8 Repair | prior83-races.log (первые7), prior83-races-remainder.log (последние5), repair_races83.log; 12 прежних скриптов и8 repair races |

258 — число исполненных тестов, а не различных требований: у новой fixture 17 унаследованных recall тестов повторно входят в общий запуск. Реальные Community Stock/MRP/Repair/Approvals проверены; локальный адаптер не является установкой лицензированных Enterprise/ERP-UA исходников. Параллельный Enterprise posting и аппаратный сканер этим не проверены.

Новые негативы: незавершённые QCP; mixed multi-QCP без ID; неподтверждённый supplier return; подмена outcome/source и чужой actor; пересечение repair/scrap/other; первый из двух обязательных approvers не разрешает deviation; частичный package; чужое пополнение того же Q-key не заменяет доказанный bad. Материальные примеры: 5=good3+bad2; mixed5=accepted2+return1+scrap1+held1; исходные receipt7/consumed2 сохраняются. Exact-ID тест: consume2 из7, recall5→good3/bad2, scrap1 и repair1→PASS; в Stock4/Q0, consumed2 и terminal scrap1, новых ID нет.

Подготовительные ошибки локальных fixture/runner устранены отдельно от бизнес-логики: native receipt helper теперь указывает picking_id, как .80 требует для стандартной детализации; adapter сохраняет прежний declared EE lifecycle; fixture задаёт критерии своего QCP; runner использует актуальные addons paths и настроенный CAB. Нулевой запуск с неправильным test tag не считался PASS. Финальные результаты приведены по итоговым логам.

## Публикация и браузерная приёмка

PENDING: коммит, GitHub Actions, ERP build, штатный Apps Upgrade только quality_vataga и фактическая installed_version. До этого staging .82 не объявляется .83. Новые browser операции C83 пока не объявлены PASS.

Ролевые проверки, требующие иных пользователей, сохраняются BLOCKED; права ID64 и других пользователей не меняются. Согласованные границы reserved/consumed/other warehouses и mixed multi-QCP без ID не расширяются: показаны факты и исключения, автоматический recall/снятие резервов отсутствуют.


## Фактическая публикация и последующее ревью, 05.12.2026

.83: commit `6e1fbf30ed4b58a89698f514451a20093c7cb5f9`, [Actions546](https://github.com/ERP-Ukraine/vataga/actions/runs/47366079625) SUCCESS, ERP-UA4063 running. Apps Upgrade выполнен только quality_vataga; installed/latest .83 подтверждены native CSV `output/quality-component-disposition-20261204/quality-vataga-installed83.csv`.

Браузер user64: Alert107 allPASS3, Alert108 allFAIL3 с Repair FAIL→новый Repair PASS, scrap1, deviation1 и manual cancel; Alert109 partial5→Stock3/Q2; Alert110 reserved1 исключён, free1 проверен/выпущен, другой склад1 отдельно показан. Исходные QC683/727 FAIL и supplier receipts сохранены. Фактические документы/балансы см. итоговый отчёт .84.

**FAIL C83-ROLE01:** приведённый выше положительный local exact-ID scrap/repair тест не проверял сохранение полномочий C. Независимое ревью выявило обход Master≠Executor через A; RED-тест подтверждён. Поэтому .83 не является окончательно принятой версией C10. Коррекция .84 возвращает physical IDs в канонический C, закрывает неисполненные legacy claims .83 и удаляет ненужные unit A Stock/Repair overrides. Дефект не воспроизводился списанием на staging; исправление проверяется до следующего браузерного ID disposal.
