# Приёмка .70 и кандидат .71: физическая деталь в native backorder

02.12.2026, staging, текущий профиль64. Установлена **17.0.2.70**,8d4af703e81f7dcca7a624afb99f22f286bdcb85. [Actions528](https://github.com/ERP-Ukraine/vataga/actions/runs/46839604964) success, ERP-UA4030 running. Один Apps Upgrade; `installed-70.csv` подтверждает installed_version. Main/production/права и другие модули не менялись.

## Браузер .70

| Проверка | Результат и доказательство |
|---|---|
| NAV01: все обязательные QC | PASS:из MO16526 smart button показывает660/661, затем все четыре660–663 двух назначений. `browser-70-all-assigned-checks.txt`; дочерние обязательные больше не скрыты |
| SCAN01: scanner до вкладки | PASS:новое назначение662/663 на один существующий ID282/0000271-001 после Stock→Q [43905 CAB/INT/00104](https://vataga-staging.erpu.cloud/web#id=43905&model=stock.picking&view_type=form). Сканирование открыто сразу, без «Показники»; матрица сформирована штатным методом. `browser-70-direct-scan662.txt` |
| MATRIX01: та же QC без reload | PASS:663 сначала открыта пустая матрица, затем scanner. После закрытия popup сразу видны001 иPASS без reload. Затем реальный FAIL сохранён и QC завершена. `browser-70-live-scan-matrix-refresh663.txt` |
| ALERT01 / полный FAIL назначенного scope | PASS:[Alert89](https://vataga-staging.erpu.cloud/web#id=89&model=quality.alert&view_type=form) имеет стандартный товар AQC-C-TEST UNIT60, обе662/663FAIL, lot2471, [disposition37](https://vataga-staging.erpu.cloud/web#id=37&model=quality.production.disposition&view_type=form) checked1/released0/held1. `browser-70-alert89-own-scope-product.txt` |
| Несколько назначений одного MO/lot | PASS:89 относится только к новому bad1; [Alert88](https://vataga-staging.erpu.cloud/web#id=88&model=quality.alert&view_type=form) по-прежнему имеет собственные checked5/released3/held2. Никакого объединения остатков или дубликатов по обязательным QC. Общий quant lot2471 Stock2/Q3/r0. `browser-70-two-scopes-stock2-Q3.txt`, `browser-70-alert88-retains-own2.txt` |
| Нельзя повторно использовать уже забракованный ID | PASS:282 после нового FAIL отклонён при подборе следующего MO до движения. `browser-70-bad282-selection-rejected.txt` |
| Native продолжение с partial/backorder | PARTIAL:новый [MO16527 CAB/MO/05331-001](https://vataga-staging.erpu.cloud/web#id=16527&model=mrp.production&view_type=form) planned2/actual1, выбран только283/0000271-002. Native backorder [16528 CAB/MO/05331-002](https://vataga-staging.erpu.cloud/web#id=16528&model=mrp.production&view_type=form) qty1 не унаследовал выбранный ID, raw quantity0. Первые664/665PASS, тот же283 выпущен. `browser-70-continuation-backorder-empty.txt` |
| **B-FAMILY01, P1: повтор ID в соседнем backorder** | **FAIL .70:** после выпуска первой части16528 разрешил выбрать уже обработанный283 вместо оставшегося284. `browser-70-backorder-reuses-processed-unit-accepted.txt`. Неверный подбор сразу снят штатным «Зняти резерв»; второй MO с этим ID **не проводился**. Свежие quants перед исправлением Stock2/Q3/r0, `browser-70-backorder-before71-quants.txt` |
| **B03-QTY01: количество отдельной проверки** | **FAIL .70:**662/663 показывают в стандартном заголовке/списке количество исходного MO5, хотя назначенный scope1, матрица1 и фактический C-остаток1. Источник — existing display helper от native qty_line/MO. Складской расчёт не ошибается, но представление вводит в заблуждение |
| Роли C / hardware | BLOCKED прежние:64 не C Master/Executor;124/125 не авторизованы. Аппаратный scanner/printer не проверен; использован ручной ввод существующих кодов |

Native `/web/tests?filter=quality_vataga`: **11 tests,10PASS/1FAIL**,56/58 assertionsPASS. Все56 функциональных утверждений матрицы/ShopFloor прошли, дваFAIL — native teardown первого теста: посторонний `oe_neutralize_banner` и Cloudflare beacon в body staging. Это **не чистый PASS QUnit**; ограничения среды не обходились, баннер/скрипт не удалялись/не отключались. Артефакт `browser-70-qunit-all-environment-fail.txt`. Отдельный matrix filter:4tests,3PASS/1тот же environmentalFAIL,20/22 assertionsPASS. Реальные бизнес-операции выше выполнены дополнительно к mock QUnit.

## .71: точное исправление

Согласованное продолжение той же детали в самостоятельном следующем MO остаётся разрешённым. Внутри **одного стандартного native backorder family** физический ID нельзя засчитать второй раз. Используются существующие `procurement_group_id`/`backorder_sequence` и **реальные done stock.move.line с unit IDs**, без сопоставления номеров образцов, имён или создания нового учёта.

Проверка выполняется перед reserve/pick и повторно на реальных move lines до проведения. Связь продолжения с native family и номер части нельзя подменить публичным write/default-context boolean; меняет их существующий штатный split под private object context. Группу с историей физического продолжения нельзя удалить. Native unreserve остаётся доступным для ошибочного draft предыдущей версии. Другие группы/обычные складские операции и последовательные независимые MO не блокируются.

Для B03-QTY01 существующий `_get_operation_product_quantity_source` возвращает размер неизменного assignment scope в штуках; compute получает дополнительную зависимость от выбранных ID. Native qty_line, изготовленные количества, Stock и результаты QC **не меняются**. Нет новых моделей, полей, групп, кнопок или SQL-миграции.

## Автоматические проверки и критическое ревью .71

* RED:2 новых source negative tests воспроизводят reuse после выпуска и подмену family на .70. GREEN:reserve/pick отклонены до движения; заранее сохранённый неверный draft не проводится прямым `_action_done`, но штатно снимается; другой ещё не обработанный ID проводится. Подмена/удаление group и сброс sequence запрещены, unrelated group удаляется.
* Полная native Stock/MRP регрессия **122/0/0**:60unit+29C-authority+33A/B/C, source bodies89 AST-идентичны адаптеру.21 model files byte-identical;19 actual QC/matrix/quantity methods, включая4 существующих display methods. **57purePASS**, **22 concurrentPASS**:прежние19 повторены плюс3 новых family-selection races.
* Новые гонки:два backorder одновременно отвергают ранее обработанный ID; борьба за один свободный ID даёт только одного победителя; разные ID получают разные реальные native строки и резервы. Итог isolated fixture:physicalStock5/reserved2/available3/Q0, пять исходных ID. Это проверка параллельного подбора/резерва, **не Enterprise parallel MRP posting**.
* Полный concurrent posting в declared EE-адаптере остановлен native quarantine guard: отсутствует лицензированный quality_mrp hook. Токен бизнес-операции в рабочие потоки не подставлялся; guard не ослаблялся. Складская часть отдельных source tests и реальный browser partial/posting проверяются отдельно.
* `native-family71-red.log`, `native-family71-final.log`, `family-concurrency71.json`, `recheck71-*.log`, `validation-71.json`, `pure71-*.log` находятся в `output/quality-compliance-20261201/`. Полный Enterprise ORM BLOCKED; адаптер не является его заменой.

Ревью отдельно проверило metadata bypass через удаление группы, повторное native проведение и сохранение независимого same-ID handoff. Stock/quarantine executor, C-G01, PASS/FAIL, ACL/группы, ShopFloor и deployment workflow не менялись. Новая защита использует штатную family-связь, не предполагаемый порядок физических деталей. Исторические документы не мигрируются.

После публикации .71:один Apps Upgrade и installed_version; на том же16528 повторить отказ283, выбрать284, закончить native MO и его QC, сверить реальные quants/ID/движения. Проверить computed count1 для662/663 при originalMO5. Отдельный serial/SN browser цикл остаётся следующим требованием B; аппаратное оборудование и два различных C-пользователя не объявлятьPASS. После B продолжать согласованные MRB/A/D/E.
