# Единая матрица требований: схемы входного и межоперационного контроля, презентация

**Текущая стабилизация .80:** [итог и повторная приёмка](STABILIZATION_80_20261203_RU.md). Реальный браузер выявил неполное исправление полного PASS в .79; уточнённая причина и RED сохранены в отчёте. В .80 исправлен также настоящий full-PASS исполнитель; локальные214upgrade+214cleanPASS. Установленная версия пока .79; deploy/installed80/browser80 PENDING. Нижняя таблица78требований отражает текущую реализацию; окончательный browser verdict фиксируется отдельно.

**Стабилизация .79:** [исправления пяти AUD, локальные доказательства и приёмка](STABILIZATION_79_20261203_RU.md). Актуальная полная таблица **78 требований** находится в разделе «Стабилизация .79» в конце этого документа. 213 upgrade +213 clean +104 pure +56 concurrency PASS локально; Quality/Approvals base DECLARED. Deploy/Apps/browser79 PENDING. Ниже сохранён исторический аудит .78 и прежние версии; их PENDING/пауза не являются текущим состоянием разработки.

**Актуальный аудит 03.12.2026:** [полная матрица A01–X08, готовность A–E и доказательства .78](COMPREHENSIVE_AUDIT_78_20261203_RU.md). Фактически установлена **17.0.2.78**, `d8f2cfadd`, Deploy537 / ERP4044. Найдены REL01 (пустая стандартная детализация проведённого выпуска), MRB01 (единоличный маршрут ненастроенной команды) и граница старого unbuild без сортировки. C с двумя участниками и положительный D в браузере остаются BLOCKED; ремонт, замена и E1 отсутствуют. Разработка приостановлена; WIP дублирования MO сохранён, не опубликован. Приведённые ниже оценки .58 и промежуточные PENDING — исторические, их заменяет текущая матрица в аудите.

**Кандидат .78 / D для доказанного индивидуального состава:** [реализация, ограничения и проверки](D_IDENTIFIED_DISASSEMBLY_78_20261203_RU.md). Native частичные unbuild из Q, собственные QC компонентов, сортировка и окончательный stock.scrap; initial FAIL/good3/физические ID сохранены. 207 regression/104 pure/7 новых конкурентных сценариев PASS локально; Quality/Approvals base DECLARED, не EE-приёмка. 35 исходных modules и174 test bodies сверены. Публикация/Apps/installed_version/browser .78 PENDING, staging остаётся .77. Split scrap/unbuild, обычные материалы без поштучного состава, continuation/byproducts D, repair/replacement/E остаются OPEN. Профиль64 проверен через Odoo: C Master/Executor выключены, права не менялись; соответствующие разные browser actors BLOCKED.

**Установлена .77 / B-TRACE01 закрыт браузером:** [полный отчёт](PHYSICAL_PARENT_FIX_77_20261203_RU.md).02b9f512d,Actions536/ERP4043 success/running, native installed_version77. Новый MO16545/QC687+686 allPASS с обратным порядком явных ID294/295. Подбор bad292 отклонён; good289/290 фактически consumed316551/316552. Без состава Q2; попытка parent289→второй child295 denied, Q2/r0 без выпуска. Правильный parent290→295 дал единственные disposition44/00117 на2, source316550/release316553, Stock2/Q0/r0; повтор без второго движения. Исходная lot2479 Stock1/Q2 после потребления2good, QC676FAIL сохранён. C-G01 Validate383 denied, Ahold25 неизменён.177upgrade+177clean/72pure/49concurrentPASS. D/repair/E открыты, независимая подготовка D продолжается.

**Кандидат .77 / B-TRACE01:** [дефект и проверки](PHYSICAL_PARENT_FIX_77_20261203_RU.md). RED подтверждает повторную привязку одного потреблённого ID двум изделиям MO; исправление запрещает её под существующими блокировками и удерживает исторический неоднозначный состав без переписывания QC.177 upgrade+177 clean,72pure,49concurrent PASS; проверены ровно два изменённых метода, новых моделей/полей/групп/JS нет. Deploy/Apps/installed_version/browser77 PENDING. D/repair/E продолжаются после повторной проверки B.

**Установлена .76 / RECALL-QC01 закрыт реальной повторной проверкой:** [итог75–76](ACCEPTANCE_75_AND_RECALL_FIX_76_20261203_RU.md).320c25733,Actions535/ERP4042 success/running, native installed_version76. Новый16543/QC683allFAIL/Alert98/request2111; consumedRAW2/free3/twoQCP→isolation439243→QC684PASS/685pending держитQ3→обеPASS→release439253 без лишнихQC; finalStock3/Q0/r0. ПервичныйFG2484Q5 иQC683FAIL сохранены. C-G01 Validate383denied, Ahold25 и B2479Stock3/Q2 неизменны.175upgrade+175clean/72pure/47concurrentPASS. Browser64legacyMRB исполнен, не выдан за C Master≠Executor;124/125/two voters/EE ORM/hardwareBLOCKED. D/repair/E открыты.

**Приёмка .75 / исправление .76:** [доказательства](ACCEPTANCE_75_AND_RECALL_FIX_76_20261203_RU.md). Установлена75/78abbaec9, Actions534/ERP4041 success/running. Реальный receipt43921/RAW2482:7→actual consumption2 вMO16541→MRB2110/Alert97→isolation439225→QC681allPASS→release439235, finalStock5/Q0/r0, исходнаяQC680FAIL сохранена. Pending0/5 и4/5, reset завершённогоPASS отклонены. **FAIL RECALL-QC01:** лишняя native pendingQC682 после выпуска;76 закрывает factory boundary, RED reproduced, повторная staging-приёмкаPENDING. Этот legacy MO держитFG5Q; он не выдаётся за C5/3/2 browser PASS. C124/125/two voters/EE ORM/hardwareBLOCKED; D/repair/E открыты.

**Кандидат .75 / C10, P5 — компонентное расследование:** [контракт и проверки](COMPONENT_RECALL_75_20261202_RU.md), [архитектура](COMPONENT_RECALL_ARCHITECTURE_20261202_RU.md). Точное done-потребление→согласованный свободный остаток CAB→native изоляция→полный контроль; unit-компоненты переиспользуют B без новых ID. Native receipt graph отделён от неподтверждённых поставщиков-кандидатов. Исходные FG5=Stock3+Q2 и QCFAIL защищены.174 upgrade+174 clean и6 новых recall races PASS. Публикация/installed_version/browser75 PENDING; окончательные результаты добавляются после фактических действий. D/замена/E и ограничения UoM/owner-package не объявлены закрытыми.

**Установлена .74 / A11–A12:** [реальная приёмка](ACCEPTANCE_74_20261202_RU.md), [реализация](INCOMING_DEVIATION_74_20261202_RU.md). Commit8e37b766, Actions533/ERP4038 success/running, Apps installed_version17.0.2.74 подтверждена native CSV. Constructor-only:43915/QC678FAIL/lot2480 — good3→43916, отказ2107/claim5 с причиной без Stock, новое согласование2108/claim6→43917 bad1, claim7→scrap387 bad1. Итог5=Stock4+scrap1+Q0/r0, ровно3 операции, исходный FAIL сохранён. GQAR-only:43919/QC679FAIL/lot2481→request2109/claim8→43920 done2, Stock2/Q0/r0. C-G01 Validate383 denied до движения. Предполагаемый modal-QC дефект не воспроизведён на679, код ради него не менялся.158 upgrade+158 clean,57pure,41concurrent PASS; полный EE ORM, два независимых browser voters и C124/125 BLOCKED. Первый build4036 FAIL/VIEW74-01 исправлен отдельным commit, история сохранена. Component recall/D/replacement/E продолжаются.

**Приёмка .73:** [реальные входные решения и Stock](ACCEPTANCE_73_20261202_RU.md). Установлена73/bb936c475, Actions531/ERP4035. Новый receipt43911/hold24/QC675FAIL/Alert93; pending scrap2/return2/manual1 без пересечения, legacy return4 запрещён. Native scrap3862 + return439122, промежуточный quantQ1/r0; cancel manual3→newclaim4/return439131. Итог5=return3+scrap2+Q0, QCFAIL/history сохранены. C-G01 denied, native MRB refusal PASS. B/ShopFloor PASS: новый16539/lot2479, обе WO787/788 done, один приход5; QC676FAIL3P2F/677PASS с обратным порядком явных ID→disposition43, release43914/00109 только289–291. Quants Stock3/Q2/r0, bad292/293 без release; source316529/release316533. Deviation/repair/recall/D/E открыты.

