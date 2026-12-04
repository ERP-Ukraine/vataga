# Входной ремонт — исправление и приёмка 17.0.2.82

04.12.2026, Europe/Kiev. Только A09,A15–A19. [Архитектура](INCOMING_REPAIR_ARCHITECTURE_20261204_RU.md), [история .81](INCOMING_REPAIR_81_20261204_RU.md).

## Подтверждённый дефект .81 и исправление

На RO378 CAB/RO/00001, повторном QC708 штатный Enterprise do_fail записывает результат вместе с фактическим автором user_id. Защита .81 ошибочно считала это изменением исходного scope. Native Repair завершён и Q→Q проведено, но QC остался незавершённым; выпуск не состоялся. RED воспроизведение сохранено в native-repair82-actor-RED.log, браузерное доказательство — FAIL81-native-QC708-completion-source-guard.txt.

В .82 разрешена запись только текущего автора. Подмена другим пользователем/очистка запрещены; автор завершённого QC, результат, товар, партия, критерии и исходные связи остаются защищены. Новых прав/ролей/моделей нет. Исходные QC не изменяются. Возобновляем сохранённые QC707/708, не повторяя ремонт.

## Локальные результаты

Настоящие Community Stock/MRP/Repair/PostgreSQL; отсутствующие licensed Quality/Approvals base DECLARED, не полноценная Enterprise ORM-приёмка. Доказательства: output/quality-incoming-repair-20261204/.

| Проверка | Результат | Доказательство |
|---|---|---|
| Общая регрессия .82 | PASS231, 0 failed/0 errors | native-repair82-regression.log |
| Конкуренция ремонта/склада и native CheckedBy | PASS8 | repair-concurrency82-native-actor.log, repair-concurrency82-native-actor.json |
| Чистая установка .81 | PASS228 | native-repair81-clean.log |
| Предыдущая pure-регрессия | PASS104 | pure-*.log |
| Предыдущая конкуренция .80 | PASS56, 12 скриптов | prior-*.py.log |

## Публикация и браузер

PENDING: публикация .82, Apps Upgrade и фактическая installed_version. Браузерная приёмка A-R01–A-R12 продолжается на специальных AQC-C-TEST под user64. Локальный PASS не заменяет проверку Enterprise в интерфейсе.
