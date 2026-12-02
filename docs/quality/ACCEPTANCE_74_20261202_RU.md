# Приёмка .74: входное разрешение на отклонение

02.12.2026, staging, текущая авторизованная сессия64. Установлена **17.0.2.74**, commit `8e37b766c89656b78271fe87759faf210ee1f11e`. [Actions533](https://github.com/ERP-Ukraine/vataga/actions/runs/46895911184) success, ERP-UA4038 running. Штатный Apps Upgrade выполнен только для quality_vataga. В скачанном стандартным Export CSV `installed-74.csv` обе колонки latest/installed равны17.0.2.74. Это подтверждение установленной версии, а не вывод по исходникам.

Первый build4036/Actions532 упал. До повторной публикации выявлен и локально воспроизведён VIEW74-01: ошибочный XPath несуществующего inline approver tree. Исправлен в отдельном commit8e37b766, добавлен regression test. Подробности и граница адаптера — [описание .74](INCOMING_DEVIATION_74_20261202_RU.md). Отсутствующий ERP-UA traceback не заменяется утверждением о точной причине падения4036.

## Реальные операции: 5 = принято4 + списано1

| Проверка | Результат и доказательство |
|---|---|
| Исходное поступление | **PASS** [43915 CAB/IN/02762](https://vataga-staging.erpu.cloud/web#id=43915&model=stock.picking&view_type=form), origin AQC-C-TEST INCOMING74 5 GOOD3 DEVIATION1 SCRAP1, supplier5754, product12086, lot2480 AQC-C-TEST-INCOMING74-5, source move.line316535, hold25. Получено5 в Q358 |
| QC и автоматический Alert | **PASS** QC00678/678, два визуальных FAIL; одна QA00068 с обоими отклонениями. Исходная QC остаётся FAIL после всех складских операций |
| Суцільний контроль | **PASS** фактически3 good/2 bad, пользователь64, время16:02:24, обязательная причина, до принятия нет операции |
| Принятие good3 | **PASS** [43916 CAB/INT/00110](https://vataga-staging.erpu.cloud/web#id=43916&model=stock.picking&view_type=form), done, Q358→Stock161, осталосьQ2 |
| Отказ конструктора | **PASS** claim5 bad2 → [request2107](https://vataga-staging.erpu.cloud/web#id=2107&model=approval.request&view_type=form), отдельная тестовая category37 с обязательным constructor64. Пустая причина отклонена. Собственный отказ с причиной аннулировал разрешение и отменил claim5; operation пустая, actor/time/reason и native refused vote сохранены |
| Новое решение после отказа | **PASS** отдельный claim6 bad1 и [request2108](https://vataga-staging.erpu.cloud/web#id=2108&model=approval.request&view_type=form). Старый голос не перенесён, до собственного согласования нет складской кнопки |
| Отдельное исполнение отклонения | **PASS** после native own approve64 складская команда создала [43917 CAB/INT/00111](https://vataga-staging.erpu.cloud/web#id=43917&model=stock.picking&view_type=form) done ровно1, нужный lot2480, Q358→Stock161. Claim6 done, доступен лишь существующий складской документ, повторной кнопки нет |
| Остаток брака | **PASS** отдельный claim7 bad1 → [scrap387 SP/00382](https://vataga-staging.erpu.cloud/web#id=387&model=stock.scrap&view_type=form), done1, источник входнойQ, назначение Virtual Locations/Брак. Ранее принятые4 не затронуты |
| Фактические quants | **PASS** стандартная lot2480→Розташування: единственный внутренний quant CAB/Запаси4, reserved0, Q0. Receipt: received5/accepted4/returned0/held0; подробности scrapped1. Обработка done и результат «Виявлено брак» разделены |
| История | **PASS** в hold ровно3 операции: release/good3, release/bad1, scrap/bad1. Отменённый claim5 остаётся рядом с done6/7; исходная матрица и суцільний контроль сохранены |

## Независимый маршрут GQAR

Новая **тестовая** category38 AQC-C-TEST DEVIATION74 GQAR64, один существующий обязательный согласующий64 с функциональным обозначением GQAR. Это не выдача security group. Только тестовый QCP102 product12086 CAB incoming переключён на этот явный маршрут; исторические заявки категории37 остаются неизменными.

**PASS:** [43919 CAB/IN/02764](https://vataga-staging.erpu.cloud/web#id=43919&model=stock.picking&view_type=form), origin AQC-C-TEST INCOMING74 GQAR QC-MODAL, source316539, lot2481 AQC-C-TEST-INCOMING74-GQAR2. Получено2Q, QC00679 FAIL с двумя No, одна автоматическая QA00069. Фактический суцільний контроль0 good/2 bad. Claim8 bad2 → [request2109](https://vataga-staging.erpu.cloud/web#id=2109&model=approval.request&view_type=form) category38 → own approve64 → отдельное исполнение [43920 CAB/INT/00112](https://vataga-staging.erpu.cloud/web#id=43920&model=stock.picking&view_type=form), done2 Q→Stock. Native detailed operations подтверждают тот же lot и количество2. Итог lot2481: Stock2/Q0/reserved0; QC00679 остаётся FAIL. Claim8 done без повторной команды.

Приёмка модального QC: первоначальное наблюдение на678 было неоднозначным. На новом679 каждый выбор No сохранён, после отдельного чтения обоих FAIL нажата «Невдалий»; окно закрылось, receipt получил FAIL, QC679/history подтвердили результат. **Дефект не воспроизведён; код ради этого наблюдения не менялся.** Это не доказательство отсутствия любого возможного race, но успешная реальная проверка данного пути.

## Проверки и ограничения

**PASS C-G01 regression:** на сохранённом тестовом scrap383, связанном через workorder с C-MO, native Validate снова отклонён: «Списання виробничого випадку C виконується лише з підтвердженого рішення цього випадку». Остался draft до складского движения. Это native browser проверка кнопки, не новый прямой RPC-тест.

Локально:158 source/native Stock upgrade +158 clean install,57 pure,41 реальных PostgreSQL concurrent scenarios PASS.28 фактических model files побайтно совпадают,125 исходных test bodies AST-identical. Лицензированная Quality/Approvals база и часть views в адаптере объявлены: **полный Enterprise ORM BLOCKED**, не PASS. Два собственных голоса разных людей/оба constructor+GQAR, ordinary C Master≠Executor, critical C initiation и D request с недоступными124/125 — **BLOCKED только соответствующие ролевые сценарии**. Права64 и реальных сотрудников не менялись, дополнительных пользователей нет. Hardware scanner/printer BLOCKED; ввод кода вручную в прежних B тестах не является аппаратной приёмкой.

Нативная QUnit70 остаётся исторически11 tests/10PASS/1FAIL,56/58 assertionsPASS; две teardown ошибки neutralize/Cloudflare окружения. JS74 не менялся, clean QUnit PASS не заявляется. Браузерные B/Shop Floor и legacy MRB на73 сохраняются отдельными доказательствами в [отчёте73](ACCEPTANCE_73_20261202_RU.md), не выдаются за новый полный прогон74.

Одно автоматическое отклонение складского клика из-за устаревшего видимого доказательства количества устранено чтением сохранённых результатов/истории и стандартного confirmation wizard. На основании свежего good3/bad2/Q5 тот же штатный путь разрешён; ограничение не обходилось. Это не дефект складского расчёта.

Артефакты: `output/quality-compliance-20261201/installed-74.csv`, `browser-74-*.txt`, validation74/local logs. Основной результат A11–A12 подтверждён реальными constructor-only/GQAR-only операциями; оба обязательных согласующих остаются browser BLOCKED. Component recall, D, replacement/repair, E ещё не реализованы этим кандидатом и продолжаются отдельно. Main/production/workflow/другие модули и рабочие документы не изменялись.