**Кандидат .73:** [защищённые количественные решения входного брака](INCOMING_DISPOSITIONS_73_20261202_RU.md). Return/scrap/manual claims, прежние операции учитывают active claims, native scrap из входногоQ, received=released+returned+scrapped+held, исходные QCFAIL сохранены.144 upgrade+144 clean,57 pure,33concurrentPASS, без новых ролей/JS/меню. Browser73 PENDING; deviation/repair/recall/D/E остаются открыты.

**Приёмка .72:** [native MRB и реальные складские доказательства](ACCEPTANCE_72_20261202_RU.md). Установленная72/fee27dd92, Actions530/ERP4033. Отказv1, approved-v2→rework, fresh-v3→own vote→standard scrap3852 изQ на новом MO16534/QC674FAIL/Alert91, итог internal0. Изменение тестовой политики отзывает Alert92, восстановление не оживляет голос; executed91 неизменён. C-G01 Validate383 снова запрещён. Два согласующих в разных сессиях и C124/125 BLOCKED; новые A/D/E остаются открыты.

Дата: 01.12.2026. Аудируемая версия **17.0.2.58**. Локальная база после fast-forward: `1ad1c6b45e3d837eab80025290497bb7e3dc2d86`, совпадает с прочитанной GitHub `staging`. Изменений `quality_vataga` между `c75af87d` и этой базой нет. Матрица описывает исходный код .58, а не обещает PASS новых требований. Результаты последующих кандидатов должны быть отдельными колонками/отчётами.

## Актуальный срез .59–.72

**Кандидат .72 / коллективный MRB:** [архитектура](COLLECTIVE_MRB_ARCHITECTURE_20261202_RU.md), [изменения/проверки/upgrade](COLLECTIVE_MRB_72_20261202_RU.md). Существующие Approvals, явная настройка quality team, все обязательные собственные голоса одной версии, immutable native история/отказ с причиной/доработка, stock gate на точный scope. Ordinary C и C-G01 неизменны.132 source/Stock tests install+upgrade,57pure,28concurrentPASS; локально найден/закрыт execute/rework race до публикации. Лицензированная Quality/Approvals база в адаптере объявлена, Enterprise72browserPENDING; установленная версия пока71. Нет новых постоянных моделей/групп/JS. MRB не закрывает остающиеся расширенный A, component recall, D/Repair/E.

**Установленная .71 / закрытие функционального среза B:** [реальная приёмка71](ACCEPTANCE_71_20261202_RU.md),18f1b2d59,Actions529/ERP4032, installed_version71. Повтор283 в backorder16528 отклонён до строки; другой284 фактически потреблён/проверен666667/выпущен00106, lot2471 Stock2/Q3/r0, исходная история неизменна. Assignment662 показывает1 при MO5. Новый serial12142:16530/16531 native partial1+1 с разнымиSN272/273; первыйFAIL удержанQ1, второйPASS Stock1. Независимый16533 потребляет/выпускает тот же287/SN273, четыреQC670–673, код/firstsource/firstrelease неизменны, итог Stock1 без удвоения. Bad288/SN272 отклонён при подборе. B03/B05–B12 имеют фактические браузерные доказательства в отчётах64–71; аппаратный scanner и полный EE ORM остаютсяBLOCKED. C Master≠Executor124/125 такжеBLOCKED; MRB/A/D/E продолжаются независимо.

**Приёмка70 / кандидат71:** [подробные доказательства и новый P1](ACCEPTANCE_70_AND_BACKORDER_FIX_71_20261202_RU.md).70 фактически установлена,Actions528/ERP4030. NAV/MATRIX/SCAN/ALERT исправления подтверждены реальными действиями.662/663allFAIL1→Alert89/disp37held1 при отдельном Alert88held2; lot2471 Stock2/Q3/r0. Native partial продолжение16527actual1+16528backorder1 без копирования ID. **FAIL B-FAMILY01:**после выпуска первой части разрешён повтор того же283 в соседней; подбор снят до движения.71 закрывает выбор/проведение/подмену/удаление native family; также исправляет misleading display qty5 для assignment1.122native,57pure,22concurrentPASS; Enterprise71browserPENDING. NativeQUnit70:11tests,56functional assertionsPASS,2environmentteardownFAIL — cleanPASS не заявляется. Serial browser ещёOPEN, роли124/125 и hardwareBLOCKED.

**Браузер .69 / исправления .70:** [приёмка69](ACCEPTANCE_69_20261202_RU.md). Фактически установлена69,Actions527/ERP4029. Назначенные656/657 после трёх MO: native hold/release1, исходныеID/8QC сохранены, общийlot2470 Stock1/Q2/r0. Новый16526/658659 originalPASS5, назначенные660/661FAIL с обратным порядком: native release3, lot2471 Stock3/Q2/r0, одинAlert88/disp36 на новыйbad2; координатор64 назначил124/125. **FAIL B03-NAV01/MATRIX01/SCAN01/ALERT01:** дочерние QC скрыты фильтром, матрица stale после scanner, scanner зависит от предварительного открытия вкладки, пустой стандартный product_tmpl Alert. Связанные исправления70 не меняют складских правил;120 native+6 concurrent повторены, новая browser/QUnit приёмка70 PENDING. C-role действия остаютсяBLOCKED.

**Кандидат .69 / B03:** [назначенная отдельная QC после закрытия MO](ASSIGNED_INSPECTION_69_20261202_RU.md). Существующие ID одной партии, все обязательные QCP, отдельный native Stock→Q→Stock, собственный immutable disposition/Alert/C-остаток; первоначальные QC/B1 не меняются.120 native install+120 upgrade,57 pure,19 concurrent PASS; устранён company-context дефект. Enterprise browser .69 пока PENDING,124/125 и аппаратный scanner BLOCKED. Это не закрывает оставшиеся MRB/A/D/E.

**Установленная .68:** [реальная цепочка трёх MO и количественные доказательства](ACCEPTANCE_68_20261201_RU.md). e7e22e2e1,Actions524/ERP-UA4020, Apps installed_version подтверждён. Lot2470/ID279:16523→16524→16525, шесть QC, исходные код/production/source/firstrelease сохранены. Частичный FAIL второй обработки выпустил1, общий Q2/Stock1/r0; Alert87/disp32 относится только к новому bad1. Обе ошибки native форм исправлены и повторены на новом MO без восстановления. Отдельная назначенная QC остаётся следующим GAP B; serial/continuation-backorder пока имеют native ORM, а не отдельный browser PASS.

**Приёмка .67 / исправление .68:** [UNIT67-B01 и native Form](ACCEPTANCE_67_20261201_RU.md). .67 установлена, UNIT66-B01 закрыт. Выявлена недостающая WO-привязка до первого подбора: .68 вызывает штатный linker до фиксации ID, guard неизменности не ослаблен.47 native PASS,4 concurrent повторно PASS. MO16524 на .67 проведён после штатного снятия/повтора собственных резервов, без подмены ID/групп; смешанная приёмка далее.

**Приёмка .66 / кандидат исправления .67:** [доказательства и UNIT66-B01](ACCEPTANCE_66_20261201_RU.md). .66 фактически установлена Apps CSV. Новый MO16523/Shop Floor/QC650+651:3→2Stock+1Q, общийlot2470, обратный порядок ID. MO16524 bad-ID отклонён, два good-ID выбраны; native onchange формы ошибочно удаляет self-SKU input. Исправление .67 только для сохранённого явного продолжения, новый RED→GREEN тест;46 native+13 concurrent PASS. Полный same-ID Enterprise UI ещё не PASS до установки/повтора .67. Отдельная назначенная QC и остальные MRB/A/D/E остаются открыты.

**Кандидат .66:** [та же физическая деталь через MO](PHYSICAL_HANDOFF_66_20261201_RU.md). Проверены локально45 native методов (включая три MO одного lot и одного SN, общий lot с раздельными остатками/списаниями и отсутствие фиктивного backfill),54 pure,13 реальных конкурентных сценариев; clean install/upgrade PASS. Браузерная установка/операции .66 ещё не заявлены. Отдельная назначенная post-MO QC остаётся следующим GAP B; остальные утверждённые MRB/A/D/E не закрываются этим срезом.

