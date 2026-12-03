# Промежуточный аудит quality_vataga после .63

**Дата: 03.12.2026, Europe/Kiev. Разработка приостановлена по указанию заказчика.**

На staging установлена **17.0.2.78**, опубликованный коммит [d8f2cfadd](https://github.com/ERP-Ukraine/vataga/commit/d8f2cfaddcda6a945ce91807a2a17cfd58344a9b). Полное соответствие двум схемам и презентации **не достигнуто**. Основной B работает в проверенных lot/SN/partial/backorder/continuation сценариях; C требует ролевой приёмки и проверки маршрута без настроенного коллективного MRB. D реализован для ограниченного доказанного физического состава, но не принят полным браузерным циклом. Ремонт, замена компонента и уведомление закупщика о дефиците отсутствуют.

В ходе аудита подтверждён дефект стандартной детализации складского выпуска. Дополнительно выявлены два конфликтующих маршрута совместимости: единоличный совет для ненастроенной команды и старая разборка с прямым возвратом компонентов в Stock. Они не должны считаться выполнением новых требований MRB/D. Наличие этих маршрутов подтверждено кодом; их новое складское исполнение на staging в этом аудите не выполнялось.

После команды на паузу функциональный код, тесты и manifest не изменялись; новых версий, коммитов, push, deploy или Apps Upgrade не было. Подготовлены этот отчёт, ссылка на него в единой матрице и локальные доказательства чтения. Существующие изменения сохранены. `main`, production, права пользователей и рабочие документы не изменялись.

## 1. Проверенный срез репозитория и окружения

| Объект | Фактическое состояние |
|---|---|
| Checkout | `C:\Users\Vadim\.codex\worktrees\quality-incoming-stage-a\vataga`, локальная ветка `codex/quality-incoming-stage-a` |
| HEAD / локальный `origin/staging` | `d8f2cfaddcda6a945ce91807a2a17cfd58344a9b` / тот же SHA |
| GitHub `staging` | Повторное чтение GitHub commit API вернуло тот же SHA. Это проверка удалённой ветки, а не только кеша remote-tracking |
| Установленная версия | Свежий штатный CSV Apps: `quality_vataga`, статус «Встановлено», **Встановлена версія=17.0.2.78**. Файл `audit-installed-78.csv`. Поле «Остання версія» само по себе доказательством установки не считалось |
| Последний deploy | [Deploy to Staging №537](https://github.com/ERP-Ukraine/vataga/actions/runs/47062357028), все шаги success; job144100732339. В логе ERP-UA build4044 на шаге 13/60 перешёл в running. Это результат последнего deploy, а не новое обращение к серверной панели |
| Workflow | `.github/workflows/deploy-staging.yml`: push в staging → `./deploy-erpu-saas.sh staging1`. В диапазоне .63→.78 workflow/deploy script не менялись |
| Локальный manifest | `extra-addons/quality_vataga/__manifest__.py`: **17.0.2.78**; версии .79 нет |
| Незакоммиченный функциональный код до паузы | `models/production_release.py`: 20 добавленных строк `copy_data`; `tests/test_quality_check_measurement_matrix.py`: 43 строки, два теста. Всего **63 строки в двух файлах**. Это незавершённое исправление дублирования MO, не часть установленной .78 |
| Локальные артефакты | Существующий untracked `output/` сохранён: CSV, DOM, локальные адаптеры, журналы и конкурентные проверки. Он не был включён в опубликованный кандидат |
| Текущая сессия | Только профиль 64. В административной форме повторно подтверждены Stock/Quality/Manufacturing Administrator; обе узкие группы C Master и Executor **выключены**. Их включение не выполнялось |

Отдельный факт истории ветки: между .63 и .69 находятся также коммиты другого модуля `a0f2dbd3d` и `31f02535e` (`approvals_purchase_vataga`). Они уже присутствуют в общей истории staging; нельзя описывать весь диапазон .63→.78 как изменения исключительно quality_vataga. Аудит и текущий незакоммиченный код этот модуль не меняли.

### Сохранённый WIP

До паузы начато узкое исправление штатного Duplicate завершённого B-MO: автоматически копируемое готовое движение должно получить обычное назначение нового черновика вместо карантинного назначения старого проведённого движения. Explicit quarantine commands по-прежнему отклоняются; native backorder с собственными commands не должен менять поведение.

Новый RED на чистом публичном контексте воспроизвёл тот же quarantine UserError (`native-copy79-RED3.log`); целевой GREEN прошёл. Уже запущенный до паузы полный прогон завершился **209 PASS, 0 FAIL, 0 ERROR** (`native-copy79-all209.log`). Названия журналов содержат `79`, но это только имена локальных артефактов: **версии, коммита или публикации .79 не существует**. WIP не имеет clean-install, новых конкурентных или браузерных доказательств и не считается принятым исправлением.

## 2. Первичные требования и правила оценки

Повторно просмотрены **обе исходные картинки целиком** и **все 7 страниц исходного PDF**. Текст PDF повторно извлечён штатным pypdf; просмотрены также изображения страниц. SHA256 PDF: `15145a29880193054320cf94ff697c7f2396dc3aa1eac67fe46b7ba2fcc2fa62`.

- F-A: исходная схема входного контроля, `codex-clipboard-c201a978-eee8-4e1a-9546-214ac646d974.png`.
- F-B: исходная схема межоперационного контроля, `codex-clipboard-c26f8875-1054-4795-ae1a-4058418a6c20.png`.
- P1–P7: `C:\Users\Vadim\Downloads\Міжопераційний контроль якості презентація.pdf`.
- T: актуализированное ТЗ из вложения `4c3e63ce-2306-407f-8ebf-9b328b3eee5d/Вставленный текст.txt` и последующие прямые уточнения заказчика от 01.12.

Согласованные уточнения имеют приоритет над буквальным чтением картинки: сохраняется общий lot, гасится индивидуальный ID; история связей компонентов не удаляется; ordinary Master≠Executor; critical исполняет назначенный участник совета со Stock User; все обязательные согласующие одной версии должны проголосовать; конструктор/GQAR/оба задаются настройкой; пополнение — mail.activity закупщику о реальном непокрытом дефиците, без автоматического PO. CAB и новые явно включённые документы остаются согласованной границей; остальные склады не включаются молча.

Статусы реализации:

- **IMPLEMENTED** — требуемое поведение присутствует в опубликованном коде в указанной согласованной области. Это не синоним полной приёмки.
- **PARTIAL** — реализовано подмножество требования, есть существенная функциональная или интеграционная граница.
- **MISSING** — управляемого требуемого маршрута нет; наличие стандартного приложения Odoo не считается его интеграцией.
- **CONFLICT** — сохраняется исполнимый маршрут, расходящийся с актуальным требованием.

Отдельная шкала проверок: **PASS / FAIL / BLOCKED / NOT TESTED**. Исторический PASS конкретной версии не превращается в повтор всего сценария на .78. «Чтение» ниже означает сверку сохранённого результата, а не новое складское исполнение. Безопасный запрет неподдержанного случая не является его функциональной реализацией.

## 3. Что реализовано после 17.0.2.63

| Версия / коммит | Конкретное изменение | Доказательства и границы |
|---|---|---|
| [.64 /54b8a2921](https://github.com/ERP-Ukraine/vataga/commit/54b8a2921412a097fb61c754a50033a831396c13) | Подбор, резервирование и фактическое потребление по unit IDs на native move lines; новый SKU с новыми IDs и явными фактически потреблёнными родителями; удержание до полноты происхождения | `ACCEPTANCE_64_20261201_RU.md`: MO16519, raw372729, ID274/275; ошибочный backorder затем исправлен в 65 |
| [.65 /f14cebe4c](https://github.com/ERP-Ukraine/vataga/commit/f14cebe4ca4497120cb4d295652481663a35befd) | Допущена только пустая начальная native trace-связь новой backorder-строки, без ослабления непустых/default/nested команд | MO16520 actual2 +16522 backorder1; две партии родителей; выбранные IDs не наследуются. `ACCEPTANCE_65_20261201_RU.md` |
| [.66 /d65ee9577](https://github.com/ERP-Ukraine/vataga/commit/d65ee9577) | Явное продолжение той же физической детали через самостоятельный MO: тот же ID, code, lot и исходная история; реальные consume/produce lines | `PHYSICAL_HANDOFF_66_20261201_RU.md`; UI-дефекты исправлены 67–68 |
| [.67 /4e2c3401f](https://github.com/ERP-Ukraine/vataga/commit/4e2c3401f) | Сохранение подготовленного self-SKU input при штатном MRP onchange/web_save | `ACCEPTANCE_67_20261201_RU.md`, затем чистый повтор на новом MO в 68 |
| [.68 /e7e22e2e1](https://github.com/ERP-Ukraine/vataga/commit/e7e22e2e1c76c845ac5423e52a33286768473c49) | Native WO linker вызывается до фиксации ID; завершена цепочка трёх MO с одним физическим ID и частичным FAIL | MO16523→16524→16525; QC650–655, lot2470: Stock1/Q2, без удвоения. `ACCEPTANCE_68_20261201_RU.md` |
| [.69 /b4eec959d](https://github.com/ERP-Ukraine/vataga/commit/b4eec959d) | Отдельный назначенный post-MO контроль: существующие IDs, собственный QC-scope, native Stock→Q→Stock, все обязательные QCP, отдельный C-остаток, исходные QC не меняются | MO16526/QC660–661, Alert88/disp36. `ACCEPTANCE_69_20261202_RU.md` |
| [.70 /8d4af703e](https://github.com/ERP-Ukraine/vataga/commit/8d4af703e81f7dcca7a624afb99f22f286bdcb85) | В навигации видны все обязательные assigned QC; свежая матрица после scanner на той же QC; scanner сам готовит матрицу; заполнен стандартный товар assigned Alert | QC662/663 на 1 при MO5; собственный Alert89. Найден B-FAMILY01, исправлен 71 |
| [.71 /18f1b2d59](https://github.com/ERP-Ukraine/vataga/commit/18f1b2d59435d5d16b077b6b2c944340fa7c63d5) | Запрет повторного зачёта одного ID в sibling backorder; защита family/group/sequence; отображение фактического назначенного количества | MO16528 отказ 283→правильный 284; отдельный native serial/backorder/continuation с SN2472/2473. `ACCEPTANCE_71_20261202_RU.md` |
| [.72 /fee27dd92](https://github.com/ERP-Ukraine/vataga/commit/fee27dd92aaa242021f74ee621e9362f410a9840) | Native Approvals для настроенной MRB-команды: все обязательные голоса, version/snapshot, отказ с причиной, отзыв/доработка, смена политики аннулирует разрешение; история неизменна | Alert91/request2102–2104, scrap3852 из Q; Alert92 policy invalidation. Браузер только один реальный обязательный voter64; опциональное включение оставляет GAP |
| [.73 /bb936c475](https://github.com/ERP-Ukraine/vataga/commit/bb936c475) | Входные количественные claims для return/scrap/other, защита занятого остатка, отмена с причиной, native stock.scrap из входного Q, расширен материальный баланс | Hold24: received5=return3+scrap2+Q0; исходный QC675FAIL. `ACCEPTANCE_73_20261202_RU.md` |
| [.74 /1c32fd98b](https://github.com/ERP-Ukraine/vataga/commit/1c32fd98b), [8e37b766c](https://github.com/ERP-Ukraine/vataga/commit/8e37b766c) | Входной deviation через стандартные Approvals: конструктор/GQAR/оба; точный bad-claim, отказ освобождает выбор, исходный FAIL сохраняется. Исправлено Enterprise-наследование approver subview после первого неуспешного build | Hold25/lot2480: good3 + approved deviation1 + scrap1; lot2481 GQAR-only2. Два разных согласующих в браузере BLOCKED. `ACCEPTANCE_74_20261202_RU.md` |
| [.75 /78abbaec9](https://github.com/ERP-Ukraine/vataga/commit/78abbaec9f20d55d91009d59d90c7ff9de981df8) | MRB-расследование партии компонента от actual raw consumption; native isolation свободного CAB-остатка, отдельные обязательные QC; доказанные receipt links отделены от кандидатов поставщика | Receipt43921 RAW7, расход 2, изоляция 5; QC681PASS. Выявлена лишняя pending QC682 на выпуске |
| [.76 /320c25733](https://github.com/ERP-Ukraine/vataga/commit/320c2573398692174f084a18ca707ff46fd5a2a7) | Устранена лишняя native QC только на принадлежащем recall-release; обычная Quality factory не выключается | Новый MO16543/Alert98/request2111; QC684PASS при 685pending держит Q3; после обеих PASS release43925qty3 без лишней QC. Историческая 682 сохранена |
| [.77 /02b9f512d](https://github.com/ERP-Ukraine/vataga/commit/02b9f512dd861e91e23a04f01e9441d0d8c7fde6) | Один потреблённый parent-ID нельзя приписать двум новым изделиям одного MO; непересекающееся полное покрытие родителей перед выпуском, историческая неоднозначность удерживается | MO16545: parent289→child295 повторно отвергнут; правильный 290→295 дал один release2. `PHYSICAL_PARENT_FIX_77_20261203_RU.md` |
| [.78 /d8f2cfadd](https://github.com/ERP-Ukraine/vataga/commit/d8f2cfaddcda6a945ce91807a2a17cfd58344a9b) | Native частичная разборка C-bad IDs с точным составом, unbuild claims/cancel, защищённые D inspection/defect zones, собственные QC, сортировка standard picking, окончательный scrap компонентов; terminal FG IDs и история сохранены | 207 local regression,204 clean install,104 pure,7 новых races. В браузере новый B/C 5/3/2 выполнен, положительный D-цикл BLOCKED по C-ролям. Смешанный scrap/unbuild и произвольный обычный raw-состав не реализованы |

Root Cause gate и исходная физическая identity/печать были введены **до .63** (.59–.62), поэтому их нельзя считать новыми достижениями диапазона 64–78. Они сохраняются и входят в актуальную матрицу.

## 4. Актуальная матрица соответствия

Идентификаторы A01–X08 сохранены из единой матрицы 01.12. Старые столбцы «реализация .58» больше не являются текущей оценкой. Указанный код расположен в `extra-addons/quality_vataga/`. Сокращения доказательств: **L78** — опубликованный локальный 207/204/104 набор; **BR78** — реально выполненные до паузы новые операции .78; **R03** — чтение при этом аудите 03.12; **BR64–77** — конкретные прежние браузерные отчёты. Ролевые/EE/hardware ограничения вынесены в раздел 5.

### A. Каждый путь входной схемы

| ID / источник | Требование | Реализация и статус .78 | Проверка / что осталось |
|---|---|---|---|
| A01 F-A поступление→Q | Автоматический карантин контролируемого CAB incoming | **IMPLEMENTED** — `incoming_stock.py:IncomingMove`, `incoming_hold.py` | L78; BR73/74 реальные receipt. Не расширять другие склады |
| A02 F-A блокировка | Не резервировать/потреблять до решения | **IMPLEMENTED** — `stock_quarantine.py`, incoming quant/move guards | L78 негативные; Q/reserved0 в BR78/R03. Общий запрет возврата из virtual scrap отдельно E02 |
| A03 F-A выборка | Размер и критерии в QCP, без плана нет auto-release | **IMPLEMENTED** — `incoming_quality.py:_start_checks/_sampling_passed` | L78, прежняя A-приёмка; на .78 новый полный sampling-cycle NOT TESTED |
| A04 F-A OK→Stock | Все обязательные PASS разрешают приёмку | **IMPLEMENTED** — `_sampling_passed`, hold `_execute` | L78; исторический A PASS. Свежий R03 — чтение завершённого FAIL-случая, не новый PASS-cycle |
| A05 F-A выявлено→Alert | Авто Alert и удержание FAIL, без дублей | **IMPLEMENTED** — `_record_failure_alert`, unique hold | L78; QC678/679 и связанные Alert, R03 |
| A06 F-A быстрое | Возврат поставщику без обязательного 100%контроля | **IMPLEMENTED** — `_return_supplier`, original returned move | Ранее реальный return; L78. На .78 заново не исполнялся |
| A07 F-A суцільний | Фиксировать good/bad после сплошного контроля | **IMPLEMENTED** — hold `_inspect`, immutable inspection | BR73/74, R03 hold25 good3/bad2/author/reason |
| A08 F-A good→Stock | Частично принять пригодное | **IMPLEMENTED** — hold `_execute('release','good',...)` | BR74 transfer43916qty3, R03 история |
| A09 F-A разделение решений | Несколько действий одной bad-партии без пересечения | **PARTIAL** — `incoming_disposition.py`, claims return/scrap/deviation/other есть | L78; BR73/74; repair-claim/реальный ремонт пока отсутствуют |
| A10 F-A частичный возврат | Вернуть ровно выбранное, не закрыть оставшийся Q | **IMPLEMENTED** — claims и native return | BR73 return2+1, L78 |
| A11 F-A deviation | Конструктор/GQAR/оба, все назначенные обязательны | **IMPLEMENTED** — `incoming_deviation.py:_deviation_policy/_deviation_snapshot` | BR74 constructor-only и GQAR-only; два разных voters browser BLOCKED, L78 PASS |
| A12 F-A отказ→выбор | Отказ с причиной, без движения, новый выбор | **IMPLEMENTED** — native refusal + отмена claim | BR74 request2107refused→2108fresh; прежний голос не перенесён |
| A13 F-A Інший | Обязательный комментарий и ручная обработка без фиктивного движения | **IMPLEMENTED** — disposition kind other | Local PASS; полный браузерный manual-claim lifecycle NOT TESTED на 78; сам по себе не освобождает запас |
| A14 F-A scrap | Списать доказанный bad из Q стандартным stock.scrap | **IMPLEMENTED** — incoming disposition `_execute` | BR73/74 scrap386/387; R03 hold25, Stock4/Q0/scrap1 |
| A15 F-A ремонт | Фактический Repair/Rework входного остатка | **MISSING** — native repair.order не связан с hold/claim | Нужны scope, реальная операция, полномочия, запрет параллельного return/scrap |
| A16 F-A ремонт→QC | Новая управляемая проверка после ремонта | **MISSING** — свободный `action_open_quality_recheck` закрыт | Отдельный post-MO B не заменяет repair→QC |
| A17 F-A recheck OK | Выпуск проверенной отремонтированной части | **MISSING** | Нужна новая попытка QC + точный held-scope без повторного прихода |
| A18 F-A повтор FAIL | Возврат к выбору, сохранение обеих QC | **MISSING** | Нужен цикл repair/recheck/decision, исходный FAIL неизменен |
| A19 F-A баланс | received=accepted+returned+scrapped+held, claims⊂held | **IMPLEMENTED** для существующих ветвей — `_compute_balances`, `_available_incoming_quantity` | BR74/R03:5=4+0+1+0; repair ещё не включён |
| A20 F-A интерфейс | Работа из native receipt,4 показателя, детали отдельно, incoming Alert без production board | **IMPLEMENTED** основной A-UI — `incoming_ui.py`, incoming views/guards | R03 hold25 и связанные документы. Исполнение по-прежнему требует Quality+Stock, это согласованное неизменённое ограничение |

### B. Производство, матрица и физическая идентичность

| ID / источник | Требование | Реализация и статус .78 | Проверка / что осталось |
|---|---|---|---|
| B01 F-B/P2 | Встроенная операция ВТК и Shop Floor | **IMPLEMENTED** — QC quantity/registration + native WO | BR78 родитель 16548 и сборка 16549, реальные регистрации 5 и завершение WO |
| B02 F-B/P2 | Матрица на фактический закрытый MO | **IMPLEMENTED** — posted source/automatic samples | BR64–78; нет второго производственного прихода |
| B03 P2 | Отдельная назначенная post-MO QC ВТК/советом | **IMPLEMENTED** — `production_assigned_inspection.py`, `production_assigned_case.py` | BR69–71: scope1 при MO5, несколько обязательных QC/assigned cases; не свободное копирование результата |
| B04 F-B количество предыдущей операции | Явная передача фактически полученных деталей | **IMPLEMENTED** — `production_unit_continuation.py` + native consumption | BR68 три MO; BR71 serial continuation; no sample-index mapping |
| B05 P2 | Общий lot+уникальный suffix | **IMPLEMENTED** — `production_unit.py`, SQL unique/locks | BR78 parent296–300/newFG301–305, общий lot каждой номенклатуры |
| B06 P2 | Физическая деталь жёстко связана со строкой матрицы | **IMPLEMENTED** — sample.unit_id/check-unit unique | BR78 одинаковые ID в двух QC с обратным порядком; L78 |
| B07 P2 | Этикетка/QR/reprint без новых ID | **IMPLEMENTED** программно — QWeb/barcode report | BR61–63 PDF/reprint; hardware BLOCKED, новый физический оттиск NOT TESTED |
| B08 T/операции | Тот же ID той же детали; новый SKU новый ID и actual parents; backorder без дублей | **IMPLEMENTED** — continuation/stock identity, parent partition77 | BR65/68/71/77/78. Штатный Duplicate MO имеет отдельный дефект COPY01 |
| B09 P3 | Quick Pass только конкретной физической детали | **IMPLEMENTED** — native barcode mixin + `bind_production_unit` | BR78 ввод реальных кодов через мастер; hardware не тестировался |
| B10 P3/T | Повторный/неизвестный scan | **IMPLEMENTED** — идемпотентность, scope/identity guards | Local negative; прежние B browser repeats; на 78 не все альтернативы повторены |
| B11 P3/T | Чужая партия/операция отклоняется | **IMPLEMENTED** — unit scope/company/product/source | Local; BR64/77 bad/непотреблённый parent rejection |
| B12 P6/P7 | Нельзя использовать погашенный/потреблённый/bad-ID | **IMPLEMENTED** в идентифицированном CAB-подборе — `_check_stock_selection` | Local D terminal tests; BR64/71/77 consumed/bad denied. Все возможные virtual-return пути отдельно E02 |
| B13 P3 | Quick Pass не заполняет обязательные измерения | **IMPLEMENTED** — обычная validation matrix/ZVT сохранена | Local numeric pending/FAIL; end-to-end с аппаратным scanner BLOCKED |
| B14 P3 | Ручные отклонения и история | **IMPLEMENTED** — measurement values/visual/snapshots | BR78 QC690: 3PASS2FAIL, read-only после завершения |
| B15 F-B/P3 allPASS | Полный выпуск good | **PARTIAL** по полной Stock-интеграции: количество выпускается правильно, picking detail defect REL01 | BR78 родитель 5PASS; L78. Исправить связь release move.line→picking |
| B16 F-B/P3 partial | Выпуск только доказанного good после всех mandatoryQC | **PARTIAL** по полной Stock-интеграции: B-план и баланс работают; REL01 открыт | BR78 disp46/release43928qty3, lot2487 Stock3/Q2; standard detail пустой |
| B17 F-B/P3 bad | Bad остаётся изолированным с тем же lot | **IMPLEMENTED** — Q guards/unit allocation | BR78/R03 bad304/305 в Q2, good301–303 в Stock3, reserved0 |
| B18 F-B/P3 allFAIL | Вся партия удерживается | **IMPLEMENTED** — conservative B planner | BR62/71 и полный FAIL legacy683; L78. Alert70 R03 Stock0/Q2 |
| B19 T | Pending обязательные образцы не выпускаются | **IMPLEMENTED** — pending_checks/pending_samples | BR69/75/76; L78. Нет выпуска по незавершённому scope |
| B20 P2/P3/T | Lot/SN не смешиваются, tracking не переключается | **IMPLEMENTED** в CAB scope | BR71 отдельные native SN/backorder; local D serial. Другие склады и собственники не добавлены автоматически |

### C. Изолятор, решение, MRB и расследование компонентов

| ID / источник | Требование | Реализация и статус .78 | Проверка / что осталось |
|---|---|---|---|
| C01 F-B/P4 | Автоизоляция и один канонический Alert | **IMPLEMENTED** — `_quality_ensure_production_case` и unique scope | BR78 Alert99/disp46, mandatoryQC690+691 без второго Alert |
| C02 P4 | MO/WO/lot/unit/измерения/отклонения в истории | **IMPLEMENTED** — immutable evidence + related QC/sample | BR78/R03:001–005, bad004/005, WO в 691, parent trace, initialFAIL690 |
| C03 P4 | Стандартные четыре Root Cause | **IMPLEMENTED** — native reason_id, без второго справочника | Существующие четыре значения установлены прежней UI-сверкой; gate до решения, не до авто Alert |
| C04 P4/T | Обязательная причина и freeze/audit решения | **IMPLEMENTED** — `_require_production_root_cause`, immutable event/snapshot | Local negative; причины первоначального расследования могут быть ещё неизвестны |
| C05 F-B/P5 | Мастер решает ordinary, другой назначенный склад исполняет | **IMPLEMENTED** — `production_case_authority.py` | Local separate actors/dual-role denied. Browser BLOCKED:124/125 нет сессий;64 не Master/Executor |
| C06 F-B/P5 | Заявка разборки не равна реальной разборке | **IMPLEMENTED** как разделение этапов; реальное D ограничено | Local Drequest no movement; R03 Alert74 всё ещё до подтверждения, не выполненная D-заявка |
| C07 F-B/P5 | Ручная critical escalation с причиной/выбранной командой | **PARTIAL** — Master-only escalation есть, коллективная политика команды необязательна | Browser C70 BLOCKED; MRB01 ниже |
| C08 P5/уточнение 01.12 | Единогласие всех обязательных участников одной версии | **CONFLICT** — настроенная команда реализована, ненастроенная уходит в single-approver super-route | `collective_mrb.py:161,251–287,289–300`; новый Alert99 team1 без category. Не исполнять новый critical без проверки этой границы |
| C09 P5 | Комментарии/отказ/пересмотр/история всех голосов | **IMPLEMENTED** настроенного MRB — native requests/approvers/revisions | BR72 requests2102/2103/2104, refusal/rework/policy; два разных browser voters BLOCKED |
| C10 P5 | MRB инициирует полный контроль подозрительных компонентов | **PARTIAL** — `component_recall*`, actual consumption→free CAB→QC | BR75/76 receipt7−consume2−consume2=free3; reserved/другие склады исключаются. Для обычного lot FAIL безопасно удерживает весь scope; дальнейшая полная обработка не завершена |
| C11 T | Учесть использованное, резерв, несколько складов | **PARTIAL** — исключения/доказательства сохраняются; consumed не восстанавливается | Local reservations/owner/package; reserved не снимается; полноценный downstream recall/multiwarehouse settlement отсутствует |
| C12 T | Только доказанный остаток 2 из 5, repeat не двигает good3 | **IMPLEMENTED** защищённого C — residual_scope, guards, uniques, locks | Local207, negative C-G01; BR78 Stock3/Q2 и отказ обычного unbuild. Положительное C-исполнение browser BLOCKED |

### D/E. Разборка, замена и окончательное выбытие

| ID / источник | Требование | Реализация и статус .78 | Проверка / что осталось |
|---|---|---|---|
| D01 F-B/P5/P6 | Native unbuild по подтверждённому решению только из Q | **PARTIAL** — `production_disassembly*` для C+unit proof | Local native unbuild2 и 1+1 PASS; положительный browser D BLOCKED; ordinary/raw/continuation/byproducts boundaries |
| D02 P6/T | Восстановить только фактически потреблённый состав | **PARTIAL** — точный parent partition/rawlines/recovery ceiling | Local multi-lot/SN PASS; обычные raw без unit IDs и состав после цепочки continuation пока не покрыты |
| D03 F-B/P6 | Физическая сортировка good/bad/pending по SKU/UoM/lot | **PARTIAL** — отдельные D QC, protected zones, B-planner, native picking | Local PASS; .78 browser positive не выполнен, generic raw не поддержан |
| D04 F-B/P6 good→Stock | Только проверенные компоненты доступны новым MO | **CONFLICT** глобально: новый managed D делает это, legacy `_unbuild_board_batch` возвращает прямо в Stock | Local managedD good реально потреблён новым MO. Старый исполнимый путь не эквивалентен новому; LEGACY-D01 |
| D05 F-B/P6 bad→scrap | Bad-компоненты в изолятор и standard stock.scrap один раз | **PARTIAL** — `production_disassembly_scrap.py` | Local PASS, original raw qty не увеличивается; browser positive BLOCKED |
| D06 P5/P6/T | Погасить индивидуальный ID разобранного изделия без удаления истории | **IMPLEMENTED** управляемого D — state unbuilt/terminal line | Local PASS; browser terminalD NOT TESTED из-за зависимого C BLOCKED |
| D07 P6 + уточнение | Общий lot остаётся у good3, удалять его нельзя | **IMPLEMENTED** — никакого unlink lot, гасится только unit | Local PASS. Это согласованное разрешение буквального противоречия презентации, а не CONFLICT |
| D08 P6 | Компонент после PASS независим от статуса плохого FG, история сохраняется | **PARTIAL** — managedD возврат старых componentIDs и native reuse | Local actual downstream consumption PASS; browser BLOCKED; legacy inspection gap |
| D09 P5/T D2 | Замена одного компонента без полной разборки | **MISSING** — интеграции repair.order add/remove/recycle нет | Стандартный Repair сам по себе не выполняет это ТЗ |
| D10 P5/T D2 | Не списать потреблённый raw повторно из Stock | **PARTIAL** — managedD recovery/scrap учитывает реальное потребление; replacement отсутствует | Local D final scrap не ставит production_id и не создаёт ещё raw consumption; нужен Repair Remove→scrap proof |
| D11 P5/T D2 | Потребность/расход замены/повторный QC результата | **MISSING** | Нужен управляемый replacement→actual stock→QC→release lifecycle |
| D12 T частичная обработка | Одновременно scrap части bad и unbuild другой части | **MISSING** | Два unbuild1+1 есть; единого mixed scrap/unbuild подтверждённого плана нет. Нельзя объявлять это закрытым D |
| E01 F-B/P7 | Изолятор ожидания отдельно от окончательного выбытия | **IMPLEMENTED** текущих ветвей — internal Q против virtual inventory scrap | Local; BR72 native scrap385, BR74 scrap387; новый D final scrap только local |
| E02 P7 | Списанное не возвращается в обычное производство любым альтернативным путём | **PARTIAL** — retired-ID guards работают; универсальная virtual-return граница не доказана | Нужна негативная проверка scrap-location→internal/возврата без unit IDs, особенно обычного lot. Не заявляется подтверждённый exploit без воспроизведения |
| E03 P7/уточнение | Mail.activity закупщику после подтверждённого списания и непокрытого дефицита | **MISSING** | Существующая activity назначенной QC уведомляет инспектора, а не закупщика; это другой процесс |
| E04 T | Использовать стандартный procurement/purchase, без duplicate workflow/autoPO | **PARTIAL** — параллельный PO не создан, связки quality→shortage→activity нет | Не требуется новый модуль заявок; approvals_purchase_vataga не интегрирован этим quality-кодом |
| E05 T | Buy/Make и реальная потребность/входящий supply | **MISSING** в quality-сценарии | Наличие native routes/forecast недостаточно без фактического вызова и scope |
| E06 P7/T | Запасы/потребности/PO/incoming/notify dedup + concurrency | **MISSING** | Нужны native shortage calculation, существующий buyer, unique событие и повтор без duplicate activity |

### X. Общие требования

| ID / источник | Требование | Реализация и статус .78 | Проверка / что осталось |
|---|---|---|---|
| X01 T8 | Native Stock, без параллельного quant-ledger | **IMPLEMENTED** архитектурно — native moves/picking/scrap/unbuild | Unit/current_line — идентичность и доказательства, не собственные количества. REL01 — дефект native document linkage |
| X02 T8 | ACL, серверные методы, company/default/nested guards | **PARTIAL** — широкие проверки есть, C-G01 исправлен | L78; реальные разные C/MRB session BLOCKED; MRB01 и новые alternative-return ветви требуют проверки |
| X03 T8 | Идемпотентность/конкуренция/atomic rollback | **IMPLEMENTED** поддержанных маршрутов | Local PostgreSQL races и savepoints; full EE parallel posting BLOCKED, будущие repair/E не покрыты |
| X04 T8 | Не переписывать исходные QC/историю/старые документы | **IMPLEMENTED** текущих ветвей | BR78/R03 QC690FAIL и 691PASS; snapshots/events, no automatic historical unit backfill |
| X05 T8 | Простой украинский интерфейс | **PARTIAL** | A упрощён; C длинная форма, технические поля/английские подписи, неподходящие стандартные действия/сообщения. Нет отдельного нового JS Stock UI |
| X06 T12 | Только staging/тестовые документы, без изменения прав | **IMPLEMENTED** для текущей работы | RemoteSHA/install78, own AQC records; no current push/deploy. Нельзя приписывать чужие commits соседнего модуля этому аудиту |
| X07 T10 | Полная EE/браузерная приёмка всех маршрутов | **PARTIAL** | Реальные операции 64–78 есть; C twoactors/Dpositive/multi-voter/hardware/EE ORM BLOCKED, repair/E NOT TESTED |
| X08 T8 | Минимальные сущности/нет дублирования стандартного Odoo | **PARTIAL** | Оправданные extensions и claims есть, но старые и новые маршруты/политики увеличивают сложность; см.раздел 7 |

## 5. Проверки: локальные отдельно от браузерных

### 5.1 Локальные автоматические и интеграционные

Среда — изолированный PostgreSQL localhost:55529, настоящий Community Stock/MRP и исходные методы quality_vataga. Лицензированные базовые Quality/Approvals объявлены адаптером. Это **не полноценная Enterprise/ERP-UA ORM или бухгалтерская приёмка**.

| Проверка | Статус | Доказательство / ограничение |
|---|---|---|
| Published .78 upgrade/regression | **PASS 207/0/0** | `native-D-all-final207.log`, DBquality_units_clean78d; журнал заканчивается 0failed0errors |
| Clean install среза .78 | **PASS 204/0/0** | `native-D-clean-install.log`; три более поздних негативных/atomic теста проверены upgrade/targets, полный 207 clean не заявляется |
| Pure планы | **PASS104** | `pure-D-plans.log`,32 новых D +72 прежних |
| D source proof | **PASS** | `native-D-source-proof.json`:35byte-identical modules,174AST-identical source test bodies, точный DXML; shims/DECLARED boundaries перечислены |
| D concurrency | **PASS7 новых сценариев** | `disassembly-concurrency.json`:same claim, same unbuild, different IDs, cancel/execute; `disassembly-sort-concurrency.json`:same QCprep/sort/scrap. Реальные PostgreSQL transactions/retry.49 прежних races документированы 77, не выданы за все заново выполненные на 78 |
| D негативные | **PASS** | Подмена company/MO/lot/quantity/scope, nested/default commands, missing/pending QC, globalFAIL без badID, wrong actor, policy change, повторное списание; ошибки после posting полностью откатываются |
| C-G01 | **PASS локально** | Включённые source guards create/write/old+new WO/MO/picking/move links/action_validate/do_scrap; настоящие Stock/MRP. Это ORM вызовы методов, не новый сетевой RPC через browser |
| WIP Duplicate | **RED→GREEN; full209 PASS** | `native-copy79-RED3.log`, `native-copy79-green.log`, `native-copy79-all209.log`; не опубликовано, не версия 79 |
| Исторический QUnit70 | **FAIL runner**, частичный функциональный PASS | 11tests:10PASS/1FAIL;56/58assertionsPASS. Две teardown-ошибки neutralization banner/Cloudflare. Нельзя называть clean QUnit PASS |
| QUnit .78 полный повтор | **NOT TESTED** | Нового чистого запуска на 78 нет |
| Полный лицензированный EE ORM/valuation | **BLOCKED** | Нет отдельного лицензированного локального контура; адаптер не снимает этот BLOCKED |
| Новые REL01/MRB01/legacy-D negative tests | **NOT TESTED** | Выявлены в этом аудите; новых тестов/исправлений после паузы не писали |
| Repair/replacement/E | **NOT TESTED** | Управляемая функциональность ещё отсутствует; не маскируется общими 207PASS |

### 5.2 Реальные новые операции .78 до команды на паузу

| Сценарий | Статус / доказательство |
|---|---|
| Производство пригодных родителей | **PASS:** [MO16548 CAB/MO/05343](https://vataga-staging.erpu.cloud/web#id=16548&model=mrp.production&view_type=form), product12136/BoM1549, actual5, lot2486 `0000279`. Две native WO, Shop Floor регистрация 5, QC688/689PASS по тем же ID296–300 в обратном порядке второй проверки, MOdone |
| Фактический подбор/потребление | **PASS:** новый [MO16549 CAB/MO/05344](https://vataga-staging.erpu.cloud/web#id=16549&model=mrp.production&view_type=form), product12145/BoM1553, rawmove372920. Явно выбраны ровно 296–300. Потреблены 5, исходный lot2486 больше не имеет внутренних остатков |
| Новые IDs/качество | **PASS:** lot2487 `0000280`, новые 301–305. [QC690](https://vataga-staging.erpu.cloud/web#id=690&model=quality.check&view_type=form)3PASS2FAIL; [QC691](https://vataga-staging.erpu.cloud/web#id=691&model=quality.check&view_type=form)allPASS с обратными ID. Общий результат остаётся FAIL |
| Удержание до состава | **PASS:** после MOdone все 5 ещё удерживались; экран требовал actual consumed parents. Выпуска до явных пар 301←296,302←297,303←298,304←299,305←300 не было |
| Частичный выпуск | **PASS количественный:** [disposition46](https://vataga-staging.erpu.cloud/web#id=46&model=quality.production.disposition&view_type=form),5/3/2; один [picking43928 CAB/INT/00119](https://vataga-staging.erpu.cloud/web#id=43928&model=stock.picking&view_type=form)done3, actualsource316556/release316562. QuantsStock3/Q2/reserved0 |
| Автоматический Alert/аудит | **PASS:** [Alert99](https://vataga-staging.erpu.cloud/web#id=99&model=quality.alert&view_type=form) создан при FAIL, содержит bad004/005 и обе обязательные QC, один случай. Назначение Master124/Executor125 с причиной сохранено event actor64; права не менялись |
| Прямая обычная разборка C-MO | **PASS негативный:** native MO→«Розбирання» пытается взять 5 из CABStock; сервер отказал до Stock, finalStock3/Q2/r0. `browser-78-standard-unbuild-C-denied.txt`. Это проверка запрета, не положительный D |
| Ordinary C approve/execute, criticalC, реальная D-сортировка | **BLOCKED:**64 не узкий Master/Executor,124/125 не авторизованы. Даже обе роли у одного UID не заменили бы отдельного исполнителя |
| Штатный Duplicate doneMO | **FAIL COPY01:** ownMO16539 Duplicate отклонён quarantine UserError; исходный документ не менялся. В 71/76 это уже встречалось, но ошибочно описывалось как корректный guard, а не UX/integration defect |

При подготовке собственной тестовой заготовки ошибочно выбран похожий PR-S picking type. Только собственный **неподтверждённый MO16547 PR-S/MO/01364** отменён, производства/складского движения не было. Вместо него создан корректный CAB16548. Этот эпизод не скрыт и не считается успешным CAB-тестом. Рабочие документы пользователей не затрагивались.

### 5.3 Повторная браузерная сверка во время текущего аудита

После команды на паузу выполнялись чтение, навигация и экспорт; новые складские операции не проводились.

| Проверка | Статус / фактический результат |
|---|---|
| Версия | **PASS:** `audit-installed-78.csv`, именно installed_version78, без Upgrade |
| Ordinary69 | **PASS чтение:** [Alert69](https://vataga-staging.erpu.cloud/web#id=69&model=quality.alert&view_type=form), до подтверждения, lot2442: **Stock3/Q2/reserved0**, scrap0. Ordinary решение/исполнение по-прежнему **BLOCKED** |
| Critical70 | **PASS чтение:** [Alert70](https://vataga-staging.erpu.cloud/web#id=70&model=quality.alert&view_type=form), маршрут ещё не классифицирован/не эскалирован; lot2444 **Stock0/Q2/reserved0**, scrap0. Нельзя называть его успешно выполненным критическим советом |
| D74 | **PASS чтение:** [Alert74](https://vataga-staging.erpu.cloud/web#id=74&model=quality.alert&view_type=form), всё ещё подготовка предложения; lot2452 **Stock0/Q1/reserved0**, scrap0. Нет подтверждённой D заявки; positiveD **BLOCKED** |
| Новый 99 | **PASS чтение:**5/3/2,Master124/Executor125, исходный FAIL690, отдельный PASS691; lot2487 **Stock3/Q2/reserved0** |
| Исходный bad-ID | **PASS чтение:** [unit304](https://vataga-staging.erpu.cloud/web#id=304&model=quality.production.unit&view_type=form), parent299/0000279-004, QC690sample4FAIL/691sample2PASS, actualsource316556, нет разрешённого выпуска/terminal. «Діючий» означает непогашенный ID, а не качество PASS |
| Good-ID и actualrelease | **PASS чтение:** unit301→parent296, QC690sample1/691sample5PASS; source316556/release316562, история native receipt5 и release3 сохранена |
| Стандартные Detailed Operations | **FAIL REL01:** у 43928 кнопка«Детальні операції» открыла пустой список дважды; через строку stock.move видно done3 и IDs001/002/003. Прямая форма 316562 подтверждает done3/lot2487/CABQ→Stock/reference00119. Quants не потеряны, но document linkage некорректен |
| Входной A | **PASS чтение:** [hold25](https://vataga-staging.erpu.cloud/web#id=25&model=quality.incoming.hold&view_type=form), receipt43915:received5/accepted4/returned0/scrap1/Q0, статус done и контроль FAIL разделены. Lot2480 nativeStock4/reserved0. В деталях QC678FAIL, inspection3/2, три операции 43916/43917/scrap387 и отказ 2107 сохранены |
| Роли 64 | **PASS чтение:** Stock/Manufacturing/QualityAdministrator, обе C-роли unchecked; ни одного изменения групп/паролей |
| Команда нового 99 | **PASS чтение настройки:** team1 «Вхідний контроль ВТК», поле«Колективний MRB» пустое. Настройка не менялась. Совместно с кодом показывает необходимость устранить/явно ограничить MRBfallback |
| C-G01 новый повтор nativeValidate383 | **BLOCKED автоматическим review:** попытка клика отвергнута до выполнения браузером как риск фактического scrap во время паузы. Не обходилось; предыдущие browserPASS65/72/74/76/77 и localPASS сохранены, новый 78PASS не заявляется |
| Сетевой прямой RPC/два одновременных браузера | **NOT TESTED** в этом аудите; отдельные ORM negative/races не выдаются за них |
| Аппаратный QR/принтер | **BLOCKED** для аппаратной приёмки; физическое сканирование/печать **NOT TESTED**. Ввод кода в мастере не является аппаратным сканированием |

Все свежие DOM/CSV доказательства: `output/quality-compliance-20261201/audit-*`. Ранее выполненный 5/3/2: `browser-78-*`. Сохранённые старые документы не перепроводились ради нового PASS.

## 6. Обнаруженные дефекты и конфликты

### AUD-REL01 — P1: строки выпуска отсутствуют в стандартной детализации picking

**Подтверждён браузером на .78; исправление отсутствует.**

Воспроизведение чтением: открыть picking43928 → стандартная кнопка «Детальні операції» → пустой список. Вернуться → строка товара → «» → фактическая строка на 3 с правильными good-ID301–303. Карточка unit301 ссылается на release316562; прямая форма этой строки подтверждает done3, lot2487, Q→Stock и reference CAB/INT/00119. Фактический баланс — Stock3/Q2/reserved0.

Предполагаемая причина: `production_release_stock.py:complete_partial_production_release` связывает созданный picking с stock.move, но вручную создаваемые `line_values` не содержат `picking_id`. В стандартном Odoo это самостоятельное поле; список `stock.picking.move_line_ids` зависит от него. Отдельный ORM-read этого поля на staging не выполнялся: локализация основана на наблюдаемом расхождении и чтении исходного кода.

Код опубликованного исполнителя: [production_release_stock.py](https://github.com/ERP-Ukraine/vataga/blob/d8f2cfaddcda6a945ce91807a2a17cfd58344a9b/extra-addons/quality_vataga/models/production_release_stock.py#L46).

Риск: стандартные представления, печатные документы и интеграции, читающие picking.move_line_ids, могут не видеть фактический выпуск. Потери количества или двойного движения в проверенном случае нет. Общий helper используется также в назначенных и компонентных проверках — охват нужно установить отдельно. Новый D-sort уже явно задаёт picking_id, но это не исправляет общий helper B. Прежние тесты проверяли move.move_line_ids и quants, пропустив эту связь стандартных документов.

После согласования потребуется узкое исправление создания новых строк и проверка стандартной детализации, отчётов, B, assigned QC и recall. Массово исправлять исторические проведённые документы без отдельного плана нельзя.

### AUD-MRB01 — P1: ненастроенная команда сохраняет единоличный маршрут

**CONFLICT подтверждён кодом; новый критический цикл в браузере BLOCKED по роли мастера.**

`collective_mrb.py:_quality_mrb_configured` требует категорию у команды. При её отсутствии `action_send_for_board_approval` вызывает прежний super-метод. `action_approve_technical_board` также делегирует старому маршруту, если quality_mrb_required=False. Исполнение требует консенсуса только у записей с этим флагом. У нового Alert99 выбрана team1 с пустой MRB-category.

Код: [определение включения MRB](https://github.com/ERP-Ukraine/vataga/blob/d8f2cfaddcda6a945ce91807a2a17cfd58344a9b/extra-addons/quality_vataga/models/collective_mrb.py#L161), [выбор маршрута отправки](https://github.com/ERP-Ukraine/vataga/blob/d8f2cfaddcda6a945ce91807a2a17cfd58344a9b/extra-addons/quality_vataga/models/collective_mrb.py#L251).

Это не обход уже настроенного и подписанного коллективного решения: его отрицательные и конкурентные проверки работают. Проблема — необязательное включение нового маршрута. Для новых критических C-случаев отсутствие политики не должно означать разрешение одной подписи вместо согласованного единогласия.

После согласования нужно явно отделить неизменяемую историю старых исполнений от новых критических случаев и проверять обязательность маршрута на сервере. Автоматически назначать людей, группы или менять рабочие команды нельзя.

### AUD-LEGACY-D01 — P1: старый маршрут разборки возвращает компоненты прямо в Stock

**Конфликт семантики подтверждён кодом; новый складской сценарий не исполнялся.**

`quality_alert_quarantine.py:_unbuild_board_batch` создаёт обычный mrp.unbuild с `location_dest_id=production.location_src_id`. После стандартного проведения обязательного контроля и сортировки выходов нет. C-guard блокирует этот путь для защищённого C-MO; управляемая D-разборка .78 использует отдельную проверенную связь quality_alert_id и подтверждённое C-решение. Для старого non-C маршрута сохраняется другое поведение.

Код: [старый исполнитель разборки](https://github.com/ERP-Ukraine/vataga/blob/d8f2cfaddcda6a945ce91807a2a17cfd58344a9b/extra-addons/quality_vataga/models/quality_alert_quarantine.py#L193).

Поэтому старый unbuild нельзя считать реализацией актуального D. Если разрешать его новым случаям как замену D, непроверенные компоненты могут попасть в обычный запас. Это **не подтверждённый обход защиты C** и не доказательство уже проведённого опасного документа на staging. Нужно проверить границу допустимости старого исполнителя для новых документов; историю и согласованное поведение существующих рабочих документов не менять молча.

### AUD-COPY01 — P2: штатный Duplicate завершённого B-MO отклоняется

**Подтверждён UI и локальным RED; незакоммиченное исправление сохранено.**

MO16539 → Duplicate → quarantine UserError. Стандартный MRP copy_data переносит карантинное назначение старого готового движения в новый черновик. Guard обоснованно запрещает клиенту создавать такое движение, но штатное дублирование должно подготовить корректный новый заказ. Исходные остатки и история не повреждены.

Два WIP-теста и полный прогон 209 PASS описаны в разделе 1. Это ещё не принятая версия .79: manifest остался .78, публикации нет, браузерный повтор исправления не выполнялся.

### AUD-E02 — P1 на проверку: абсолютный запрет возврата из virtual scrap не доказан

Терминальный unit нельзя оживить или подобрать обычным сканированием. Однако `_unit_selection_scope` ограничен источником internal/CAB, а virtual scrap имеет usage=inventory. Универсального запрета нового обычного lot-движения scrap→internal без unit IDs в просмотренном коде не найдено.

Нужно отдельное отрицательное воспроизведение на изолированных данных. Сейчас это **потенциальный GAP / NOT TESTED**, а не подтверждённый обход и не PASS.

### Остальные недостатки

| ID | Оценка | Содержание |
|---|---|---|
| UI01 | P2 | В C-MO видна обычная «Розбирання» с источником Stock и исходным количеством 5; затем сервер её запрещает. Сообщение «очікує етапу D» устарело после .78. Сервер защищает запас, но UI предлагает неподходящее действие |
| UI02 | P2 | Форма C Alert длинная: четыре стандартные вкладки плюс назначения, решение, история, QC и расследование. Остались технические английские подписи. «Діючий» означает состояние ID, но может быть ошибочно прочитано как пригодность |
| D-SCOPE | Обязательный GAP | Поддержан только доказанный индивидуальный состав. Обычные raw без ID, состав после продолжения обработки, byproducts, owner/package и часть UoM-сценариев удерживаются. Безопасный отказ не завершает требование |
| D-MIX | Обязательный GAP | Нет одного подтверждённого плана, распределяющего остаток между списанием готовых изделий и разборкой. Два частичных unbuild1+1 этого не заменяют |
| DOC01 | P2 | В старой матрице и отчёте .78 сохранились PENDING уже установленной версии. Этот аудит — текущий срез; история не переписана, сверху матрицы добавлена ссылка |
| TEST01 | Ворота приёмки | Не завершены полноценный EE ORM, два реальных C-актора, два MRB-voter, положительный D-цикл и бухгалтерская оценка. Локальный адаптер их не заменяет |

Ранее закрытые дефекты не считаются открытыми: UNIT64-B01→65; UNIT66-B01/UNIT67-B01→67/68; B03 NAV/MATRIX/SCAN/ALERT→70; B-FAMILY01/B03-QTY01→71; VIEW74-01→исправленный build74; RECALL-QC01→76; B-TRACE01→77. D-NESTED01 и MRB72-RACE01 найдены и закрыты до публикации.

## 7. Критический аудит архитектуры и интерфейса

### Обоснованные решения

1. **quality.production.unit** нужен для псевдосерийности при общем lot. Stock.lot и номер строки матрицы не обеспечивают устойчивую индивидуальную идентичность. Ссылки на исходную, текущую и терминальную move.line хранят доказательства, а не собственные остатки.
2. **B-disposition, C-events и incoming-claims** фиксируют решения, занятые области и фактическое исполнение. Они обоснованы частичной обработкой, аудитом и защитой от повторов. Авторитет количества остаётся в стандартном Stock.
3. **Native Approvals** переиспользован для MRB и отклонений; новый постоянный реестр согласований, отдельная группа голосующих или механизм кворума не созданы. Отказ требует причины, прошлые голоса сохраняются.
4. **Управляемый D** использует mrp.unbuild, quality.check, picking и stock.scrap. Две защищённые зоны различают ожидающие проверки и плохие компоненты. Их настройка явная; upgrade не перемещает остатки.
5. Перед Stock проверяются права, подписанный scope и реальные строки/остатки/lot/company/UoM. Закрытые object-токены нельзя передать JSON-значением True. Контекст D отбрасывает клиентские defaults. Складское исполнение идёт с фактическими правами пользователя; повышенный доступ к метаданным применяется отдельно и требует ревью.

### Рост модуля

С .63 до опубликованной .78 изменены **53 файла модуля:9566 добавленных и 104 удалённых строки**, включая тесты. Модельные Python-файлы выросли с 7944 до 13444 строк; ещё 20 строк WIP дают 13464 в рабочем дереве. Объявлений fields стало 492 вместо 359. Это объявления, включая вычисляемые и related-поля, **не 492 новые колонки БД**. Инвентаризация сохранена в audit-20261203-inventory.json.

Новые именованные модели после .63:

| Модель | Вид | Обоснование |
|---|---|---|
| quality.incoming.disposition | Постоянная,17 объявлений полей | Количественное входное решение до фактического Stock; нужно для распределения остатка и защиты claims |
| quality.production.inspection.request | Временный мастер,6 полей | Назначение и сканируемый выбор существующих деталей для post-MO QC |
| quality.mrb.return | Временный мастер,3 поля | Обязательная причина отказа или возврата решения |
| quality.component.control | Временный мастер,5 полей | Явный выбор фактической строки потребления, инспектора и основания |

После .63 новых security groups нет. В .69 изменены scoped read rules для назначенных QC: это изменение области доступа к документам, хотя пользовательские группы не назначались. Поэтому фраза «security не менялась» для всего диапазона была бы неточной. Ролевую приёмку этих правил нужно завершить.

Исполнитель D дополнительно должен иметь стандартный MRP User для native mrp.unbuild. Узкая роль складского исполнителя C сама по себе этого доступа не предоставляет. Достаточность существующих прав Executor125 для D в данном аудите не подтверждена; это отдельная проверка, а не разрешение автоматически выдать ему группу.

### Сложность, дублирование и технический долг

- **Четыре семейства QC:** первоначальный B, назначенная проверка, recalled components и D-components. Причины различаются, общий B-планировщик переиспользуется; при этом root/child scope, инспектор, доказательства Stock и guards частично повторяются. Нужна карта общих инвариантов. Объединять всё немедленно без миграций и доказательств нельзя.
- **Старые и новые MRB/D-исполнители** различаются не только кнопками, но и правами, согласованием и назначением выходов. Здесь находятся существенные конфликты. Историю нужно сохранять отдельно от решения о допустимости старого исполнителя для новых случаев.
- **full_control_line и incoming-inspection** похожи внешне, но не являются доказанными дублями: первое хранит прежний декларативный контроль совета, второе участвует в материальном балансе входа. Удаление без миграционного плана опасно.
- **Наследование/MRO:** много расширений quality.alert/check/move/unbuild, в том числе обращения через super(BoardAlert,...), разные закрытые контексты и guards. VIEW74-01 и REL01 показывают, что адаптер может пропустить реальный контракт стандартного или Enterprise-кода.
- **Интерфейс A проще интерфейса C.** В C следует оставить текущий остаток, результат качества и доступные назначенные действия; историю, полные балансы и доказательства свернуть в подробности. Неподходящие стандартные действия лучше не предлагать. В этом аудите интерфейс не менялся.
- **Лишние поля:** доказанно неиспользуемых полей для безопасного удаления не установлено. Снимки, история и ссылки на фактические движения обоснованы. Рост на 133 объявления требует каталога назначения каждого поля. Скрытые legacy/rework-поля могут хранить историю.
- **JS:** матрица и Shop Floor assets существовали до .63. Далее исправлялось обновление данных той же QC; отдельного нового JS-интерфейса склада не создано. Замена самой матрицы была бы отдельной задачей.
- **Область CAB/new opt-in/no backfill** и запрет сопоставления образцов по порядку прямо согласованы. Отказ нормального Duplicate — интеграционный дефект; удержание неподдержанного состава D — незакрытое требование, а не повод ослабить guard.
- **Тестовая инфраструктура:** адаптеры и часть прототипов находятся в untracked output, фикстуры собираются отдельными скриптами. Это затрудняет воспроизводимость на другом компьютере. Большая доля интеграционных тестов сосредоточена в test_quality_check_measurement_matrix.py. После согласования можно разделить их по ответственности, сохранив утверждения.
- **Документация:** история кандидатов с PENDING и последующим PASS затрудняет чтение актуального состояния. Нужен один текущий срез со ссылками на исторические доказательства. Этот отчёт выполняет эту функцию.

Оснований считать весь модуль избыточным переписыванием Odoo нет: значительная часть обеспечивает требуемые ID, частичную обработку и полномочия. Вместе с тем архитектура и интерфейс ещё не достигли минимального завершённого состояния.

## 8. Итоговая готовность A–E

| Этап | Реализовано | Проверено | Проблемы и остаток | Готовность |
|---|---|---|---|---|
| A | Карантин, выборка, приёмка, Alert, быстрый/частичный возврат, сплошной контроль, claims, scrap, other, deviation | Локальные тесты; реальные 73/74; текущее чтение hold25:Stock4/scrap1/FAIL | Нет ремонта и повторного QC после него; два согласующих в браузере BLOCKED; новый полный sampling-цикл на 78 не повторён | **PARTIAL**: основной срез проверен, вся схема не закрыта |
| B | Физические ID, реальный подбор/расход, новые SKU с родителями, продолжение, partial/backorder/SN, post-MO QC | Реальные 64–71/77 и новый 78:5/3/2, Stock3/Q2, исходный FAIL | **REL01 P1**, Duplicate P2; аппаратная и полная EE-приёмка не выполнены | **PARTIAL**: ядро работает, полная интеграционная приёмка не завершена |
| C | Авто Alert, точный остаток, первопричина, разные ordinary-акторы, аудит, настроенный коллективный MRB, recall | Локальные guards и races; реальные legacy MRB с одним voter и recall; назначение 99 | **MRB01 P1**; положительные 69/70/74 BLOCKED; нет двух реальных C-акторов и двух MRB-voter | **PARTIAL**, окончательно не принят |
| D | Native unbuild доказанных bad-ID, partial1+1, реальные родители, QC компонентов, сортировка и scrap | Локальные 207/204/104 и 7 новых races; браузером проверен запрет обычного C-unbuild | Граница legacy; нет mixed-plan и произвольного raw-состава; continuation/byproducts ограничены; replacement отсутствует; положительный браузерный цикл BLOCKED | **PARTIAL**, ограниченный реализованный срез |
| E | Стандартное окончательное scrap и terminal IDs существующих маршрутов | Локальные тесты; исторические реальные scrap385/387; текущие балансы | Нет buyer activity, реального shortage/Buy-Make/dedup; absolute virtual-return требует доказательства | **PARTIAL** по списанию; **E1 MISSING** |

Проценты готовности не назначаются: равный вес небольшой кнопки и складского сценария дал бы вводящую в заблуждение оценку. Число локальных PASS не является основанием принять этап целиком.

## 9. Приоритеты после отдельного согласования продолжения

### Критические дефекты и ворота приёмки

1. **REL01 P1:** исправить связь новых release move lines со стандартным picking; проверить детализацию, отчёты, B, назначенные QC и recall. Исторические документы — только по отдельному плану.
2. **MRB01 P1:** определить серверную границу новых critical C и старого совета. Без настроенной политики не подменять согласованный консенсус одной подписью. Людей автоматически не назначать.
3. **LEGACY-D01 P1:** проверить допустимость прежнего unbuild для новых случаев; не принимать прямой возврат непроверенных компонентов в Stock за управляемый D. Не менять рабочую историю молча.
4. **E02 — проверка P1:** отрицательно проверить альтернативный возврат из virtual scrap без unit IDs. После воспроизведения классифицировать реальный дефект; не выдавать гипотезу за exploit.
5. Завершить C под двумя разными авторизованными пользователями, critical C после всех голосов и положительный D:5/3/2 → unbuild bad2 → QC/sort → scrap плохих компонентов, good FG3 сохранены.
6. Проверить бухгалтерскую оценку и полную Enterprise-интеграцию D. Получить чистый QUnit-результат без отключения защит окружения.
7. **COPY01 P2:** завершить ревью сохранённого WIP, clean install, backorder-регрессию и браузерный Duplicate. Не публиковать его автоматически на основании 209 PASS.

### Обязательные оставшиеся требования ТЗ

1. Входной repair/rework → фактическое завершение → новая QC → выпуск при PASS либо новое решение при FAIL; первоначальная QC сохраняется.
2. Единый подтверждённый план: часть bad-остатка списывается готовыми изделиями, другая часть разбирается; claims и движения не пересекаются.
3. Доказанный состав обычных материалов для D, состав после продолжения обработки, несколько lot/SN/UoM. Недоказанное не рассчитывать пропорцией BoM.
4. Замена отдельного компонента через подходящие стандартные Repair remove/add/recycle, фактический расход замены и новый контроль; без повторного списания raw из Stock.
5. Довести обработку исключений recall для резервов, потреблённых downstream-изделий и складов в согласованной области. Не расширять склады автоматически.
6. E1: существующий закупщик, стандартная mail.activity, native uncovered shortage с учётом Stock/потребностей/ожидаемых поступлений/закупок, ссылки MO/Alert/scrap, дедупликация событий, конкуренция и безопасный повтор. Без автоматического PO и новых групп.
7. Полная браузерная регрессия исправлений: sampling A, PASS/FAIL, partial B, два MRB-voter, constructor+GQAR, повтор без двойных движений.

### Необязательные улучшения

- Упростить C Alert/Unbuild: актуальные действия и связанные документы, подробности и история ниже; понятные украинские подписи и состояние ID.
- Объединять только доказанно повторяющиеся служебные части после карты MRO и инвариантов, сохраняя историю и проверки.
- Подготовить воспроизводимое изолированное окружение и разнести тесты по ответственности.
- Поддерживать один текущий отчёт; прежние результаты сохранять по ссылкам.

## 10. Доказательства и остановка

Исторические репозиторные доказательства: ACCEPTANCE_64–76, PHYSICAL_PARENT_FIX_77_20261203_RU.md, D_IDENTIFIED_DISASSEMBLY_78_20261203_RU.md, архитектура 01.12. Их прежние PENDING и оценки пересмотрены в этом аудите, а не механически перенесены.

Новые локальные доказательства находятся в `output/quality-compliance-20261201/`:

- `audit-installed-78.csv`, `audit-20261203-inventory.json`;
- `audit-Alert69.txt`, `audit-Alert70.txt`, `audit-Alert74.txt`, `audit-Alert99.txt`;
- `audit-lot2442-quants.txt`, `audit-lot2444-quants.txt`, `audit-lot2452-quants.txt`, `audit-lot2486-quants.txt`, `audit-lot2487-quants.txt`;
- `audit-incoming-hold25.txt`, `audit-incoming-lot2480-quants.txt`, `audit-QC690-original-FAIL.txt`;
- `audit-unit304-bad-parent299-stock-proof.txt`, `audit-unit301-release-proof.txt`;
- `audit-release43928-move-lines.txt`: пустая стандартная детализация;
- `audit-release43928-move-lines-via-move.txt`: существующая строка 3/ID001–003;
- `audit-release-line316562-form.txt`;
- `audit-team1-MRB-unconfigured.txt`, `audit-user64-roles.txt`;
- выполненные до паузы `browser-78-*`, `native-D-all-final207.log`, `native-D-clean-install.log`, `pure-D-plans.log`, два D-concurrency JSON;
- сохранённый WIP: `native-copy79-*`.

Наличие этих файлов в output не означает, что они закоммичены или опубликованы. Старые документы не перепроводились ради нового PASS.

**Работа остановлена на аудите.** Новые исправления, версии и деплои — после отдельного согласования. Повтор кнопки проведения C-G01 остался BLOCKED по автоматической проверке безопасности: она сочла риск реального списания при текущей паузе недопустимым. Для такого повтора после аудита потребуется отдельное разрешение на потенциальную складскую операцию именно этого тестового документа.
