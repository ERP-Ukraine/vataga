# Приёмка .69: назначенный контроль после закрытия MO

02.12.2026, только staging, текущая сессия64. Коммит **b4eec959d28fa4af69a77fa1e1897f74d3b93a57**. [Actions527](https://github.com/ERP-Ukraine/vataga/actions/runs/46835867525) success, ERP-UA4029 running. Один штатный Apps Upgrade; Apps CSV `installed-69.csv` подтверждает **installed_version17.0.2.69**, state installed. Main/production, другие модули и группы пользователей не изменялись.

## Реальные бизнес-операции

| Сценарий | Результат / конкретное доказательство |
|---|---|
| Явное назначение после трёх MO | PASS: из тестового [MO16525 CAB/MO/05329](https://vataga-staging.erpu.cloud/web#id=16525&model=mrp.production&view_type=form) создано назначение инспектору64 на существующий unit279/0000270-001; новые QC656/657, все обязательные QCP112/113 |
| Чужой bad-ID | PASS:281/0000270-003 отклонён до движения; wizard не включил его. `browser-69-assignment-foreign-rejected.txt` |
| Назначение без движения / запрет раннего PASS | PASS:QC656 requested, Stock1/Q2. «Проходження» до изоляции отклонено: сначала стандартное перемещение. `browser-69-request656-no-move.txt`, `browser-69-before-isolation-pass-rejected.txt` |
| Изоляция конкретного ID | PASS: [43898 CAB/INT/00097](https://vataga-staging.erpu.cloud/web#id=43898&model=stock.picking&view_type=form), native done Stock161→Q357,1шт, same lot2470 |
| Pending второй обязательной QC | PASS:656PASS/657none, фактический quant lot2470 Stock0/Q3/reserved0. Нового disposition/release нет. `browser-69-pending-quant-Q3-stock0.txt` |
| Все назначенные PASS | PASS:после656+657PASS [disposition34](https://vataga-staging.erpu.cloud/web#id=34&model=quality.production.disposition&view_type=form), проверено1/выпущено1/held0. [43899 CAB/INT/00098](https://vataga-staging.erpu.cloud/web#id=43899&model=stock.picking&view_type=form) Q→Stock1. Общая партия2470 вновь Stock1/Q2/r0 |
| Неизменная физическая идентичность | PASS:[unit279](https://vataga-staging.erpu.cloud/web#id=279&model=quality.production.unit&view_type=form), тот же QVU:038df3d863a746f28eece4bba0aed0c9, первоначальный MO16523, source316357, первый release316358; текущий316369.8 sample историй650–657; добавились native00097/00098, старые6QC сохранены. `browser-69-unit279-full-history.txt` |
| Новое фактическое производство5 | PASS:[MO16526 CAB/MO/05330](https://vataga-staging.erpu.cloud/web#id=16526&model=mrp.production&view_type=form), отдельный новый operation-only тест, lot2471/0000271. Native Manufacture All после штатного подтверждения отсутствия компонентов, quantity5. Original QC658/659 всеPASS, B1 выпустил5 |
| Новое назначение всех5 после исходного выпуска | PASS:QC660/661, причина AQC-C-TEST, инспектор64. Пять существующих ID282–286/0000271-001…005, прежние коды. [43901 CAB/INT/00100](https://vataga-staging.erpu.cloud/web#id=43901&model=stock.picking&view_type=form), пять отдельных native строк по1шт Stock→Q |
| Частичный FAIL / pending | PASS:6603PASS+2FAIL(004/005),661none; Alert88 создан автоматически, весь lot2471 Q5/Stock0/r0. `browser-69-qc660-fail-pending-second.txt`, `browser-69-mixed-pending-Q5.txt` |
| Обратный порядок ID и частичный выпуск | PASS:661 сканирует005…001; FAIL строки1/2 относятся к тем же005/004, а не к номерам строк660. После обеих QC [disposition36](https://vataga-staging.erpu.cloud/web#id=36&model=quality.production.disposition&view_type=form)5/3/2. Native CAB/INT/00101 выпустил3. Реальные quants lot2471 Stock3/Q2/r0. `browser-69-disposition36-mixed.txt`, `browser-69-mixed-quant-stock3-Q2.txt` |
| Дедупликация и правильный C-остаток | PASS:единственный [Alert88](https://vataga-staging.erpu.cloud/web#id=88&model=quality.alert&view_type=form), обе660/661FAIL и исходные отклонения с физическимиID; собственный disposition36, проверено5/released3/held2/disposed0. Исходные658/659 остаютсяPASS |
| Назначение имеющихся ответственных | PASS:64 штатно назначил Master124 и Executor125 с обязательной причиной; immutable event «Призначення», actor64,02.12 10:06:19. `browser-69-alert88-assigned-124125.txt` |
| Ordinary confirmation/execution и critical escalation | BLOCKED:64 не имеет узких C Master/Executor; действия недоступны.124/125 не авторизованы. Группы/учётные записи не менялись, ограничения не обходились.120 native tests включают separate actors, dual-role отказ, critical и C-G01; это не browser PASS |
| AllFAIL assigned / несколько разных назначений одного MO/lot | PENDING:продолжить на исправленном кандидате, не выдавать локальный allFAIL за браузерный |
| D actual unbuild/sort | OPEN, не реализовано; .69 лишь сохраняет существующую заявку без движения. Browser подтверждение заявки всё ещё требует допустимого C-участника |
| Serial/continuation backorder | Native Stock/MRP PASS; отдельный Enterprise UI ещё PENDING |

Коды новой партии прочитаны из стандартных карточек, `units69.json`. Текст вводился вручную через штатный barcode wizard: **это не проверка аппаратного сканера/принтера**. Браузерные артефакты: `output/quality-compliance-20261201/browser-69-*`. Подробные локальные ограничения и120/57/19: [кандидат69](ASSIGNED_INSPECTION_69_20261202_RU.md).

## Найденные дефекты и следующий исправленный кандидат

1. **B03-NAV01, FAIL:** smart button «Окремі перевірки» фильтрует `quality_assignment_state != False`, состояние есть только у корня. Дочерняя обязательная657/661 создана, блокирует выпуск, но отсутствует в этом списке. Воспроизведено на MO16525;660/661 повторно доступны через стандартный общий список QC. Исправление: фильтр по `quality_assignment_root_id != False`, регрессия полного набора обязательных QC. Нового реестра/кнопки нет.
2. **B03-MATRIX01, FAIL:** после закрытия сканера и завершения QC серверные результаты сохранены, но старый компонент обновляет данные только при смене `resId`. На том же QC показаны старые НЕ ЗАПОВНЕНО/без ID до reload. После reload реальные PASS/ID видны, складские проверки не обходились. Исправление: штатный Odoo `useRecordObserver` вычисляемого JSON token; свежие данные при reload того же record, защита от позднего ответа предыдущей загрузки. QUnit должен проверять внешнее сканирование при неизменном QC-state и данные послеPASS/FAIL.
3. **B03-SCAN01, FAIL usability:** вход в сканер новой дочерней QC до открытия «Показники» отказывает из-за ещё не сформированной автоматической матрицы. После вкладки работает. Исправление: тот же существующий `_prepare_automatic_measurement_samples` при открытии scanner после проверки инспектора; никаких новых ID и правил PASS.
4. **B03-ALERT01, FAIL:** новый assigned Alert88 содержит backend product_id и корректные MO/lot/disposition, но пустой стандартный верхний `product_tmpl_id`. Первоначальный C уже заполняет обе связи; новый assigned create должен повторить этот контракт. Исторические Alert не мигрируются; новую автоматическую запись проверить отдельно.

Складская часть .69 в проверенных сценариях PASS, но B03 целиком пока не принят из-за этих дефектов. Исправления объединяются в логический кандидат .70, затем автоматические/конкурентные проверки, staging Apps Upgrade и повторная браузерная приёмка. Следующие MRB/A/D/E этим отчётом не закрываются.
