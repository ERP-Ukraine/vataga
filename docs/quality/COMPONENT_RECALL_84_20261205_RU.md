# C10–C11: приёмка компонентного контроля .83 и коррекция .84

05.12.2026. Только staging/CAB/прежний opt-in. База .82: b0e0f9cb9. [Архитектура и явные GAP](COMPONENT_RECALL_C10_C11_ARCHITECTURE_20261204_RU.md). Новый складской регистр, поступление, права или группы не создаются. Main/production/рабочие документы/права людей не изменены.

## Существенное ревью и исправление

**C83-ROLE01 (P1), исправлен .84:** assigned inspection автоматически создаёт канонический производственный Alert C. .83 дополнительно передавала bad physical IDs в incoming A; это позволяло заменить Master≠Executor полномочиями Quality+Stock. Ошибка первоначального теста — он проверял точность физических ID/остатков, но не сохранение C-полномочий. RED `native84-role-RED2.log` доказывает возврат incoming hold вместо ожидаемого Alert C. .84 возвращает существующий C, скрывает лишнюю A-кнопку, проверяет прямой вызов и запрещает создание нового/исполнение сохранённого .83 claim по такому источнику до Stock. Удалены три ставших лишними unit A Stock/Repair overrides. История сохраняется, массовой миграции нет. Legacy unit hold .83, если он уже существует, требует отдельного аудита обеих ветвей, автоматического переноса или исправления quants нет. На staging таких bad unit A holds при .83 приёмке не создавалось.

Обычные компоненты: подтверждённый bad направляется в прежние A dispositions/Repair по реальной isolation stock.move.line. Receipt пуст, фиктивного incoming нет. Supplier return только при доказанной native цепочке; одинакового lot недостаточно. AllPASS, изоляция, native assigned engine и согласования MRB не переписаны. Новых моделей, зависимостей и групп в .84 нет.

## Локальные проверки

Артефакты: `output/quality-component-disposition-20261204/` (локальные, output не коммитится). Native Community Stock/MRP/Repair/Approvals с явно объявленной границей отсутствующего Enterprise Quality. Это не лицензированная EE ORM приёмка.

| Проверка | Результат / доказательство |
|---|---|
| RED на .83 | FAIL воспроизведён, native84-role-RED2.log |
| GREEN целевые, включая legacy confirmed claim и C роли | PASS27 (10 новых +17 унаследованных recall), native84-target2.log |
| Чистая установка .84 адаптера | PASS258, 0 failed/0 errors, native84-clean-regression.log |
| Upgrade с неизменной .83 clean baseline | PASS258, 0 failed/0 errors, native84-upgrade-clean-baseline.log |
| Pure planner regression | PASS104 (32+15+18+20+19), pure84-*.log |
| Новые реальные PostgreSQL гонки | PASS6, native84-races.log |
| Прежние concurrent regressions | PASS56 +8 Repair, native84-prior-races.log и repair_races83.log (повтор на .84 source) |
| AST/XML/manifest/byte-identical tested source | PASS, review84.py/source84-hashes.json |

Первый повтор полного upgrade в базе, использованной внешними race fixtures, дал 33 setup errors (CAB company1 уже существует); это не PASS. База не удалялась и не чистилась. Успешный upgrade выполнен на отдельном клоне .83 clean, первоначальная ошибка остаётся в native84-upgrade-regression.log. Все assertions test_* адаптера AST-идентичны исходным; declared EE lifecycle fixture не заменяет production stock executors. 258 — исполненные тесты, включает унаследованные повторы, не число требований.

## Реальные операции .83 в браузере ID64