**Установленная .65:** f14cebe4c,Actions521/ERP-UA4017, версия подтверждена Apps CSV. UNIT64-B01 закрыт повтором того же MO16520: native partial2+backorder1, выбранные ID не наследуются, повторное потребление отвергнуто, отдельные QC648/649 и новые ID, явные родители, реальные Stock2+2+1 по трём новым lot. C-G01 scrap383 снова отвергнут до движения; A43860 сохранён. [Полный отчёт .65](ACCEPTANCE_65_20261201_RU.md). Same-ID между MO, назначенная post-MO QC и оставшийся A–E всё ещё открыты.

**Обновление приёмки .64:** установлена17.0.2.64,54b8a2921,Actions520/ERP-UA4016 success/running. Браузер PASS: реальное потребление265/266 в новый SKU, новые ID274/275, явные обратные пары родителей, удержание до происхождения и выпуск2 только после него; отказ плохого/непотреблённого/повторно потребляемого ID; реальные quants и сохранение QC641FAIL. **FAIL UNIT64-B01:** штатный MRP backorder ошибочно отклоняет пустую начальную trace-связь. Исправление .65 воспроизведено новым тестом; полный native прогон38 PASS. Подробности и точные документы: [приёмка .64](ACCEPTANCE_64_20261201_RU.md). Браузерный PASS исправления .65 до его установки не заявляется.

Таблицы «Реализация .58» ниже сохраняют исходный GAP. Последняя установленная перед публикацией .64 версия — **17.0.2.63**, `9241e7a39`. Подробная приёмка .62: [отчёт](ACCEPTANCE_62_20261201_RU.md); переход MO→ID и повторная печать проверены на .63.

| Требование | Подтверждённые .59–.63 | Кандидат .64 / оставшийся GAP |
|---|---|---|
| Первопричина C | .59: серверный gate, автоматический FAIL Alert без причины допустим | Не изменён |
| B: физические ID и несколько операций одного MO | .62 MO16516/QC641+642/disp25:5→3 годных+2 карантин, разный порядок сканов, исходные FAIL; MO16517 полный PASS,16518 полный FAIL | Сохранить регрессию |
| B: подбор/резерв/потребление по реальной stock.move.line | На .63 отсутствовало | .64:37 методов native ORM/Stock/MRP PASS;9 конкурентных сценариев PASS. Браузер после установки, пока не PASS |
| B: новый SKU и фактически потреблённые родители | На .63 отсутствовало | .64: явные родители через native consume/produce lines; новые ID, выпуск до происхождения удержан. Локально PASS, Enterprise UI ещё не проверен |
| B: тот же ID через отдельный MO; назначенная QC после done MO; полный MRP backorder/multi-lot | Не завершено | Открытый GAP следующего среза; тестами подбора .64 не закрывать |
| C обычное решение/раздельное исполнение, заявка D | Назначения124/125 сохранены; локальные ограничения PASS | Браузер BLOCKED:64 не имеет специальных ролей C,124/125 не авторизованы. Группы не менять |
| C-G01 | .62 scrap383 отвергнут до движения, lot2455Q1 | Повторить .64; DOM-тест не заменяет прямой RPC |
| A/B/Shop Floor | .62: вход3=принято1+возвращено2,QC628FAIL; MO05316 Stock2/Q1; Shop Floor MO05320 факт5 | Регрессия .64 ещё не заявлена |
| Коллективный MRB, расширенный A, recall, D, E | Решения согласованы, завершённой реализации нет | Открыты; прежний единоличный совет не равен коллективному |
| Аппаратный сканер/принтер; отдельный полный EE ORM | Недоступно / не выполнено | BLOCKED; ввод кода и локальный адаптер не заменяют |

Состав и ограничения кандидата: [STOCK_IDENTITY_64_20261201_RU.md](STOCK_IDENTITY_64_20261201_RU.md). Установка и браузерный PASS .64 до фактической приёмки не заявляются.

## Первичные источники и способ чтения

- **F-A** — первая оригинальная PNG-схема: `codex-clipboard-c201a978-eee8-4e1a-9546-214ac646d974.png`, прочитаны узлы и стрелки, включая возврат отказанного отклонения и повторный FAIL к выбору решения.
- **F-B** — вторая оригинальная PNG-схема: `codex-clipboard-c26f8875-1054-4795-ae1a-4058418a6c20.png`, прочитаны две точки входа в контроль, три исхода, мастер/техсовет, физическое разделение компонентов и конечный изолятор.
- **P1–P7** — PDF «Міжопераційний контроль якості презентація»,7 страниц; SHA256 `15145a29880193054320cf94ff697c7f2396dc3aa1eac67fe46b7ba2fcc2fa62`. Все страницы отрисованы и визуально прочитаны, текст извлечён дополнительно. P1 — назначение процесса; P2 — инициация и псевдосерийность; P3 — сканер/исходы; P4 — ожидание и первопричина; P5 — мастер/MRB/компонент; P6 — разборка/идентификатор; P7 — окончательное списание и пополнение.
- **T** — актуализированное ТЗ из вложений `4c3e63ce-2306-407f-8ebf-9b328b3eee5d` и `a17ab92c-fd51-43ca-bfde-4c36229c5bbf`; SHA256 обоих `5f663ae83ae22da73acd98d8bd76caf5921725109a03e84db9baca5cb50f4c02`. Это одинаковый текст, не два разных ТЗ.

Исходники, отрисованные страницы, извлечённый текст и новые браузерные наблюдения сохранены локально в `output/quality-compliance-20261201/`. Старые отчёты — история прежней приёмки, не доказательство новых требований. IMPLEMENTED ниже означает наличие реализации по коду, а не новую полную Enterprise/браузерную приёмку.

## Карта файлов и существующих тестов

Все пути ниже относительно `extra-addons/quality_vataga/`, если не указан другой модуль.

| Код | Файл / существующая ответственность |
|---|---|
| A-ST | `models/incoming_stock.py`: IncomingMove, IncomingWarehouse, IncomingQuant |
| A-H | `models/incoming_hold.py`: `_inspect`, `_execute`, `_check_stock`, `_release_stock`, `_return_supplier`; inspection/operation/wizard |
| A-Q | `models/incoming_quality.py`: `_start_checks`, `_sampling_passed`, `_record_failure_alert`, IncomingAlert server guards |
| A-UI | `models/incoming_ui.py`, `views/incoming_quality_views.xml`: стандартное поступление, hold и мастера |
| QC | `models/quality_check.py`: `_get_in_process_sample_quantity`, `_get_in_process_registration_quantity`, `_create_measurement_samples`, `update_measurement_visual_result`, `_validate_measurement_can_pass`, `write`, `action_open_quality_recheck` |
| SAMPLE | `models/quality_check_sample.py`, `quality_check_measurement_value.py`: результаты, комплектность, snapshots и история предварительных исправлений |
| B | `models/production_release.py`, `production_release_plan.py`, `production_release_stock.py`: факты, консервативный план и стандартный выпуск |
| Q-ST | `models/stock_quarantine.py`, `mrp_quality_quarantine.py`: запреты quant/move/move.line, регистрация выработки, производственный карантин |
| C | `models/production_quality_case.py`: `_quality_ensure_production_case`, `_production_residual_scope`, `_execute_production_residual`, compute статусов |
| C-A | `models/production_case_authority.py`: `_authority_lock`, `_authority_event`, ordinary confirm/execute/revoke, board escalation/approval |
| C-ST | `models/production_case_stock_guards.py`, `production_residual_plan.py`, `production_residual_stock.py`: C-G01, доказанный остаток, стандартный scrap |
| MRB | `models/quality_alert.py`, `quality_alert_quarantine.py`, `quality_alert_full_control_line.py`, `views/quality_alert_views.xml`: прежний единоличный совет и whole-batch операции |
| UI | `views/production_case_views.xml`, `production_release_views.xml`, `quality_check_views.xml`, `static/src/components/measurement_matrix/*` |
| SEC | `security/production_case.xml`, `incoming_quality.xml`, `production_release.xml`, `technical_board.xml`, `ir.model.access.csv` |
| tA | `tests/test_incoming_stock.py`, `test_incoming_quality.py` |
| tB | `tests/test_production_release_plan.py`, `test_production_release_stock.py` |
| tC | `tests/test_production_residual_plan.py`, `test_production_residual_stock.py` |
| tQC | `tests/test_quality_check_measurement_matrix.py`, `test_quality_check_production.py`, `test_quality_check_product_quantity.py` |
| tMRB | `tests/test_quality_technical_board.py` |
| tJS | `static/tests/measurement_matrix_tests.js`, `shop_floor_workorder_validation_tests.js`, `shop_floor_my_workorders_tests.js` |

