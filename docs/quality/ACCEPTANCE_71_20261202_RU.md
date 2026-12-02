# Приёмка .71: backorder, назначенный scope и стандартные серийные номера

02.12.2026. Внутренний браузер Codex, staging, текущий пользователь64. Фактически установлена **17.0.2.71**, коммит `18f1b2d59435d5d16b077b6b2c944340fa7c63d5`. [Actions529](https://github.com/ERP-Ukraine/vataga/actions/runs/46844899282) success, ERP-UA4032 running. Один штатный Apps Upgrade; экспорт `installed-71.csv` подтверждает именно установленную версию. Изменений main/production/прав пользователей/других модулей нет.

## Повтор обнаруженных дефектов

| Проверка | Результат и фактические доказательства |
|---|---|
| B-FAMILY01: повтор обработанного ID в sibling backorder | **PASS:** [MO16528 CAB/MO/05331-002](https://vataga-staging.erpu.cloud/web#id=16528&model=mrp.production&view_type=form) отклонил283/0000271-002: «Цей фізичний ID уже оброблено в іншій частині цього дозамовлення». Stock operations оставались без строки; `browser-71-family-repeat-rejected.txt` |
| Правильное продолжение native backorder | **PASS:** явно выбран другой ещё не обработанный284/0000271-003, native raw move372770, quantity1. MO16528 done1; обе обязательные [QC666](https://vataga-staging.erpu.cloud/web#id=666&model=quality.check&view_type=form)/667PASS с тем же284. Выпуск CAB/INT/00106 quantity1. ID не создан заново |
| Сохранение истории и баланса | **PASS:** [unit284](https://vataga-staging.erpu.cloud/web#id=284&model=quality.production.unit&view_type=form) сохранил исходный MO16526, source316370, first release316371 и код QVU:a267ad49cd27447dae72bcc26889ac02. Текущая line316387; исходные658/659 и назначенные660/661 остаются в истории вместе с666/667. Lot2471: **Stock2/Q3/reserved0**, всего5. `browser-71-unit284-history.txt`, `browser-71-final-quants.txt` |
| B03-QTY01: назначено1 при исходном MO5 | **PASS:** [QC662](https://vataga-staging.erpu.cloud/web#id=662&model=quality.check&view_type=form) показывает1шт., исходный MO16526 остаётся5, исходная FAIL не меняется, собственные Alert89/disposition37/hold43905 сохранены. `browser-71-assigned-scope1.txt` |

## Реальный serial/SN сценарий

Создан **новый** товар12142 `AQC-C-TEST SERIAL71`, tracking=serial, B/C/unit opt-in. Тип отслеживания существующих товаров не менялся. Новая BoM1551 получена штатным копированием тестовой BoM1549; native копия создала отдельные операции146/147 и точки116/117 именно для нового товара. Исторические точки не редактировались.

1. [MO16530 CAB/MO/05333-001](https://vataga-staging.erpu.cloud/web#id=16530&model=mrp.production&view_type=form): planned2, actual1, SN2472/0000272. Native backorder [16531 CAB/MO/05333-002](https://vataga-staging.erpu.cloud/web#id=16531&model=mrp.production&view_type=form) quantity1 имел пустой SN, получил **другой** SN2473/0000273. Фактическое производство двух единиц раздельно, не одна serial line quantity2.
2. Первый номер: unit288/0000272-001, QC668FAIL и669PASS. Итог **Q1**, отпуск0; исходный FAIL сохранён. Второй номер: unit287/0000273-001, QC670/671PASS, release CAB/INT/00107 quantity1; **Stock1/reserved0**. `browser-71-serial-backorder-empty.txt`, `browser-71-serial272-Q1.txt`, `browser-71-serial273-stock1.txt`.
3. [Новый независимый MO16533 CAB/MO/05335](https://vataga-staging.erpu.cloud/web#id=16533&model=mrp.production&view_type=form), quantity1, явное «Продовжити обробку». Подбор дефектного288/SN272 **отклонён до движения**. Выбран287/SN273, raw move372781 quantity1. Установлен тот же SN273. Стандартное onchange предупреждает о существующем номере в Stock; после закрытия предупреждения штатное проведение успешно проверило фактическое потребление и завершило MO.
4. QC672/673PASS на **исходной** этикетке287, release CAB/INT/00108 quantity1. [Unit287](https://vataga-staging.erpu.cloud/web#id=287&model=quality.production.unit&view_type=form) сохранил code QVU:f40774bd8f1e495bbfbf9306e3e7d309, исходный MO16531, source316389, first release316390; current316393. В истории четыре QC670–673 и native consume/produce/release quantity1 того же SN. **SN273 Stock1/Q0/reserved0, SN272 Q1**: продолжение не удвоило запас.

Дополнительные ограничения источника действуют: попытка заменить товар в копии уже включённого поштучного MO отклонена; штатное дублирование done-MO с карантинными finished moves также отклонено существующим quarantine guard. Для нового источника использована обычная новая форма MO, без обхода. Неудачные попытки не проводили складских движений.

Артефакты serial: `browser-71-bad-serial-rejected.txt`, `browser-71-serial-native-warning.txt`, `browser-71-serial-continuation-done.txt`, `browser-71-serial287-final-trace.txt`, `browser-71-serial273-final-stock1.txt`, `browser-71-serial-qcp116.txt` в `output/quality-compliance-20261201/`.

## Границы результата

Срез B теперь имеет реальные браузерные доказательства lot-передачи через три MO, нового SKU с фактически потреблёнными родителями, native partial/backorder без повторного зачёта ID, стандартного serial, изоляции bad-ID и назначенного post-MO контроля (отчёты64–71). Это не означает завершение MRB/A/D/E.

Локальная .71:122 native Stock/MRP tests,57 pure,22 concurrency PASS; точные ограничения и RED→GREEN в предыдущем отчёте. Полный Enterprise ORM и Enterprise parallel posting остаются **BLOCKED**, адаптер ими не является. Native QUnit70 имел56 функциональных PASS и2 environmental teardown FAIL из-за neutralization banner/Cloudflare; чистый PASS runner не заявляется. JS в71 не менялся.

**BLOCKED:** отдельные C Master124/Executor125 и критическая инициация назначенным мастером — нет авторизованных сессий/ролей у64; разделение полномочий не отключалось. Аппаратный scanner/printer не проверены; использован ручной ввод существующих кодов. Фактическое списание C и разборка не выдаются за выполненные в этом срезе.

Следующая независимая согласованная работа: коллективный MRB на штатных Approvals, затем расширенный A, recall компонентов, D/Repair/E. Новая версия ради этого отчёта не создаётся.