| Сценарий | Результат | Документы и фактический баланс |
|---|---|---|
| Полный PASS, два обязательных QCP | PASS | [Alert107](https://vataga-staging.erpu.cloud/web#id=107&model=quality.alert&view_type=form), QC719/720: isolate3 CAB/INT/00134 → release3 /00135; Stock3/Q0 |
| Полный FAIL, два QCP, pending запрет | PASS | [Alert108](https://vataga-staging.erpu.cloud/web#id=108&model=quality.alert&view_type=form), QC721/722; isolate3 /00136. До завершения QC722 выпуск отсутствует; пустая матрица не принимает PASS |
| Повторный Repair после FAIL | PASS | [Hold31](https://vataga-staging.erpu.cloud/web#id=31&model=quality.incoming.hold&view_type=form), claim20/RO384/QC723FAIL+724PASS не выпускает; новый claim21/RO385/QC725/726PASS выпускает1 /00137 |
| Смешанные решения | PASS | Hold31: repair-release1 + scrap1 SP/00385 (scrap390) + deviation1 /00138; manual23 отменён с причиной. Итого bad3=accepted2+scrap1+held0. Approval2116 обязателен; до него исполнение отклонено |
| Пересечение/возврат без происхождения | PASS negative | Scrap3 при Repair1 занятом остатке3 отклонён. Return1 без proven supplier graph отклонён до claim/движения; похожий receipt не выдаётся за доказательство |
| Частичный PASS 5→3/2 | PASS | [Alert109](https://vataga-staging.erpu.cloud/web#id=109&model=quality.alert&view_type=form), MO16556/QC727FAIL. Actual receipt43953 CAB/IN/02770 qty7 lot2495, consumed2, recall5 /00139, QC728 3PASS/2FAIL, release3 /00140; [Hold32](https://vataga-staging.erpu.cloud/web#id=32&model=quality.incoming.hold&view_type=form) bad2 изолировано. Native quant Stock3/Q2/r0 |
| Зарезервированное/потреблённое/другой склад | PASS | [Alert110](https://vataga-staging.erpu.cloud/web#id=110&model=quality.alert&view_type=form), actual native reservation [43958](https://vataga-staging.erpu.cloud/web#id=43958&model=stock.picking&view_type=form) qty1 оставлена Ready. Только free1 isolate /00141, QC729/730PASS, release /00142. Отдельная явная test fixture43961 перенесла free1 в W-G1, это не автоматический recall. Итог lot2482: CAB1/reserved1, W-G1 1/r0, Q0; historical consumed4. Новый scope при free0 запрещён |
| История исходного контроля | PASS | Source QC683FAIL, QC727FAIL и исходные supplier receipts не переписаны; новый component root/QC отдельно от historical A acceptance |
| C-G01 | PASS negative | Только собственный draft scrap383, exact product12076/lotCG01/Q1/WO16505: проведение отклонено до stock move; остаётся draft |
| .80 final-scrap reverse | PASS negative | Только собственный Ready picking43937 Scrap→Stock qty1 lot2491: проведение отклонено, remains Ready, списанный компонент не восстановлен |

Доказательства DOM сохранены в output: C83-107*, C83-108*, C83-109*, C83-110*, C83-31*, C83-384*, C83-385*, REG83-CG01*, REG83-E02*. Ремонтируемые количества исключались active claims; проверялись native детализация, реальные строки и quants, а не только статус QC.

## .84 публикация и браузерный повтор

**PASS:** [код .84 / 3d35d1d7653169939af209ad3ce3e44e7c464cd4](https://github.com/ERP-Ukraine/vataga/commit/3d35d1d7653169939af209ad3ce3e44e7c464cd4), [Deploy547](https://github.com/ERP-Ukraine/vataga/actions/runs/47502810311) SUCCESS, ERP-UA **4064 running** (09:11:08 UTC,05.12.2026). Штатный Apps Upgrade выполнен только quality_vataga. Стандартный экспорт Apps `output/quality-component-disposition-20261204/quality-vataga-installed84.csv` содержит technical name quality_vataga, state installed, latest17.0.2.84 и **installed17.0.2.84**. Workflow/серверные настройки/права/другие модули не менялись. Во время rebuild был временный502, после running интерфейс восстановлен; слепого повторного Upgrade не было.

Тест physical IDs: [новый MO16557](https://vataga-staging.erpu.cloud/web#id=16557&model=mrp.production&view_type=form) реально потребил только ID311, lot2489, source stock.move372985. SourceQC731FAIL → [Alert111](https://vataga-staging.erpu.cloud/web#id=111&model=quality.alert&view_type=form), MRB2119 v1. На форме прочитан весь обязательный состав (existing team43/category36: user64), затем проголосовал64, после чего отдельно изолированы только312/313 через native43962 /CAB/INT/00143. Старые314/315 в Q и consumed311 не подменены. После установки .84 выполнены QC732 (312PASS/313FAIL) и QC733 (обратный порядок:313PASS/312PASS). До завершения второго QCP выпуск отсутствовал; после него **disposition51** доказал good1/bad1. [Native release43963 /CAB/INT/00144](https://vataga-staging.erpu.cloud/web#id=43963&model=stock.picking&view_type=form) содержит ровно312, quantity1, lot2489, Q→CABStock; стандартная детализация присутствует. Автоматически создан канонический [Alert112](https://vataga-staging.erpu.cloud/web#id=112&model=quality.alert&view_type=form), residual1 именно313. A-передача не предлагается, новый unit hold A не создавался. Кнопка «Створити сповіщення» из второго QC повторно открыла тот же112. Исходная QC732 остаётся FAIL, QC733PASS; original sourceQC731/727/683 повторно прочитаны FAIL.

Фактические native quants lot2489: **Stock1/Q3/r0**; Q состоит из нового313 и прежних314/315, consumed311 не восстановлен. Всего первоначальных5=Stock312(1)+Q313/314/315(3)+consumed311(1). Ни новый ID, ни второе движение для312 не созданы. Evidence C84-QC732*,C84-QC733*,C84-disposition51*,C84-release43963*,C84-lot2489*.

**BLOCKED новый C execution:** field «Призначений майстер» при поиске Вадим возвращает «Немає записів». ID64 не предлагается действующим доменом роли мастера; поэтому подтверждение ordinary/эскалация нового112 недоступны текущему actor. Ни мастер124, ни executor125 не подменялись; права не изменены. Остаток313 удерживается в C; Master≠Executor/critical scrap не выдаются за выполненный browser PASS. Доказательство C84-112-Master64-not-eligible-no-rights-change.txt. Серверные проверки отсутствия этих ролей, прямого вызова и legacy claim PASS локально.

**Повтор ordinary .84:** hold32 всё ещё bad2, receipt/proven receipt пусты, native source316623. Lot2495 **Stock3/Q2/r0** сохранён. Alert110 показывает CABfree0/reserved1, W-G1stock1, historicalconsumed4, actuallycontrolled1. Исторические приёмки не переписаны. C-G01 draft383 и final-scrap reverse43937 повторно проверены на .84: оба отклонены до движения (REG84-CG01*,REG84-E02*).

**Serial .84, PASS negative:** [новый MO16559 /CAB/MO/05353](https://vataga-staging.erpu.cloud/web#id=16559&model=mrp.production&view_type=form) действительно потребил1 SKU12147/SN2494 `AQC-REPAIR82-SN001`, ранее принятый в тесте A. Новый FG lot2499 `0000286` удержан, QC735FAIL → [Alert113](https://vataga-staging.erpu.cloud/web#id=113&model=quality.alert&view_type=form). В расследовании выбрано фактически проведённое потребление. Подготовка scope при free0 отклонена `no_free_component_stock`: компонента нет в CABStock/Q, никакой recall move/QC не создавался. Native lot card показывает onhand0, Virtual Locations/Виробництво. Историческая Repair383/приёмка SN не менялись, это новое законное тестовое потребление, а не изменение старых документов. C84-MO16559*,C84-QC735*,C84-SN001*.

Отдельная подготовка serial-теста на уже продолжавшем обработку287/SN273 в MO16558 была отклонена native `_check_sn_uniqueness`: «вже спожито». Stock movement не проведён. Собственный незавершённый16558 отменён штатно; SN273 **Stock1/r0**, исходные QC670–673 сохранены. Это отдельное ограничение повторного native serial consumption после истории continuation, не доказательство работоспособности component recall и не новый подтверждённый регресс .84. Предполагаемая причина подтверждается стандартным Community `mrp_production.py:_check_sn_uniqueness` (2598): учитывает предыдущие consumption lines; исключение quality_unit_continuation применяется только к продолжению той же serial SKU. В .84 этот код не менялся; обход не добавлялся. Evidence C84-native-serial287-reconsumption-denied-before-stock.txt,C84-SN273-cancelled-test-Stock1-reserved0.txt.

## FAIL / BLOCKED / оставшиеся GAP

- **FAIL → FIXED/PASS:** C83-ROLE01, RED на .83 / GREEN на .84 и browser canonicalC112. Открытого P1 этого обхода в проверенном срезе не осталось.
- **Отдельный FAIL/ограничение legacy MO COPY:** native Duplicate завершённого legacy MO16543 отклонено guard «Рух запасів у карантині дозволено лише процесу контролю якості». Source production_release.copy_data не менялся в .83/.84; подтверждённого нового регресса нет. Код не исправлялся вне C10–C11. Источник и остатки не изменились. Evidence C83-legacy-MO16543-duplicate-denied.txt.
- **GAP C10 — protected physical IDs:** scrap/D-request остаются в C. Перенос на A Repair/deviation без отдельного согласования полномочий запрещён. Поэтому полное C10 **PARTIAL**, безопасный обычный lot срез реализован. Варианты отдельного согласования: (1) сохранить текущую границу C scrap/D-request для protected ID; (2) расширить уже существующее C-решение на Repair/deviation с прежними Master≠Executor или единогласным MRB и native Repair/Stock. Второй вариант требует отдельного согласованного среза и тестов, автоматических новых прав не предполагает. В этой задаче не реализовывался.
- **GAP C11:** reserved/consumed/other warehouses показаны и исключены. Автоотзыв/снятие резервов/восстановление потреблённого не реализуются по заданию. Изменение этих правил требует отдельного решения.
- Mixed multi-QCP без физического сопоставления / несколько неоднозначных source lines / partial package: удержание, не выдуманное распределение.
- **BLOCKED browser:** Master≠Executor и новый critical C (ID64 не предлагается в мастера; нет авторизованных124/125); два разных обязательных MRB voter; параллельный Enterprise posting; аппаратный сканер. Права/пользователи не создавались и не менялись. Локальные реальные разные actors/DB transactions проверены отдельно.
- **NOT TESTED browser текущего среза:** положительный recall свободного serial SKU; source-proven supplier return (локальный positive есть). Consumed-SN negative проверен реально в Alert113, но не равен положительному serial release. Одинаковая партия обычного receipt на staging не является доказанным native graph, он не подделывался.

После фиксации результатов — остановка на C10–C11. D/E/материальная замена/глобальный рефакторинг не продолжались.