`NEW:<ID>` означает обязательный будущий сквозной/негативный тест, которого пока нет; это не выполненный тест. `t*` — найденный существующий файл, его полный EE-прогон отдельно ограничен доступным контуром. Для каждого stock-теста критерий включает реальные move lines/quants/резервы и отсутствие побочных операций, не только UI-статус.

## A. Входной контроль: все узлы, переходы и конечные состояния F-A

| ID | Источник | Требование / переход | Реализация .58: файл, метод | Статус | Изменение | Критерий приёмки | Тесты |
|---|---|---|---|---|---|---|---|
| A01 | F-A:поступление→карантин; T3 | Автоматическая изоляция входа | A-ST IncomingMove; Q-ST guards | IMPLEMENTED | Сохранить CAB/incoming opt-in, проверить актуальный контур | Полученное вQ, обычное резервирование0 | tA |
| A02 | F-A:блокирование; T3 | Нельзя использовать до решения | Q-ST quant/move guards; A-ST IncomingQuant | IMPLEMENTED | Регрессия всех стандартных путей | Ни подбор, ни потребление, ни inventory/RPC обход | tA; NEW:A02-ALT |
| A03 | F-A:выборочный; T3 | Настраиваемая выборка и критерии | A-Q `_start_checks`, quality.point fields | IMPLEMENTED | Не менять sampling policy на выдуманный план | Без настроенного плана нет auto-release | tA |
| A04 | F-A:OK→склад | Выпуск после всех обязательных PASS | A-Q `_sampling_passed`, A-H `_execute` | IMPLEMENTED | Сохранить | Все required QC_PASS → только доступное количество | tA |
| A05 | F-A:выявлено→Alert | FAIL автоматически сообщает и удерживает | A-Q `_record_failure_alert` | IMPLEMENTED | Проверить multiple lines/checks | Один связанный Alert, исходный FAIL неизменен | tA |
| A06 | F-A:швидке→повернуто | Быстрый возврат без обязательного100%контроля | A-H `_return_supplier`, `_execute` | IMPLEMENTED | Сохранить связь реальному входу | Возврат изQ с origin-returned move, не изStock | tA |
| A07 | F-A:решение→суцільний | Переход к100%контролю | A-H `_inspect`, A-UI wizard | IMPLEMENTED | Сохранить | good+bad≤unchecked, автор/причина | tA |
| A08 | F-A:придатні→склад | Частично выпустить годное | A-H `_execute('release','good',...)` | IMPLEMENTED | Сохранить | good уменьшается ровно на done move | tA |
| A09 | F-A:брак→выбор с разделением | Несколько разных решений одного случая | A-H только release/return и buckets | PARTIAL | Единый журнал количественных назначений/исполнений новых решений | Одна физическая часть не расходуется двумя решениями | tA; NEW:A09-MIX |
| A10 | F-A:часткове повернення→закрыто | Частичный возврат плохого | A-H `_return_supplier` | IMPLEMENTED | Не закрывать весь случай при оставшемсяQ | Возвращено ровно выбранное; остаток сохранён | tA |
| A11 | F-A:дозвіл→конструктор/GQAR | Разрешение на отклонение с согласованием | MRB accept_as_is не является этим маршрутом; incoming board actions запрещены | MISSING | Отдельное согласование scope через подходящий стандартный Approvals | Только согласованный bad-scope допускается; исходный FAIL | NEW:A11-APPROVE |
| A12 | F-A:відмовлено→выбор | Отказ отклонения возвращает к выбору | Нет входного deviation workflow | MISSING | Снять невыполненное назначение с аудитом отказа | Нет stock move; доступен новый выбор того же остатка | NEW:A12-REJECT |
| A13 | F-A:Інший→ручне | Комментарий и ручная обработка | В A-H нет kind other | MISSING | Небухгалтерское решение с обязательным текстом; никаких автоматических движений | Комментарий есть, количество остаётся удержанным до законного документа | NEW:A13-OTHER |
| A14 | F-A:списання→изолятор/списано | Входной scrap/утилизация | A-H kind только release/return; стандартный raw scrap Q закрыт | MISSING | Проверенный scope и standard stock.scrap | bad изQ списан один раз, не повторно после перевода в изолятор | NEW:A14-SCRAP |
| A15 | F-A:ремонт/доопрацювання→физическое | Фактическая операция ремонта входа | Нет связи incoming с repair.order | MISSING | Standard Repair, назначение и количественный scope | Нельзя repair одновременно return/scrap/release | NEW:A15-REPAIR |
| A16 | F-A:ремонт→повторний | Управляемая новая QC после ремонта | QC `action_open_quality_recheck` всегда запрещён | MISSING | Новый закрытый repair→QC lifecycle; исходный FAIL не менять | QC возможна только после реально завершённого ремонта конкретного scope | NEW:A16-RECHECK |
| A17 | F-A:повторний OK→склад | Успешный повторный контроль разрешает остаток | Нет incoming recheck-release | MISSING | Разрешение новой QC-попытки + реальный stock scope | Выпуск проверенной части без повторного прихода | NEW:A17-PASS |
| A18 | F-A:повторний FAIL→знову→выбор | Повторный брак возвращается к решению | Нет маршрута попыток | MISSING | Новый цикл решения, сохраняющий обе QC | ОстатокQ сохранён, вся история доступна | NEW:A18-FAIL |
| A19 | F-A:конечные состояния; T3 | Общий материальный баланс | A-H `_compute_balances`, immutable operations | PARTIAL | Расширить баланс repair/assigned/scrapped без double-count | received=accepted+returned+scrapped+held, assigned подмножествоheld | tA; NEW:A19-BALANCE |
| A20 | F-A; T8 | UI обычного поступления | A-UI; A-Q IncomingAlert | IMPLEMENTED | Новые решения через формы/мастера/связи, не второй stockUI | Работник начинает из receipt, видит актуальные допустимые действия | NEW:A20-UI; прежняя UI-приёмка не новыйPASS |

## B. MO/Shop Floor, физическая идентичность и матрица

