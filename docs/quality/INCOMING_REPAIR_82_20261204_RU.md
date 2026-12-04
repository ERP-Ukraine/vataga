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

Код .81: [b8bfb7f9c](https://github.com/ERP-Ukraine/vataga/commit/b8bfb7f9c024d23be7d9748199a0a1f23829eb47). Исправленный .82: [4d25d88cc](https://github.com/ERP-Ukraine/vataga/commit/4d25d88ccf3545a84f3a82c27c256e6ea83e2977). [Deploy544 SUCCESS](https://github.com/ERP-Ukraine/vataga/actions/runs/47273684814), ERP-UA4057 **running**. Штатный Apps Upgrade выполнен один раз, только quality_vataga; фактически установленная **17.0.2.82** подтверждена native Apps CSV `quality-vataga-installed82.csv`, а не версией manifest. Workflow/server/остальные модули не изменены.

Браузерные операции выполнены в настоящей Enterprise staging штатными формами под текущим user64. Пароли, роли, группы и рабочие команды не изменялись. Только собственные AQC-C-TEST. Перед складскими действиями сверялись товар, lot/SN, количество, источник и назначение. Новые продукты12146/12147 и QCP125/126/127 относятся только к этим тестам. Tracking существующих товаров не менялся.

## Реальная браузерная приёмка

| Сценарий | Результат и доказательство |
|---|---|
| A-R01 весь bad→ремонт→все PASS→Stock | **PASS**: receipt43944 / CAB/IN/02768, lot2493, bad2. Новая попытка RO382 / CAB/RO/00005 после реального done создала QC713/714; оба PASS. Claim18 выпустил ровно2 через43945 / CAB/INT/00132. Native details содержат exactlot2493/qty2/Q358→Stock161. `FULL2-allPASS-release-done.txt`, `FULL2-release43945-native-details.txt` |
| A-R02 повторный FAIL→новое решение | **PASS**: RO381 / CAB/RO/00004, QC711/712 оба FAIL, claim17 подтверждён без выпуска. Фактически Q2/Stock0/r0. Новый claim18 создан на те же физически удержанные2, предыдущие FAIL сохранены. `FULL2-claim17-allFAIL-before-finalize.txt`, `FULL2-after-allFAIL-Q2-Stock0-reserved0.txt` |
| A-R03 ремонт части bad | **PASS**: MIX7 received7, full inspection good2/bad5. Claim10 занял только bad2, остальные3 получили отдельные решения. RO378 / CAB/RO/00001 qty2. `MIX7-repair-claim10-before.txt` |
| A-R04 частичный повторный PASS | **PASS**: RO378 QC707 PASS и QC708 FAIL. Claim10 →43942 / CAB/INT/00130 ровно1; actual Stock4/Q1/r0. `MIX7-claim10-ready-PASS1-FAIL1.txt`, `MIX7-release43942-native-details.txt`, `MIX7-after-partial-repair-Stock4-Q1.txt` |
| A-R05 повторный ремонт после нового FAIL | **PASS**: новый claim15/RO379 / CAB/RO/00002 на remaining1 после QC708FAIL; новый QC709 PASS →43943 / CAB/INT/00131 qty1. QC708 не переписан. Повторён также для FULL2/RO382. `MIX7-claim15-ready-PASS1.txt`, `MIX7-repeat-repair-release-done.txt` |
| A-R06 выпуск до ремонта/полного контроля | **PASS UI**: у начатого RO380 нет выпускного действия; после RO382 с QC713PASS/QC714pending выпуск также недоступен. Для одного SN с двумя QCP первый PASS не разрешает выпуск. Серверные direct-call отрицательные — **PASS локально**. `FULL2-AR06-before-done-no-release.txt`, `FULL2-AR06-onePASS-onePending-no-release.txt`, `SERIAL-twoQCP-onePASS-onePending-no-release.txt` |
| A-R07 repair/scrap overlap | **PASS**: после claim10 repair2 из held5 попытка scrap4 отклонена сервером «Ця кількість вже оброблена або зайнята іншим невиконаним рішенням». Valid scrap1 проведён отдельно. `MIX7-AR07-overlap-denied.txt`; конкуренция repair/scrap и repair/return — PASS локально |
| A-R08 повтор done/QC/release | **PASS UI/наблюдаемые документы**: у done RO нет повторного завершения, у executed claim18 нет повторного исполнения; reload не создаёт новых QC/движений. На шести RO ровно пять завершённых попыток и одна отменённая, девять новых QC, четыре ремонтных выпуска43942/43943/43945/43947. **PASS локально** повторные direct calls и восемь races; параллельный EE RPC из разных сессий — **BLOCKED**. `FULL2-AR08-executed-no-repeat-action.txt`, concurrency log/JSON |
| A-R09 отмена незавершённого | **PASS**: RO380 / CAB/RO/00003 был начат, затем claim16 отменён с причиной. Native RO cancel, QC нет, native список движений пуст; вновь доступно bad2. `FULL2-claim16-cancelled.txt`, `FULL2-RO380-native-moves-empty.txt` |
| A-R10 FAIL/lot/SN/history/quants/reserves | **PASS**: исходные QC706/710/716 остаются FAIL; 715 остаётся PASS. Новые попытки/авторы/решения сохранены. Серийный product12147, SN2494 AQC-REPAIR82-SN001: receipt43946→RO383 / CAB/RO/00006→QC717/718 по двум QCP одной метки /001→43947 / CAB/INT/00133 qty1. Exact SN в native lines, Stock1/Q0/r0. Попытка PASS завершённого QC708 отклонена сервером. `SERIAL-release43947-native-details-SN001.txt`, `SERIAL-final-history-originalQC-preserved.txt`, `REG82-completed-QC708-cannot-pass-denied.txt` |
| A-R11 mixed все решения | **PASS**: MIX7 good2→43939, scrap1→389 / SP/00384, return1→43940, deviation1→native request2113→43941, repair2→partial1 и новая попытка1. Other claim14 с обязательным комментарием удерживал1 без движения, затем отменён с причиной перед claim15. Итог received7=accepted5+returned1+scrapped1+held0. `MIX7-final-hold-history.txt`, `MIX7-other-with-reason.txt`, `MIX7-final-all-location-quants.txt` |
| A-R12 A/B/MRB/C-G01/.80 | **PASS локально** общая231 и прежние56 races/104pure. **PASS браузер** новые incoming FAIL/Alert/fullcontrol/return/scrap/deviation/repair, C-G01 Validate383 denied, окончательный Scrap→Stock43937 denied. **PASS чтения** B picking43930 native details qty3 и MRB91 approved v3/request2104/executed scrap385. Новое C с Master≠Executor, несколько разных MRB voters и полная EE ORM — **BLOCKED**, не выданы за новый browser PASS. `REG82-CG01-denied-no-move.txt`, `REG82-E02-final-scrap-return-denied.txt`, `REG82-B-partial-release43930-native-details.txt`, `REG82-MRB91-history-readonly.txt` |

### Документы и фактический баланс

| Случай | Исходный документ | Stock | Q | Supplier return | Scrap | Reserved |
|---|---|---:|---:|---:|---:|---:|
| MIX7 / lot2492 | [43938 / CAB/IN/02767](https://vataga-staging.erpu.cloud/web#id=43938&model=stock.picking&view_type=form) | 5 | 0 | 1 | 1 | 0 |
| FULL2 / lot2493 | [43944 / CAB/IN/02768](https://vataga-staging.erpu.cloud/web#id=43944&model=stock.picking&view_type=form) | 2 | 0 | 0 | 0 | 0 |
| SERIAL / SN2494 | [43946 / CAB/IN/02769](https://vataga-staging.erpu.cloud/web#id=43946&model=stock.picking&view_type=form) | 1 | 0 | 0 | 0 | 0 |

Итого received10=Stock8+return1+scrap1. Доказательства quants: `MIX7-final-Stock5-Q0-reserved0.txt`, `FULL2-final-Stock2-Q0-reserved0.txt`, `SERIAL-final-Stock1-Q0-reserved0.txt`. Supplier quant−6 для MIX7 — стандартная виртуальная сторона прихода7 и возврата1; отрицательных внутренних остатков нет. Ремонтные Q→Q не прибавлены к received/accepted. Исходный FAIL не равен статусу обработки: все три случая обработаны, исходная невідповідність сохранена, по одному Alert QA00075/76/77 на случай.

Ключевые ссылки: [claim10](https://vataga-staging.erpu.cloud/web#id=10&model=quality.incoming.disposition&view_type=form), [RO378](https://vataga-staging.erpu.cloud/web#id=378&model=repair.order&view_type=form), [QC708 FAIL](https://vataga-staging.erpu.cloud/web#id=708&model=quality.check&view_type=form), [выпуск partial43942](https://vataga-staging.erpu.cloud/web#id=43942&model=stock.picking&view_type=form), [отменённый RO380](https://vataga-staging.erpu.cloud/web#id=380&model=repair.order&view_type=form), [RO382 полный PASS](https://vataga-staging.erpu.cloud/web#id=382&model=repair.order&view_type=form), [RO383 SN](https://vataga-staging.erpu.cloud/web#id=383&model=repair.order&view_type=form).

## Критическое ревью и ограничения

- Родной Repair используется для реального выполнения/назначения/истории и self-move; существующий disposition сохраняет единый количественный claim, прежний Stock executor проводит release. Новых моделей, ACL, групп, JS и параллельных quants нет. Проверены defaults, nested links, mixed recordsets, source/state/move tampering, atomic rollback, reserved idempotency key и текущий автор QC. Блокировки hold→claim/QC согласованы с прежним порядком; новые races не допускают двойного движения.
- Реально обнаруженный FAIL .81 исправлен .82, RED и исходные browser proof сохранены; тот же QC708 после Upgrade завершился штатно. Открытых FAIL поддержанного ремонтного маршрута в выполненных проверках не осталось.
- Поддерживается поштучный ремонт/доработка без материальных add/remove/recycle частей; эти операции связанного RO запрещены сервером. Обычные несвязанные Repair остаются штатными (локальная регрессия PASS). Owner/package и непредставимый поштучный UoM отклоняются заранее. Это явные границы, не доказанная поддержка любых видов ремонта.
- Для batch требуются реальные физические метки RO/001 и т.д., одинаковые на всех QCP детали. В браузере проверены ручная матрица/метки; нанесение этикеток и аппаратный сканер **NOT TESTED/BLOCKED аппаратно**. SN проверен реально. Сопоставления исторических матриц/производственных ID не создавались.
- Native форма QC по-прежнему показывает стандартную кнопку PASS у завершённого FAIL; сервер её отклоняет, образцы readonly. Native Repair содержит стандартные поля частей/локации переработки; материальные изменения управляемого RO отклоняются. Это ограничения ясности стандартного UI, не разрешение обхода и не повод отдельной косметической версии.
- **BLOCKED** браузер с чужим исполнителем/отдельными Quality и Stock профилями, C Master≠Executor, несколько различных MRB согласующих, параллельный licensed EE RPC и полные Enterprise ORM tests. Подмены ролей/повышения прав не было. Соответствующие локальные негативы/конкуренция не названы полной EE-приёмкой.
- B/assigned/backorder/recall/Shop Floor повторены локально общей регрессией; browser .82 проверил сохранённую B/MRB историю и native детализацию, а не заново все производственные циклы .80. Положительный D, replacement, E, новые MRB-маршруты не реализовывались и не объявляются проверенными в этом этапе.

Выполнен согласованный срез A09,A15–A19 в описанных границах. Матрица78 обновлена адресным срезом .82; остальные требования сохраняют оценки .80. После фиксации отчёта работа останавливается до следующего согласования.
