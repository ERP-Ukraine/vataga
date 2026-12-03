# Итоговая стабилизация .78: кандидат quality_vataga 17.0.2.80

03.12.2026, Europe/Kiev. Только пять согласованных AUD; расширения функциональности нет. [Область, причины и первая итерация .79](STABILIZATION_79_20261203_RU.md).

## Исправление, найденное реальным браузером

.79 не прошла AUD-REL01 для полного PASS. Partial и full используют разные исполнители; в .80 дополнительно задан стандартный `picking_id` в новых строках реального `_quality_complete_release`. Код не меняет количество, lot, физические ID, QC, правила выпуска или исторические проведённые документы. Реальный full-PASS метод теперь проверяется локально непосредственно, без прежней подмены на partial-helper в объявленной EE-границе.

Native RED: `stabilization80-full-native-RED.log`, новый test `test_unit_full_pass_native_picking_has_details_and_all_physical_IDs`; picking существует, но его `move_line_ids` пусты, тогда как move содержит фактическую строку. Это воспроизводит browser43929. После одной строки исправления полный native набор снова выполнен.

## Автоматические проверки

| Набор | Результат | Доказательство |
|---|---|---|
| Native upgrade regression | **PASS 214**, 0 failed/0 errors | `stabilization80-verified-upgrade.log`, localhost quality_units_clean78d |
| Native clean install | **PASS 214**, 0 failed/0 errors | `stabilization80-verified-clean.log`, новая localhost quality_units_clean78g |
| Pure plans | **PASS 104**, исходники планов не менялись | `stabilization79-pure.log` |
| PostgreSQL races | **PASS 56**, повтор всех12скриптов с реальным full-PASS исполнителем | `stabilization80-races.log`; прежние .79 56PASS сохранены |
| Проверяемый код | 35 byte-identical modules +181 AST-identical test bodies; дополнительно настоящий `_quality_complete_release` AST-identical | `native-D-source-proof.json`, `prepare_stabilization79.py` |

Community Stock/MRP/PostgreSQL настоящие, лицензированные базовые Quality/Approvals **DECLARED**. Это не полная Enterprise ORM-приёмка. Браузер — отдельное обязательное доказательство.

## Публикация и установленная версия

PENDING: проверенный commit .80, штатный Deploy to Staging, Apps Upgrade только quality_vataga, CSV установленной версии. Ни workflow, ни server configuration, ни main/production не изменяются. Schema/data migration отсутствует; исторические документы не мигрируются.

## Браузерная приёмка профилем64

PENDING. Используются только AQC-C-TEST и проверяются реальные product/lot/qty/source/destination перед проведением. Подготовлен новый MO16552 `CAB/MO/05347`, lot0000282, IDs311–315: фактически5, исходный QC6963PASS2FAIL, QC695 pending, пока выпуск запрещён. Финал этого случая выполняется после установки .80.

Сценарии Master≠Executor и два разных обязательных browser voters — **BLOCKED** без иных авторизованных сессий. Права/группы64 и124/125 не меняются; такие проверки не заменяются одним actor64. Положительный D зависит от подтверждённого C и остаётся BLOCKED, если требуемое назначение недоступно.

## Граница завершения

После повторной приёмки обновляется [единая матрица всех78требований](COMPLIANCE_MATRIX_20261201_RU.md) и работа останавливается. Repair/recheck, расширение D, replacement, replenishment и необязательный refactor не выполнялись.