| ID | Источник | Требование / переход | Реализация .58: файл, метод | Статус | Изменение | Критерий приёмки | Тесты |
|---|---|---|---|---|---|---|---|
| B01 | F-B:MO→изготовление; P2 | Встроенный операционный QC | QC; Q-ST set_qty_producing; ShopFloor assets | IMPLEMENTED | Не переписывать регистрацию | Матрица следует подтверждённой фактической выработке | tQC,tJS |
| B02 | F-B:закрытиеMO→контроль; P2 | Контроль фактического закрытого MO | QC `_get_in_process_sample_quantity`; posted move source | PARTIAL | Отделить исходный QC от поздней назначенной проверки | После закрытия QC на факт, без второго production move | tQC; NEW:B02-POSTMO |
| B03 | P2; T4.B1 | Отдельная проверка по решению ВТК/MRB | Свободный recheck запрещён; назначенный процесс отсутствует | MISSING | Явное назначение/цель/scope, собственная QC-попытка | Новая QC не переписывает старую, не выпускает случайно заново | NEW:B03-ASSIGNED |
| B04 | F-B:количество предыдущей операции | Количество получено с предыдущей операции | QC WO/MO registered/output quantity; нет unit-handoff | PARTIAL | Подтверждённая передача идентифицированных единиц | Нет контроля ещё не полученных/утраченных деталей | tQC; NEW:B04-HANDOFF |
| B05 | P2; T4.B2 | Общее lot + индивидуальный suffix | SAMPLE sample_number уникален только внутри QC | MISSING | Отдельная физическая unit identity без сменыtracking | 000595-001 и т.д. связаны с lot и физической единицей | NEW:B05-UNIT |
| B06 | P2 | Жёсткая связь строки QC с деталью | Нет unit_id на SAMPLE | MISSING | M2O на неизменяемую identity + уникальностьcheck/unit | Один physicalunit в однойматрице один раз | NEW:B06-BIND |
| B07 | P2; T4.B2 | Печать этикетки и сканируемый код | Нет label report для sample/unit | MISSING | Standard QWeb/barcode report; повторная печать того же ID | Reprint не создаёт unit; scan возвращает ту же деталь | NEW:B07-LABEL |
| B08 | T4.B2; F-B:операции | Идентичность между операциями/backorder | B намеренно не сопоставляет sample_number | PARTIAL | Явный перенос доказанных units, backorder не копирует identity как новую | Нет фиктивных связей историческим данным | tB; NEW:B08-LINEAGE |
| B09 | P3 | Quick Pass конкретнойдетали | QC только ручной visual/value RPC; scanner отсутствует | MISSING | Узкий scan→провереннаяunit→visual-pass, обычная форма | Только нужная unit текущего QC; автор/время | NEW:B09-SCAN |
| B10 | P3; T4.B3 | Повторный/неизвестный scan | Нет scan API | MISSING | Идемпотентный scan и серверная валидация | Повтор no-op; неизвестныйкод отказ без изменений | NEW:B10-REPEAT |
| B11 | T4.B3 | Чужая lot/операция scan | Нет scan API | MISSING | Проверка scope и identity custody | Обе попытки отвергнуты до измененияматрицы | NEW:B11-FOREIGN |
| B12 | T4.B3; P6/P7 | Scan погашенной/списаннойдетали | Нет lifecycle unit | MISSING | Терминальные unit states и проверка всех публичных путей | Нельзя пройти/потребить погашенную unit | NEW:B12-RETIRED |
| B13 | P3; T4.B3 | Quick Pass не заменяет numeric | QC `_validate_measurement_can_pass` уже проверяет параметры | PARTIAL | Scan не подставляет измерения и не завершает QC автоматически | Обязательный numeric pending/FAIL не становитсяPASS | tQC; NEW:B13-NUMERIC |
| B14 | P3 | Ручная фиксация отклонений | QC update_measurement_value/visual; SAMPLE snapshots | IMPLEMENTED | Сохранить | Измерения и исходныеотклонения читаются изAlert | tQC |
| B15 | F-B:всёOK→прохождение→склад; P3 | Полный выпуск PASS | B plan/full release | IMPLEMENTED | Регрессия с identities | Stock всё, Q0, общийlot | tB,tQC |
| B16 | F-B:частичноOK→придатні→склад; P3 | Частичный выпуск пригодных | B single-QC lot/confirmedserial | PARTIAL | Расширить только на доказанные units несколькихопераций | 5=3Stock+2Q, ровно нужные IDs | tB,tQC; NEW:B16-UNITS |
| B17 | F-B:частичноOK→брак→изолятор; P3 | Удержание плохойчасти с тем жеlot | B + Q-ST | PARTIAL | Unit allocations поверх стандартныхstockmoves | Общийlot сохранён, плохиеIDs не доступны производству | tB,tC; NEW:B17-AVAILABILITY |
| B18 | F-B:всёбрак→невдалий→изолятор; P3 | Полное удержание FAIL | B plan | IMPLEMENTED | Регрессия | Stock0/Qвсё, ни один unit не освобождён | tB,tC |
| B19 | T4/T10 | Незавершённые обязательныеобразцы | B plan pending_checks/pending_samples | IMPLEMENTED | Сохранить ранее согласованное завершение всегоscope | Непроверенное не выпущено; без fakePASS | tB,tC |
| B20 | P2/P3; T8 | Lot/serial не смешивать | B serial specialcase, Q-ST identity guards | PARTIAL | НезависимыйunitID, nativeSN остаётся отдельнымполем | Tracking товара не меняется, historicalmappingне создаётся | tB; NEW:B20-TRACKING |

## C. Изолятор ожидания, Alert и решения

| ID | Источник | Требование / переход | Реализация .58: файл, метод | Статус | Изменение | Критерий приёмки | Тесты |
|---|---|---|---|---|---|---|---|
| C01 | F-B:изолятор→Alert; P4 | Автоизоляция и каноническийAlert | C `_quality_ensure_production_case`, Q-ST | IMPLEMENTED | Сохранить | FAIL не требует введённой причины для созданияAlert | tQC:multiple_qcs_and_repeats; tC |
| C02 | P4; T5.C1 | MO/WO/lot/измерения/отклонения | C evidence/check_ids; QC description | PARTIAL | Добавить physicalunit IDs после B05 | Snapshot исходногоFAIL не переписан | tQC; NEW:C02-UNIT-EVIDENCE |
| C03 | P4 | Четыре первопричины стандартнымRootCause | Native `reason_id` есть; все4 значения реально найдены вUI01.12 | PARTIAL | Не создавать второй справочник; gate перед решением | Неизвестнаяпричина не мешаетAlert/эскалации, но нет окончательногорешения безпричины | NEW:C03-ROOT |
| C04 | P4; T5.C1 | Обязательность и история первопричины | C-A не проверяетreason_id и не фиксирует его вdecision | MISSING | Сервернаяпроверка/неизменныйаудит, freeze после решения | Import/RPC не подменяют cause утверждённогорешения | NEW:C04-AUDIT |
| C05 | F-B:мастер→брак; P5 | Мастер подтверждаетобычныйscrap, другойскладисполняет | C-A ordinary confirm/execute, SEC | IMPLEMENTED | Завершитьролевуюприёмку124/125 | РазныеUID, released3защищены, scrapтолько2 | tQC:authority_ordinary_separate_actors_and_idempotent_scrap; browserBLOCKEDauth |
| C06 | F-B:мастер→разборка; P5 | Решение о физическойразборке | C `_execute_production_residual` только ставитDrequested | PARTIAL | РеальныйD с новымконтролируемымexecutor | Заявка не считаетсяразборкой; новыйunbuild толькопо scope | tQC:authority_ordinary_d_request_has_no_stock_movement; NEW:D01 |
| C07 | F-B:критическое→командасовета; P5 | Передача критического/неочевидного | C-A action_send_for_board_approval; native team_id | PARTIAL | Связать подходящуюMRBteam/approvaltemplate, не выдумыватькритичность | Ручнаяпричина и выбраннаякоманда; обычныйrouteнеподменён | tQC:authority_critical_keeps_board_executor_and_rejects_master; NEW:C07-TEAM |
| C08 | P5 | Коллективное консенсусноесогласование | MRB одинapproval_user_id/is_approved | CONFLICT | Standard Approvals request/approverlines, согласованныйсостав/правила | Одинголос не даётбольше разрешений, чем реальныйсогласованныйquorum | NEW:C08-MRB |
| C09 | P5 | Расследование/комментарии/история | Native Alert/chatter/team + C-A immutableevents | PARTIAL | Связать расследование и версию коллективногорешения | Всеголоса/отказы/измененияпредложенияпрослеживаются | tMRB; NEW:C09-HISTORY |
| C10 | P5 | MRB инициирует100%входнойконтроль компонентов | Нет sourcecomponent→incoming investigation | MISSING | Реальныеconsume lines/receiptlinks + новый quarantineinspectioncase | Без переписывания первоначальногоreceipt/QC | NEW:C10-RECALL |
| C11 | T5.C4 | Зарезервированное/потреблённое/разныесклады | A работает только первичныйincomingCAB | MISSING | Scope остатков и обработка резервов до изоляции | Потреблённое не возвращается фиктивно, резервы не исчезают скрыто | NEW:C11-RESERVES |
| C12 | T5.C2/T8 | Сохранностьreleased3 и идемпотентность | C-ST residual_scope/check_residual_stock/guards | IMPLEMENTED | Не ослаблять при новыхветках | Одинsource неисполняетсядвумя stockрешениями | tC; tQC:stage_c_g01_* |

## D/E. Разборка, замена, окончательное выбытие и пополнение

