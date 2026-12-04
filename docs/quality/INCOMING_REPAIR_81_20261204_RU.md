# Входной ремонт и повторный контроль — кандидат 17.0.2.81

04.12.2026, Europe/Kiev. База .80/5d6f0d34a. Только A09,A15–A19 и связанные Stock/ACL/history. [Архитектура и подтверждённая зависимость Repair](INCOMING_REPAIR_ARCHITECTURE_20261204_RU.md).

## Реализация

Используются существующие incoming disposition, native repair.order, quality.check и stock.picking. Новых моделей/групп/справочников/JS нет. Добавлена явная зависимость от уже установленного Repair17.0.1.0, подтверждённого native Apps CSV; другие модули на staging не устанавливаются/не обновляются.

Ремонтный claim занимает точный bad-scope под общим hold-lock. Native RO сохраняет receipt/product/company/lot/SN/qty/Q; завершает назначенный Stock User. Настройки прав не меняются. Native self-move Q→Q фиксирует ремонт без нового прихода/выпуска. После фактического done создаются новые immutable QC по каждой явной метке ремонтируемой единицы и всем обязательным QCP; все QCP одной метки относятся к одному физическому изделию. Никакого сопоставления по порядку строк разных матриц или копирования исторических результатов. Требуется физическая маркировка по рабочей инструкции; аппаратный сканер не объявляется проверенным.

После завершения всех обязательных QC существующий исполнитель выпускает только goodQty одним стандартным picking Q→Stock, с тем же lot и исходным графом. Остальной bad остаётся физически в Q и доступен новому решению/новой попытке ремонта. Баланс received=accepted+returned+scrapped+held; repair — подмножество held. Исходный QC FAIL остаётся FAIL. Незавершённый ремонт отменяется с причиной через claim, без Stock movement. Повтор done/QC/release, конкуренция и forged field/default/nested moves защищены.

Срез ремонта/доработки **без материальных add/remove/recycle компонентов**. Они отклоняются только у связанных incoming RO; обычный Repair не отключён. Owner/package, которые native self-move не сохраняет, отклоняются до создания RO. Поштучный scope должен быть точно представим в native UoM. Эти ограничения не обходятся и не скрываются. D/replacement/MRB expansion/E/global refactor не выполнялись.

Schema upgrade аддитивный: ссылки RO/claim/QC, snapshot обязательных QCP, номер/подпись единицы и вычисляемые результаты. Исторические QC/партии/движения не мигрируются. Apps Upgrade только quality_vataga обязателен; workflow/server configuration не меняются.

## Локальные проверки

Доказательства: `output/quality-incoming-repair-20261204/`. Настоящие Community Stock/MRP/Repair/PostgreSQL; licensed Quality/Approvals base **DECLARED**, не полная Enterprise ORM-приёмка. Новые incoming_quality/incoming_repair модели byte-identical, все новые test bodies AST-identical. Старый настоящий full-PASS helper .80 сохранён, подмены partial-helper нет.

| Набор | Результат | Журнал |
|---|---|---|
| Чистая установка | PASS228, 0 failed/0 errors | native-repair81-clean.log |
| Финальная общая регрессия после reserved-key защиты | PASS229, 0 failed/0 errors | native-repair81-final-regression.log |
| Дополнительная проверка финального native Repair view/матрицы + MRB | PASS24 (15 новых +9 MRB) | native-repair81-target-verified2.log |
| Pure regression | PASS104:18+20+19+32+15 | pure-*.log |
| Новая реальная конкуренция Repair/Stock | PASS6: repair/scrap, repair/return, create/create, done/done, cancel/done, release/release | repair-concurrency81-verified.log, repair-concurrency81.json |
| Прежние конкурентные сценарии .80 | PASS56,12скриптов | prior-*.py.log; успешные результаты в prior-races81.log, prior-races81-remainder.log, prior-races81-sort-final.log |

Первый общий прогон с настоящим incoming_quality выявил отсутствие объявленной default Quality team в старом локальном EE-адаптере: исправлена только disposable fixture, не серверные правила. Перенос старых race-скриптов выявил два относительных пути к локальным addons/helper; исправлены только runner paths. Native view validation выявила слишком широкий XPath location_id, попадавший во вложенный Stock Move; исправлен на поле локации самого RO до публикации. Предварительные FAIL-журналы сохранены, не выдаются за итоговый PASS.

## Публикация и браузер

Опубликован commit `b8bfb7f9c024d23be7d9748199a0a1f23829eb47`, [Actions543 SUCCESS](https://github.com/ERP-Ukraine/vataga/actions/runs/47230908161), ERP-UA4056 running. Штатный Apps Upgrade выполнен, installed_version17.0.2.81 подтверждён native CSV `quality-vataga-installed81.csv`.

Браузер выявил FAIL интеграции native Enterprise QC: при завершении QC708 сервер отклонял штатное заполнение user_id («Обсяг і критерії повторного контролю незмінні.»). RO378 уже завершён, QC707/708 созданы один раз; повторного ремонта/создания QC не выполняли. На MIX7 реально проведены good2, scrap1, return1, deviation1; overlap scrap4 при занятом repair2 отклонён. Баланс получено7=Stock3+Q2+return1+scrap1, reserved0. Исходный QC706 FAIL сохранён. Поэтому .81 не считается завершённой приёмкой; исправление и продолжение на тех же документах — кандидат .82. Таблица ниже сохраняет первоначальный план, актуальные результаты будут в отчёте .82.

| Сценарий | Локально | Браузер / документы |
|---|---|---|
| A-R01 полный ремонт→PASS→выпуск | PASS | NOT TESTED |
| A-R02 ремонт→FAIL→новое решение | PASS | NOT TESTED |
| A-R03 ремонт части bad | PASS | NOT TESTED |
| A-R04 частичный PASS повторного контроля | PASS | NOT TESTED |
| A-R05 новая попытка после FAIL | PASS | NOT TESTED |
| A-R06 pre-done/pending release denied | PASS | NOT TESTED |
| A-R07 repair/scrap scope collision | PASS, concurrency | NOT TESTED |
| A-R08 double done/QC/release | PASS, concurrency | NOT TESTED |
| A-R09 cancel незавершённого с причиной | PASS | NOT TESTED |
| A-R10 исходный FAIL/lot/SN/history/quants/reserves | PASS | NOT TESTED |
| A-R11 mixed good/return/scrap/deviation/repair/other | PASS | NOT TESTED |
| A-R12 A/B/MRB/C-G01/.80 regression | PASS | NOT TESTED; прежние multiuser C/MRB/hardware/EE ORM BLOCKED сохраняются |

Только профиль64 и собственные AQC-C-TEST. Подготовлены новый product12146 и QCP125, не изменён исходный QCP102. Браузерные доказательства и фактические остатки будут внесены после установленного кандидата. Этапы вне A не продолжаются.
