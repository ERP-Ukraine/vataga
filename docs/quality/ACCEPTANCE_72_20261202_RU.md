# Приёмка .72: native коллективный MRB

02.12.2026. **17.0.2.72 установлена**, commit `fee27dd92aaa242021f74ee621e9362f410a9840`. [Actions530](https://github.com/ERP-Ukraine/vataga/actions/runs/46854914954) success, ERP-UA4033 running. Apps Upgrade один раз; `installed-72.csv` подтверждает installed_version72. Deployment workflow и другие модули не менялись.

Только текущая сессия64 и новые AQC-C-TEST документы. Команда43/category36 тестовые, один обязательный согласующий64, без назначения групп/создания пользователей. Один native голос не выдаётся за два авторизованных участника или критическую C-инициацию мастером.

| Сценарий | Результат и документы |
|---|---|
| Фактический FAIL | **PASS:** [MO16534 CAB/MO/05336](https://vataga-staging.erpu.cloud/web#id=16534&model=mrp.production&view_type=form), факт2, lot2474/0000274; [QC674](https://vataga-staging.erpu.cloud/web#id=674&model=quality.check&view_type=form), оба образца FAIL. Исходная QC осталась FAIL после списания |
| Отказ и версии | **PASS:** [Alert91 QA00065](https://vataga-staging.erpu.cloud/web#id=91&model=quality.alert&view_type=form). v1/request2102: пустая причина не закрывает мастер; заполненная причина возвращает анализ, native refused и дата отзыва сохранены. v2/request2103 одобрена собственным голосом64, затем Quality Manager отозвал до исполнения с причиной. Старый approved сохранён вместе с invalidated_at; разрешение снято |
| Новая подпись и исполнение | **PASS:** v3/[request2104](https://vataga-staging.erpu.cloud/web#id=2104&model=approval.request&view_type=form) снова pending, собственный голос64, затем отдельное действие исполнения. [Scrap385 SP/00380](https://vataga-staging.erpu.cloud/web#id=385&model=stock.scrap&view_type=form) done2, lot2474, CAB/Очікує перевірку якості → Virtual Locations/Брак, одна done move line2. Связи MO/Alert/lot сохранены, кнопки повторного исполнения/доработки скрыты |
| Реальные quants | **PASS:** до голосования lot2474 Q2/reserved0 и Stock0; после scrap фильтр lot2474/internal даёт пустой stock.quant list: Q0/Stock0. Odoo показывает под empty-help демонстрационные sample rows; их фиктивные числа не принимались за quants |
| Изменение политики | **PASS:** [Alert92 QA00066 POLICY](https://vataga-staging.erpu.cloud/web#id=92&model=quality.alert&view_type=form), v1/request2105 approved. Снятие обязательности64 только в тестовой category36 возвращает анализ и отзывает разрешение. Восстановление настройки не оживляет голос: v2/request2106 снова pending. Выполненный Alert91/scrap385 неизменны. Alert92 без stock source не исполнялся |
| C-G01 | **PASS:** Validate draft scrap383/workorder738 снова отклонён до движения: «Списання виробничого випадку C виконується лише з підтвердженого рішення цього випадку». Это browser-проверка публичной кнопки, не прямого RPC; RPC create/write/execute/подмена связей покрыты отдельно локально |
| Два согласующих / C Master≠Executor | **BLOCKED:**124/125 не авторизованы;64 не имеет узких C Master/Executor ролей. Права не менялись. Non-C legacy16534 не выдаётся за критический C |
| Полный EE ORM / hardware | **BLOCKED:** лицензированной локальной базы и проверки аппаратного scanner/printer нет |

Локальные final clean install и upgrade:132/0/0 каждый,57 pure,28 реальных PostgreSQL конкурентных сценариев PASS; явно объявленная Quality/Approvals граница адаптера описана в [отчёте кандидата](COLLECTIVE_MRB_72_20261202_RU.md). QUnit70:56 functional assertions PASS,2 environmental teardown FAIL; clean QUnit PASS не заявляется.

Stock/security дефекты .72 в доступном browser-срезе не обнаружены. Два UI GAP для следующего функционального кандидата: техническое Mode/английский Request в мастере причины; кнопка доработки видна уже возвращённому Alert, хотя сервер повтор запрещает. Косметическая версия ради них не создаётся.

Артефакты: `output/quality-compliance-20261201/browser-72-*`, `installed-72.csv`. Ключевые: `QC674-still-FAIL`, `three-revisions-final`, `scrap385-native`, `scrap385-one-done-line`, `after-scrap-internal0`, `policy-change-invalidates`, `policy-restored-not-approved`, `policy-v2-fresh-pending`, `executed-case-after-policy-change`, `CG01-denied`.

Прежние реальные A/B/Shop Floor доказательства64–71 сохраняются; чтение старых документов не выдаётся за повтор всех операций на72. Расширенный A, recall, D, replacement и E продолжаются независимо от двухпользовательских BLOCKED.