| ID | Источник | Требование / переход | Реализация .58: файл, метод | Статус | Изменение | Критерий приёмки | Тесты |
|---|---|---|---|---|---|---|---|
| D01 | F-B:разборка; P5/P6 | Standard mrp.unbuild по подтверждённомурешению | C unbuildguard запрещает; legacy MRB._unbuild_board_batch дляцелоговыпуска | MISSING | CheckedDexecutor изреальногоQ, неCABStock | Только доказанныеизолированныеbadunits расходуются | NEW:D01-UNBUILD |
| D02 | P6; T6 | Реальныйсостав и потребление | Legacy `_unbuild_board_batch` частичнаяtraceпроверка | PARTIAL | Проверитьactualconsume/produceMRO/lot/SN на ERP-UA | Нельзя создать компоненты толькоизcurrentBoMбезфакта | tMRB; NEW:D02-COMPOSITION |
| D03 | F-B:физическийподіл; P6 | Подтверждениепригодных/испорченных | Нет recovery/inspectionledger | MISSING | Quarantineвыходов и фактическийконтроль | receivedкомпонентов=good+bad+pending поSKU/UoM/lot | NEW:D03-SORT |
| D04 | F-B:врятовані→складновыхзаказов; P6 | Выпусквосстановленныхгодных | Legacy unbuild возвращаетвproduction.location_src_id безinspection | CONFLICT | Сначалаизолированнаясортировка, затемstandardtransfer | Good доступенновымзаказам; pendingне резервируется | NEW:D04-RELEASE |
| D05 | F-B:зіпсовані→брак→изолятор; P6 | Badкомпоненты→окончательноесписание | Нет C/Dcomponentexecutor | MISSING | Отдельныйbadscope иstandardstock.scrap | Не double-scrap послеinternaltransfer | NEW:D05-SCRAP |
| D06 | P5/P6; T6.D1 | Аннулироватьидентификатор разобраннойдетали | ФизическихunitIDs/lifecycle нет | MISSING | Погашениеunit сaudit, безудаленияstock.lot | Releasedgoodс темжеобщимlot живы; retiredIDневозобновим | NEW:D06-RETIRE |
| D07 | P6:«номерзнищується»; T6.D1 | Уничтожениеобщегоlotне должносломатьживыеизделия | Native stock.lot систорией | CONFLICT | ИнтерпретацияактуализированногоТЗ: погаситьunit, общийlotсохранить | Трассировка иqty3сохранены послеразборки2 | NEW:D07-SHAREDLOT |
| D08 | P6:«неприв'язані»; T6 | Доступностькомпонентов независимоотbadполуфабриката | Нет managedD | MISSING | Снятьоперационнуюблокировку толькопослеcomponentPASS, историюнеудалять | НоваяMO потребляетgoodcomponent ссохранённымtrail | NEW:D08-REUSE |
| D09 | P5; T6.D2 | Заменаодногокомпонента безполнойразборки | Нетrepair.orderintegration | MISSING | StandardRepair add/remove/recycle + новыйQCscope | Дефектныйснятыйкомпонент учтёноднимдвижением; заменафактическирасходована | NEW:D09-REPLACE |
| D10 | T6.D2 | Нельзя списать уже потреблённоекомпонентноеколичествоизStockповторно | Cguards защищаютC, но managedремонтотсутствует | PARTIAL | Документироватьснятиеизизделия вrepair, затемвыбытие, нефиктивныйrefund | НетотрицательногоStock/двойногорасхода finishedMOcomponent | NEW:D10-REMOVED |
| D11 | P5; T6.D2 | Потребностьвзамене и контрользамены | Нетrepair→replacement→QC связей | MISSING | Reservation/procurement стандартногоRepair, управляемаяQCпослезавершения | Нетсвободного re-QC/непроверенноговыпуска | NEW:D11-AFTERREPAIR |
| E01 | F-B:итоговыйизолятор; P7 | Отличатьожиданиеотокончательноговыбытия | Q-ST internalQ и C standardvirtualscrap ужеразличны | IMPLEMENTED | Показатьраздельныестатусы/количества во всехновыхветках | Terminalscrap не считаетсяwaitingQ | tC; NEW:E01-ALLROUTES |
| E02 | P7 | Окончательнобракнедоступенпроизводству | stock.scrap ведётвvirtualinventorylocation | PARTIAL | Терминальныйunit guard во всех путяхвозврата/сканирования | Ниunitниqty не возвращены альтернативнымstockдокументом | tC; NEW:E02-NORETURN |
| E03 | P7; T7.E1 | Автозаявкаилиуведомлениепофактическомудефициту | C scrap задаётshould_replenish=False, notificationотсутствует | MISSING | Сначалаявнаяpolicy; предпочтительностандартнаяactivity/replenishment | Нетсобытиядодone; повтородинраз; дефицитучитываетsupply | NEW:E03-SHORTAGE |
| E04 | T7.E1 | Переиспользоватьзакупочныйпроцесс | Вактуальнойstagingестьapprovals_purchase_vataga.10, procurement/orderpoints | PARTIAL | Не дублироватьrequest/PO; не вызывать purchase-onlyпротокол MRB | Нетauto-confirmedPO; обычныезакупки/согласованиянеизменны | NEW:E04-INTEGRATION |
| E05 | T7.E1 | ОтличатьBuycomponents отMakeполуфабрикатов | Стандартныеproduct/routes/sellers/orderpoints есть | PARTIAL | Policyпо маршруту/незакрытойпотребности; непокупноенеRFQ | Смешанныеroutes/покрытыйдефицит не даютложнуюзакупку | NEW:E05-ROUTE |
| E06 | P7; T7.E1 | Запасы/заказы/потребность/дедупликация | Нет связывающегоqualityevent | MISSING | Уникальныйeventkey+nativeforecast/queuedactivityscope | Несколькособытий не дублируютодиннепокрытыйдефицит | NEW:E06-CONCURRENT |

## Общие инварианты и конфликты

| ID | Источник | Требование | Реализация .58 | Статус | Изменение | Критерий приёмки | Тесты |
|---|---|---|---|---|---|---|---|
| X01 | T8/T12 | StandardOdoo, безручныхquants/параллельногосклада | A/B/C используютstockmoves/scrap | IMPLEMENTED | Новыемаршрутытолькостандартныедокументы | Quantsследуютdone movement, ненапрямуюwrite | tA,tB,tC; NEW:X01 |
| X02 | T8 | ACL+RPC/import+company | SEC+C/A/Qguards | PARTIAL | Все новыеmodels/publicactions с темижеграницами | ЧужойUID/company/defaultcontext не даютобход | tA,tQC,tMRB; NEW:X02 |
| X03 | T8 | Конкуренция+идемпотентность | MO/Alert/quantlocks, uniques вA/B/C | PARTIAL | Стабильныйпорядокlocks/unitallocations/decisions | Дваисполнителя→одиндокумент илибезопасныйconflict | tA,tC; NEW:X03 |
| X04 | T8 | ИсторияQC/решений/старыхданных | C/Aimmutableaudit, failguard; oldrecheckcompatfields | IMPLEMENTED | Нетbackfillфиктивныхunits; толькоявныеновыеоперации | UpgradeнепереписываетQC/lot/moves | tQC,tMRB; NEW:X04-UPGRADE |
| X05 | T8 | ПростойукраинскийUI | UI/A-UI существуют; technicallabelsчастичноанглийские | PARTIAL | Nativeforms/smartbuttons; labelsдляновыхполейuk | НетотдельногосложногоJSstockинтерфейса | tJS; NEW:X05-UI |
| X06 | T12 | Толькоstaging/тестовыедокументы | ПрежняяприёмкасохранилаBLOCKED | IMPLEMENTED | Сохранятьвсеограничения | Нетизмененийproduction/main/реальныхправ | Review+новыеbrowserreceipts |
| X07 | T10 | EE/браузерпослеустановки | Ранее93контрактныхтеста неравныEE | PARTIAL | Отдельнаяреальнаяприёмкакаждогомаршрута | BLOCKEDнепревращёнвPASS; фактическиеостаткидоказаны | NEW:X07-ENDTOEND |
| X08 | T8 | Неизбыточнаяархитектура | СтарыеfullcontrolиAinspectionпохожи, нонеэквивалентны | PARTIAL | Неунифицироватьбезmigrationproof; убратьтолькодоказанныедубли | Legacyдокументычитаются, новыйпроцесс неимеетдвухавторитетныхбалансов | Code review |

## Ключевые результаты аудита

