# Приёмка .75 и исправление RECALL-QC01 в .76

02–03.12.2026, только staging, текущий пользователь64. Кандидат .75 `78abbaec9f20d55d91009d59d90c7ff9de981df8`: [Deploy534](https://github.com/ERP-Ukraine/vataga/actions/runs/46954571116) success, ERP-UA4041 running. Apps Upgrade только quality_vataga выполнен; native Export `installed-75.csv` подтверждает latest и **installed_version17.0.2.75**.

## Фактическая браузерная приёмка

| Сценарий | Результат и доказательство |
|---|---|
| Новый набор тестовых документов | PASS: BoM1552 `AQC-C-TEST RECALL75 BOM 5FG 2RAW`, новый stockable lot-tracked компонент12144, один новый обязательный внутренний QCP120. Старые BoM/MO/QCP не изменены |
| Приход и фактическое потребление | PASS: [43921 CAB/IN/02765](https://vataga-staging.erpu.cloud/web#id=43921&model=stock.picking&view_type=form) done7 RAW lot2482; [16541 CAB/MO/05338](https://vataga-staging.erpu.cloud/web#id=16541&model=mrp.production&view_type=form) done5 FG lot2483, done raw consumption2 из того же lot2482. Native tracked consumption подтверждён штатно, без отрицательного остатка |
| Исходная QC | PASS: [QC00680/680](https://vataga-staging.erpu.cloud/web#id=680&model=quality.check&view_type=form),3 PASS/2 FAIL, результат FAIL и полная история сохранены после всех операций с RAW |
| Граница legacy и C | Этот MO — legacy с выключенным partial/C opt-in. Поэтому FG5 остаются в Q, и связанный Alert создан штатной кнопкой QC. Это **не** доказательство автоматического C Alert или browser FG3/2; соответствующий новый protected C 5/3/2 выполнен локальными интеграционными тестами, browser C Master≠Executor остаётся BLOCKED |
| Настройка расследования | PASS: [Alert97 QA00070](https://vataga-staging.erpu.cloud/web#id=97&model=quality.alert&view_type=form), отдельная причина, actual consumption line, назначенный инспектор64, frozen scope consumed2/free5/reserved0/QCP120. Поступление43921 показано как тот же native lot; отсутствие доказанной allocation цепочки явно обозначено, связь с поставщиком не выдумана |
| MRB | PASS: существующая тестовая team43/category36 с одним обязательным64; [request2110/v1](https://vataga-staging.erpu.cloud/web#id=2110&model=approval.request&view_type=form) pending→собственный approve64→исполнение отдельной командой. Два разных voters не имитировались |
| Изоляция | PASS: [43922 CAB/INT/00113](https://vataga-staging.erpu.cloud/web#id=43922&model=stock.picking&view_type=form) done5 RAW lot2482 изCAB/Запаси161 вQ357; создана [QC00681/681](https://vataga-staging.erpu.cloud/web#id=681&model=quality.check&view_type=form), связанная с Alert97/request2110/43922, ровно5 обязательных образцов |
| Незавершённые образцы | PASS: попытки PASS при0/5 и4/5 отклонены с «Заповніть візуальний контроль для всіх зразків», QC остаётся pending, выпуска нет |
| Полный PASS | PASS:5/5, QC681 PASS. До отдельного выпуска native quants показывают **Q357=5, Stock161=0, reserved0**. PASS сам не перемещает RAW |
| Неизменность результата | PASS: штатная кнопка Fail после завершённого PASS отклонена: «Початковий результат компонентної QC зберігається». Матрица и PASS не переписаны |
| Отдельный выпуск | PASS: [43923 CAB/INT/00114](https://vataga-staging.erpu.cloud/web#id=43923&model=stock.picking&view_type=form) done5 изQ357 вStock161; final lot2482 native quants **Stock5/Q0/reserved0**. Native traceability содержит приход7, исходный расход2 и отдельную изоляцию5; исходный расход не восстановлен |
| Enterprise factory при выпуске | **FAIL RECALL-QC01:** native release43923 дополнительно создала незавершённую QC00682, не входящую в согласованный scope. Проверенные RAW5 выпущены по QC681 PASS, но лишняя pending QC создаёт противоречивую историю и должна быть устранена в следующем кандидате |
| Повторы/direct RPC/конкуренция | Локально PASS: нет второго движения, подмена metadata/default context отвергается, реальные PostgreSQL races. UI после операции не предлагает повторный выпуск. Прямые RPC из browser runtime не использовались и browser-RPC PASS не заявляется |

## Дефект RECALL-QC01

Воспроизведение: native MRB isolation→полная QC681 PASS→отдельный выпуск43923→smart button «Перевірки якості» показывает **QC00682/Зробити**. Стандартный `complete_partial_production_release` намеренно заменяет context на минимальный private Stock context. В .75 фабрика компонентных QC распознавала только собственный recall context и прямую isolation move link; release проходит по `quality_held_move_id`, поэтому native Quality создавала дубликат.

В .76 закрытый фильтр распознаёт существующий unforgeable Stock token и фактическую protected held-source link. Stock executor, quantity planning, QC PASS/FAIL, права, группы, workflow и обычная Quality factory не меняются. Обычный внешний context, включая поддельное значение True, не отключает native QC. Native Stock context для обычного receipt также не подавляется.

Новый source test воспроизвёл RED на .75: generated `[[551]]` вместо `[[]]`. Тест использует настоящий Stock executor и симулирует только отсутствующий лицензированный factory hook; это объявленная граница, не полная Enterprise ORM. Финальные проверки .76 и повторная приёмка на новом документе добавляются после выполнения. QC682 и старые тестовые документы не удаляются и не переписываются ради PASS.

**Финальные локальные проверки .76 — PASS:**175 upgrade и175 clean install,72 pure,47 PostgreSQL races;31 actual model modules и142 AST-identical source test bodies. Изолированный запуск17 тестов на старой race-базе имел1 fixture error из-за CAB без incoming location; на чистой upgrade75→76 и новой76 базе все175 прошли. Это не дефект приложения, адаптер не скрывает границу EE. Складские методы B/C, Shop Floor, права и workflow byte-unchanged. В .76 нет новых полей, моделей или ACL и нет data migration; требуется штатный Apps Upgrade только quality_vataga для подтверждения версии. Публикация и реальная повторная приёмка76 — PENDING.

Локальные/browser artifacts: `output/quality-compliance-20261201/browser-75-*`, `native-recall76-QC01-RED.log`. Full EE ORM, аппаратный сканер, отдельные сессии124/125 и два независимых browser voters остаются BLOCKED; новые D/repair/E не закрываются этим исправлением.