1. Две схемы и презентация согласуются по основному потоку; P2/P3 существенно уточняют физическую идентификацию, которой раньше не было. Без неё нельзя просто снять ограничение B на несколько операций.
2. «Уничтожить номер партии» P5/P6 буквально противоречит общему lot у good/bad в P3. Актуализированное ТЗ разрешает конфликт: погашать индивидуальный ID разобранного изделия, сохранять общийlot и историю.
3. «Компоненты больше не связаны с бракованной партией» P6 следует понимать как доступность для новыхзаказов послеcomponentPASS, не удаление traceability.
4. Прежнийсовет единоличен. Он сохранён ради действующего маршрута, но **не считается коллективным MRB**. Нужно согласовать composition/quorum/rejection, а не заменять одним чекбоксом.
5. Стандартный RootCause уже содержит нужные4 причины в staging; новый справочник/selection не нужен. Не хватает серверной обязательности и аудита в момент решения.
6. `action_open_quality_recheck` намеренно выключен. Нельзя включить свободное копированиеQC радиB03/A16/D11: нужен связанный repair/assignment workflow.
7. Legacy `_unbuild_board_batch` не годится какC/Dexecutor: whole-batch предположения и возвраткомпонентов без сортировки. Его нельзя глобально заменить или разблокироватьrawunbuild.
8. A требует два полномочия одновременно приrelease (QualityUser+StockUser); это реальное ограничение, но отменять его без согласования нельзя. C уже используетразныхmaster/executor; новыеMRBправа также не расширятьмолча.
9. `quality.alert.full.control.line` не дублирует безопасныйmaterialledger `quality.incoming.inspection`: первое — старыйсовет/декларативныерезультаты, второе — баланс/исполнениевхода. Автоматическоеслияниеопасно. Старые rework/recheckполя сохраняютисторию/совместимость; по одному отсутствиюкнопки удалятьих нельзя.
10. Scope CAB/newopt-in сохраняется до отдельногорешения. Новое требованиеmultiwarehouse не разрешаетавтоматическиизолироватьостатки/сниматьрезервывдругихскладах.

## Следующий независимый шаг

Однозначная минимальная часть: C03/C04 — стандартная первопричина обязательна перед окончательным ordinary/board решением, автоматический Alert и расследование/эскалация без установленнойпричины разрешены. Использовать существующие поля `reason_id` и неизменяемое `quality.production.case.decision.reason`, без новых ролей/справочника/складскойлогики. Это не закрывает коллективныйMRB, B-unit-traceability, A-remediation, D илиE.

До реализации влияющих наостатки частей требуется согласованный проект по [ARCHITECTURE_AND_DECISIONS_20261201_RU.md](ARCHITECTURE_AND_DECISIONS_20261201_RU.md). Прежние D-01–D-09 пересмотрены и не считаются утверждёнными.

## Стабилизация .79: актуальные 78 требований

Полная текущая оценка реализации; результаты браузера отделены от локальных. L79 — [отчёт стабилизации](STABILIZATION_79_20261203_RU.md). Неизменённые требования сохраняют явно указанные исторические доказательства .78 и прежних версий, без заявления о повторном тестировании.

| ID / источник | Требование | Реализация .79 | Доказательства и ограничения |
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
| B01 F-B/P2 | Встроенная операция ВТК и Shop Floor | **IMPLEMENTED** — QC quantity/registration + native WO | BR78 родитель 16548 и сборка 16549, реальные регистрации 5 и завершение WO |
| B02 F-B/P2 | Матрица на фактический закрытый MO | **IMPLEMENTED** — posted source/automatic samples | BR64–78; нет второго производственного прихода |
| B03 P2 | Отдельная назначенная post-MO QC ВТК/советом | **IMPLEMENTED** — `production_assigned_inspection.py`, `production_assigned_case.py` | BR69–71: scope1 при MO5, несколько обязательных QC/assigned cases; не свободное копирование результата |
| B04 F-B количество предыдущей операции | Явная передача фактически полученных деталей | **IMPLEMENTED** — `production_unit_continuation.py` + native consumption | BR68 три MO; BR71 serial continuation; no sample-index mapping |
| B05 P2 | Общий lot+уникальный suffix | **IMPLEMENTED** — `production_unit.py`, SQL unique/locks | BR78 parent296–300/newFG301–305, общий lot каждой номенклатуры |
| B06 P2 | Физическая деталь жёстко связана со строкой матрицы | **IMPLEMENTED** — sample.unit_id/check-unit unique | BR78 одинаковые ID в двух QC с обратным порядком; L78 |
| B07 P2 | Этикетка/QR/reprint без новых ID | **IMPLEMENTED** программно — QWeb/barcode report | BR61–63 PDF/reprint; hardware BLOCKED, новый физический оттиск NOT TESTED |
| B08 T/операции | Тот же ID той же детали; новый SKU новый ID и actual parents; backorder без дублей | **IMPLEMENTED** — continuation/parent partition и исправленный native Duplicate/backorder | L79: новый черновик без прежних IDs/lot/disposition/move lines; explicit quarantine commands запрещены. Browser79 PENDING. |
| B09 P3 | Quick Pass только конкретной физической детали | **IMPLEMENTED** — native barcode mixin + `bind_production_unit` | BR78 ввод реальных кодов через мастер; hardware не тестировался |
| B10 P3/T | Повторный/неизвестный scan | **IMPLEMENTED** — идемпотентность, scope/identity guards | Local negative; прежние B browser repeats; на 78 не все альтернативы повторены |
| B11 P3/T | Чужая партия/операция отклоняется | **IMPLEMENTED** — unit scope/company/product/source | Local; BR64/77 bad/непотреблённый parent rejection |
| B12 P6/P7 | Нельзя использовать погашенный/потреблённый/bad-ID | **IMPLEMENTED** в идентифицированном CAB-подборе — `_check_stock_selection` | Local D terminal tests; BR64/71/77 consumed/bad denied. Все возможные virtual-return пути отдельно E02 |
| B13 P3 | Quick Pass не заполняет обязательные измерения | **IMPLEMENTED** — обычная validation matrix/ZVT сохранена | Local numeric pending/FAIL; end-to-end с аппаратным scanner BLOCKED |
| B14 P3 | Ручные отклонения и история | **IMPLEMENTED** — measurement values/visual/snapshots | BR78 QC690: 3PASS2FAIL, read-only после завершения |
| B15 F-B/P3 allPASS | Полный выпуск good | **IMPLEMENTED** в поддержанном CAB scope — полный выпуск и native picking links | AUD-REL01 исправлен: обе стандартные связи move_id/picking_id. Native Stock full/lot tests PASS; browser79 PENDING. |
| B16 F-B/P3 partial | Выпуск только доказанного good после всех mandatoryQC | **IMPLEMENTED** в поддержанном CAB scope — частичный выпуск и native picking links | L79 partial5→3Stock+2Q, точный lot и IDs; назначенный QC/recall используют тот же исправленный исполнитель. Browser79 PENDING. |
| B17 F-B/P3 bad | Bad остаётся изолированным с тем же lot | **IMPLEMENTED** — Q guards/unit allocation | BR78/R03 bad304/305 в Q2, good301–303 в Stock3, reserved0 |
| B18 F-B/P3 allFAIL | Вся партия удерживается | **IMPLEMENTED** — conservative B planner | BR62/71 и полный FAIL legacy683; L78. Alert70 R03 Stock0/Q2 |
| B19 T | Pending обязательные образцы не выпускаются | **IMPLEMENTED** — pending_checks/pending_samples | BR69/75/76; L78. Нет выпуска по незавершённому scope |
| B20 P2/P3/T | Lot/SN не смешиваются, tracking не переключается | **IMPLEMENTED** в CAB scope | BR71 отдельные native SN/backorder; local D serial. Другие склады и собственники не добавлены автоматически |
| C01 F-B/P4 | Автоизоляция и один канонический Alert | **IMPLEMENTED** — `_quality_ensure_production_case` и unique scope | BR78 Alert99/disp46, mandatoryQC690+691 без второго Alert |
| C02 P4 | MO/WO/lot/unit/измерения/отклонения в истории | **IMPLEMENTED** — immutable evidence + related QC/sample | BR78/R03:001–005, bad004/005, WO в 691, parent trace, initialFAIL690 |
| C03 P4 | Стандартные четыре Root Cause | **IMPLEMENTED** — native reason_id, без второго справочника | Существующие четыре значения установлены прежней UI-сверкой; gate до решения, не до авто Alert |
| C04 P4/T | Обязательная причина и freeze/audit решения | **IMPLEMENTED** — `_require_production_root_cause`, immutable event/snapshot | Local negative; причины первоначального расследования могут быть ещё неизвестны |
| C05 F-B/P5 | Мастер решает ordinary, другой назначенный склад исполняет | **IMPLEMENTED** — `production_case_authority.py` | Local separate actors/dual-role denied. Browser BLOCKED:124/125 нет сессий;64 не Master/Executor |
| C06 F-B/P5 | Заявка разборки не равна реальной разборке | **IMPLEMENTED** как разделение этапов; реальное D ограничено | Local Drequest no movement; R03 Alert74 всё ещё до подтверждения, не выполненная D-заявка |
| C07 F-B/P5 | Ручная critical escalation с причиной/выбранной командой | **IMPLEMENTED** — Master-only escalation; обязательная коллективная политика новых/невыполненных C | AUD-MRB01: без категории send/approve/execute запрещены с сообщением настройки. Существующие роли не меняются; browser role scenario BLOCKED. |
| C08 P5/уточнение 01.12 | Единогласие всех обязательных участников одной версии | **IMPLEMENTED** — обязательный коллективный MRB C; все настроенные обязательные собственные голоса одной версии | L79: отсутствие настройки не переводит в single-approver; два отдельных local actors, refusal/rework/policy/races. Два browser voters BLOCKED. |
| C09 P5 | Комментарии/отказ/пересмотр/история всех голосов | **IMPLEMENTED** настроенного MRB — native requests/approvers/revisions | BR72 requests2102/2103/2104, refusal/rework/policy; два разных browser voters BLOCKED |
| C10 P5 | MRB инициирует полный контроль подозрительных компонентов | **PARTIAL** — `component_recall*`, actual consumption→free CAB→QC | BR75/76 receipt7−consume2−consume2=free3; reserved/другие склады исключаются. Для обычного lot FAIL безопасно удерживает весь scope; дальнейшая полная обработка не завершена |
| C11 T | Учесть использованное, резерв, несколько складов | **PARTIAL** — исключения/доказательства сохраняются; consumed не восстанавливается | Local reservations/owner/package; reserved не снимается; полноценный downstream recall/multiwarehouse settlement отсутствует |
| C12 T | Только доказанный остаток 2 из 5, repeat не двигает good3 | **IMPLEMENTED** защищённого C — residual_scope, guards, uniques, locks | Local207, negative C-G01; BR78 Stock3/Q2 и отказ обычного unbuild. Положительное C-исполнение browser BLOCKED |
| D01 F-B/P5/P6 | Native unbuild по подтверждённому решению только из Q | **PARTIAL** — `production_disassembly*` для C+unit proof | Local native unbuild2 и 1+1 PASS; положительный browser D BLOCKED; ordinary/raw/continuation/byproducts boundaries |
| D02 P6/T | Восстановить только фактически потреблённый состав | **PARTIAL** — точный parent partition/rawlines/recovery ceiling | Local multi-lot/SN PASS; обычные raw без unit IDs и состав после цепочки continuation пока не покрыты |
| D03 F-B/P6 | Физическая сортировка good/bad/pending по SKU/UoM/lot | **PARTIAL** — отдельные D QC, protected zones, B-planner, native picking | Local PASS; .78 browser positive не выполнен, generic raw не поддержан |
| D04 F-B/P6 good→Stock | Только проверенные компоненты доступны новым MO | **PARTIAL** — managedD выпускает проверенное; небезопасный legacy QC-unbuild закрыт | AUD-LEGACY-D01: отказ до согласования и в старом исполнителе. Несвязанный native unbuild PASS локально; положительный managedD browser BLOCKED, общий raw-состав вне текущего объёма. |
| D05 F-B/P6 bad→scrap | Bad-компоненты в изолятор и standard stock.scrap один раз | **PARTIAL** — `production_disassembly_scrap.py` | Local PASS, original raw qty не увеличивается; browser positive BLOCKED |
| D06 P5/P6/T | Погасить индивидуальный ID разобранного изделия без удаления истории | **IMPLEMENTED** управляемого D — state unbuilt/terminal line | Local PASS; browser terminalD NOT TESTED из-за зависимого C BLOCKED |
| D07 P6 + уточнение | Общий lot остаётся у good3, удалять его нельзя | **IMPLEMENTED** — никакого unlink lot, гасится только unit | Local PASS. Это согласованное разрешение буквального противоречия презентации, а не CONFLICT |
| D08 P6 | Компонент после PASS независим от статуса плохого FG, история сохраняется | **PARTIAL** — managedD возврат и использование проверенных componentIDs; история сохранена | Local actual consumption после PASS; legacy direct-to-Stock закрыт. Browser positiveD BLOCKED; расширение D не выполнялось. |
| D09 P5/T D2 | Замена одного компонента без полной разборки | **MISSING** — интеграции repair.order add/remove/recycle нет | Стандартный Repair сам по себе не выполняет это ТЗ |
| D10 P5/T D2 | Не списать потреблённый raw повторно из Stock | **PARTIAL** — managedD recovery/scrap учитывает реальное потребление; replacement отсутствует | Local D final scrap не ставит production_id и не создаёт ещё raw consumption; нужен Repair Remove→scrap proof |
| D11 P5/T D2 | Потребность/расход замены/повторный QC результата | **MISSING** | Нужен управляемый replacement→actual stock→QC→release lifecycle |
| D12 T частичная обработка | Одновременно scrap части bad и unbuild другой части | **MISSING** | Два unbuild1+1 есть; единого mixed scrap/unbuild подтверждённого плана нет. Нельзя объявлять это закрытым D |
| E01 F-B/P7 | Изолятор ожидания отдельно от окончательного выбытия | **IMPLEMENTED** текущих ветвей — internal Q против virtual inventory scrap | Local; BR72 native scrap385, BR74 scrap387; новый D final scrap только local |
| E02 P7 | Списанное не возвращается в обычное производство любым альтернативным путём | **IMPLEMENTED** в контролируемом QC-disposal scope — окончательный Scrap не возвращается в производство/Stock | Подтверждён native Stock RED, затем guard по проведённой scrap provenance и exact company/product/lot/location. Отдельный unrelated lot разрешён. Browser79 PENDING. |
| E03 P7/уточнение | Mail.activity закупщику после подтверждённого списания и непокрытого дефицита | **MISSING** | Существующая activity назначенной QC уведомляет инспектора, а не закупщика; это другой процесс |
| E04 T | Использовать стандартный procurement/purchase, без duplicate workflow/autoPO | **PARTIAL** — параллельный PO не создан, связки quality→shortage→activity нет | Не требуется новый модуль заявок; approvals_purchase_vataga не интегрирован этим quality-кодом |
| E05 T | Buy/Make и реальная потребность/входящий supply | **MISSING** в quality-сценарии | Наличие native routes/forecast недостаточно без фактического вызова и scope |
| E06 P7/T | Запасы/потребности/PO/incoming/notify dedup + concurrency | **MISSING** | Нужны native shortage calculation, существующий buyer, unique событие и повтор без duplicate activity |
| X01 T8 | Native Stock, без параллельного quant-ledger | **IMPLEMENTED** — native Stock без второго количественного регистра; picking linkage исправлен | AUD-REL01: новые реальные stock.move.line доступны стандартному picking. Исторические проведённые строки не исправляются массово. |
| X02 T8 | ACL, серверные методы, company/default/nested guards | **PARTIAL** — широкие проверки есть, C-G01 исправлен | L78; реальные разные C/MRB session BLOCKED; MRB01 и новые alternative-return ветви требуют проверки |
| X03 T8 | Идемпотентность/конкуренция/atomic rollback | **IMPLEMENTED** поддержанных маршрутов | Local PostgreSQL races и savepoints; full EE parallel posting BLOCKED, будущие repair/E не покрыты |
| X04 T8 | Не переписывать исходные QC/историю/старые документы | **IMPLEMENTED** текущих ветвей | BR78/R03 QC690FAIL и 691PASS; snapshots/events, no automatic historical unit backfill |
| X05 T8 | Простой украинский интерфейс | **PARTIAL** | A упрощён; C длинная форма, технические поля/английские подписи, неподходящие стандартные действия/сообщения. Нет отдельного нового JS Stock UI |
| X06 T12 | Только staging/тестовые документы, без изменения прав | **IMPLEMENTED** для текущей работы — только staging, own AQC fixtures, без изменения прав | Кандидат79 на базе b90c13201 сохраняет чужие remote commits без включения их в собственный diff. Публикация/установка PENDING. |
| X07 T10 | Полная EE/браузерная приёмка всех маршрутов | **PARTIAL** | Реальные операции 64–78 есть; C twoactors/Dpositive/multi-voter/hardware/EE ORM BLOCKED, repair/E NOT TESTED |
| X08 T8 | Минимальные сущности/нет дублирования стандартного Odoo | **PARTIAL** | Оправданные extensions и claims есть, но старые и новые маршруты/политики увеличивают сложность; см.раздел 7 |
