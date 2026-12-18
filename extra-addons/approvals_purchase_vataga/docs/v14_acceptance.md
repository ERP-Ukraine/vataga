# 17.0.1.0.14 — staging-приемка не завершена

18 декабря 2026. Только staging. Main и production не изменялись.
Изменения прав — только четыре отдельно согласованные группы одного
пользователя для quality-тестов. Approvals17.0.1.0.14 установлен на staging;
готовность релиза этим не подтверждается.

## Состояние среды и публикации

Ранние проверки `https://vataga-staging.erpu.cloud/web` и `/web/login`
возвращали404; исторический скриншот сохранен в
`.cache/approvals-review-evidence/v14/staging-404.jpg`. После установленной
по traceback ошибки quality_alert_board_form выпущен quality17.0.2.135,
runtime commit `c826cb4e7443c628c3195391513137048689685d`. Actions654
успешен, ERP-UA4244 running в2026-12-18T13:59:08Z. Во внутреннем браузере
`/web` теперь открывает настоящую `/web/login` с баннером нейтрализованной
тестовой БД. Пользователь повторно авторизовался; текущая сессия подтверждена.
Предыдущие TEST ID не используются без проверки. Актуальные версии и
контракты БД проверены отдельно ниже.

Существующая изолированная ветка .14 перебазирована на восстановленный
origin/staging (quality135). Подготовленная .14 опубликована на staging
коммитом `c8d116a393fe100620b71d53ff949c472cdca2b5`, Actions655 success,
ERP-UA4245 running в2026-12-18T14:18:57Z. Stored installed и available
versions17.0.1.0.14 подтверждены TEST metadata action после deployment.
Локальные проверки повторены:
130 unittest выполнено —128 PASS,2 SKIP (реальная архитектура представлений
не предоставлена текущему запуску);16 URL cases PASS;9 client-handler cases
PASS;67 Python/13 XML и PO/manifest PASS;144 ORM tests только collected.
Полное Enterprise выполнение по-прежнему BLOCKED. Новые TEST записи:
unbound server action1174, category18 `TEST V14 20261218`, prefixTESTV14,
единственный согласующий — текущий пользователь. Это не ID бизнес-логики.

Подготовительный коммит `7ca71a5018597416b7b7260747fd29f2be32100a` содержит
только read-only диагностику и этот документ. Его staging-публикация:
[Actions #650](https://github.com/ERP-Ukraine/vataga/actions/runs/50255982834)
**failure**, ERP-UA **build 4233 failed**. Лог Actions не содержит серверной
причины отказа ERP-UA. Позднее пользователь предоставил серверный traceback
с отсутствующим production_case_mo_id в родительской quality view; исправлено
отдельным quality135. Ни main, ни production не публиковались.

### Первый подтвержденный UI-дефект .14

При добавлении первой позиции новой TEST-заявки воспроизведено
`Cannot read properties of undefined (reading 'domain')` в OWL. Supplier
widget forwarding терял второй аргумент dynamicInfo штатного Many2One
extractProps. Исправлена передача обоих аргументов. Регрессионный JS-тест
проверяет сохранение dynamic domain/context и запретов create/open, в том
числе с фактическим descriptor из local Community17. Девять сценариев PASS.
Повторная браузерная проверка до публикации исправления — PENDING.

После Actions656 / ERP-UA4246 running добавление строки повторено: PASS,
без OWL ошибки; индикатор оставляет только актуальную причину «Не вибрано
товар» после заполнения описания/URL/количества. Первое сохранение новой
TEST-заявки затем выявило отказ create guard. Пустое computed/inverse поле
vataga_supplier_id нормализуется как отсутствие выбора при create; любые
непустые поставщики и все аудиторские поля, включая False, по-прежнему
отклоняются. UI поле также readonly до разрешенной фазы выбора. Добавлены
положительная и отрицательная portable regressions и Enterprise ORM сценарий
inline create с комментарием/аудитом (только collected, не выполнен на shared DB).
Последний Python запуск:132 total,130 PASS,2 SKIP;145 ORM tests collected.
Повторное UI-сохранение после публикации этого исправления — PENDING.

Actions657 / ERP-UA4247 running: повторное сохранение PASS,
request2258 `TESTV1400002`, line150; комментарий/URL/quantity3 сохранены,
добавление комментария зафиксировано в chatter. Duplicate создал2259
`TESTV1400003`, line151, статусnew, свежая история с новым временем.
Архив/разархив черновика PASS; отправка и утверждение текущим назначенным
согласующим PASS; изменение комментария вpending и очистка вapproved PASS,
аудит old/new/author/date подтвержден. Для очистки использованы реальные
Ctrl+A/Backspace/Tab: первоначальный automation fill не подтвердил сохранение
и не засчитан. Количество3 и URL сохранены. Approved delete отсутствует
в Action menu. Архив approved PASS: статус и строка сохраняются.

Создание TEST-товара через wizard BLOCKED настройкой: компания1 не имеет
vataga_default_supplier_id, хотя активный допустимый partner2951 существует.
Мастер отменен, товар не создан. Запрошено отдельное разрешение на эту
постоянную настройку только staging; до ответа она не изменялась.

Открытие реестра выявило третий дефект: Odoo17 Environment.cache_key для
depends_context(active_test) обращается к field.context, которого нет у
Selection/Date/Datetime. Убрана специальная зависимость; lookup фактов
explicit accessible rows нормализован active_test=False. Исходные UID,
компании и record rules сохраняются; внешний поиск реестра по-прежнему
исключает архивные заявки. Архивирование не меняет факты оплаты/получения.
Добавлен тест фактического Environment.cache_key для всех четырех полей,
а isolated EE archive test расширен сравнением контекстов. Последний
Python запуск:133 total,131 PASS,2 SKIP. Повторное открытие реестра PENDING.

Actions658 success / ERP-UA4248 running2026-12-18T14:41:03Z: реестр
открывается без cache exception. На фактических129 строках доступны четыре
новые колонки. Фильтр номера TESTV14 дает две собственные строки;
архивная2259 скрывалась по умолчанию и открылась через «Архівні».
Подбор существующего TEST product13226 через мастер PASS, количество3,
описание/URL сохранены, индикатор исчез. Native seller6169 предложен,
выбран6170; отдельный RFQ17062 / P16813 создан, POL40825 quantity3,
UoMшт., price12, total43.20 (VAT20%). TEST supplierinfo13626/13627
остались price10/12, min_qty0. История и блокировка выбора сохраняются.
Счетчик1 открывает ровно один RFQ; рабочие закупки не менялись.

Два опыта выполнены в собственной unbound TEST action1175 текущим uid64
без sudo, с явным guard имени БД/автора/TEST fixture и итоговым UserError:
все учетные изменения откатились. Это не TransactionCase/HttpCase.
Ручной purchase.advance amount20 дает native totals20/20;43.20 дает43.20/43.20.
account/payment FK у ручной строки отсутствует; она сама не доказывает
факт банковского исполнения. Дата ручной строки не выдана за дату платежа.
Второй опыт: собственный bill с native POL link и native manual payment wizard.
Draft bill → not_invoiced, totals0; posted unpaid → not_paid, totals0;
payment10 → partial, residual33.20, native advance totals10;
payment33.20 → in_payment, residual0, native advance totals43.20.
AML linked_purchase_order_id установлен на product/tax/payable bill lines,
а advance_move_line_ids содержит именно связанные payment lines.
Registry состояния совпали с actual bill.payment_state; дата2026-12-18
взята из posted account.payment.date, bank_payment_date=False.
Ни один платеж не экспортировался/не отправлялся, RFQ не подтверждался.
Полное поведение предоплат до счета и ручных purchase.advance остается
незакрытым, алгоритмы по названиям полей не предполагаются.

UI выявил четвертый дефект: native fields_get сообщает sortable=False для
nonstored progress fields, хотя серверная projection поддерживает order.
Теперь только в контексте нашего реестра четыре поля возвращают
sortable=True с соблюдением allfields/attributes и field ACL. Прочие поля
и формы сохраняют native metadata. Native BaseModel contract regression
PASS; isolated EE test добавлен, не выполнен на shared DB.
Локально134 total,132 PASS,2 SKIP. Первое metadata-исправление16ebd9fd:
Actions659 success / ERP-UA4249 running2026-12-18T14:52:08Z. UI retest
выявил, что native web view_service отбрасывает custom action context перед
get_views (фактический Community17 source подтверждает lang/*_view_ref only).
Поэтому sortable=True теперь описывает только наши четыре поля независимо
от custom context; projection всегда проверяет ACL. Остальные поля, доступ
и обычные формы не меняются. Runtime retest окончательной корректировки см.ниже.

Actions660 success / ERP-UA4250 running2026-12-18T14:55:25Z: четыре
заголовка стали sortable, нажатия меняют native sort arrows; ошибок нет.
Фильтр «Не отримано» вместе с TESTV14 оставляет только151. Штатный CSV
экспорт этой единственной TEST-строки содержит все четыре новые колонки,
P16813, quantity3 и фактическую плановую дату; оплаты/счета нет — дата пустая.
Другие строки/персональные данные не экспортировались.

Негативный server-action опыт без sudo: quantity/description/URL, O2M
quantity, supplier after RFQ, line deletion with history, approved request
deletion и повторный RFQ — все8 операций отклонены сервером. Comment after
RFQ разрешен. Архив approved с RFQ сохраняетstatus/line151/PO17062;
copy создает TESTV1400004/new/current owner, без RFQ marker/links/manual
vendor, с текущим comment. Исходные quantity/description/URL/POL сохранены.
Все изменения опыта откатились итоговым UserError; номер4 не обещан как
сохраненный документ (sequence может иметь штатный пропуск).

Дополнительный подтвержденный дефект: native prebill payment с явной
writable ERP-UA linked_purchase_order_id дает native totals20, затем43.20,
но прежний bill-only адаптер возвращалnot_invoiced/False. Повторено после
flush и invalidate native relation: advance_move_line_ids действительно
содержит оба posted payment counterparts; даты17/18 декабря. Исправлен
адаптер: native ledger domain/links, native company/PO totals, actual posted
payment/statement identity и даты; без origin эвристик/пересчета валют по
предположениям/sudo. Readable ledger должен покрывать native company total,
а вся цепочка payment/statement должна быть доступна. Иначе бухгалтерские
значения неизвестны. Ручные purchase.advance без платежного подтверждения
не объявляются оплатой; их бизнес-семантика остается незакрытой. Native
совместимость без ERP fields сохраняется. Optional dependencies определяются
штатным callable @api.depends по реальному registry, не требуют ERP addon
в manifest. Локально143 total,141 PASS,2 SKIP;19 native Community adapter
checks повторно PASS, projection-only10k benchmark0.492s. Isolated EE/ERP
prebill regression добавлен, на shared DB не запускается. Runtime retest
нового адаптера PENDING.

Actions661 success / ERP-UA4251 running2026-12-18T15:06:07Z. Runtime
UAH предоплата: partial/date17 и in_payment/date18 PASS. Native manual bank
settlement через собственную TEST statement line и reconcile outstanding
lines дает is_matched=True, bank_payment_date19; реестрpaid/date19 PASS.
Отмена TEST RFQ сохраняетpaid/date19 и меняетreceipt наcancel. Все откатилось.
Отдельный USD опыт (существующая активная валюта, без изменения настроек)
выявил противоположную семантику native totals: advance_total_amount=20 USD,
advance_total_converted_amount=906.55 UAH; после полной суммы43.20 USD —
1956.45 UAH. Имена полей/labels недостаточны для вывода валютной семантики.
Адаптер безопасно оставлялFalse из-за несовпадения ledger coverage, но это
функциональный дефект. Исправлено сравнение company AML.balance с native
converted total, а PO.amount_total с native advance_total_amount. Currency
unit regression приведен к подтвержденному фактическому контракту. USD
runtime retest:Actions662 success/ERP-UA4252 running2026-12-18T15:10:11Z.
Оба USD status/date checks PASS, native conversion906.55/1956.45UAH.
Тестовые суммы и валюта исходной TEST-закупки откатились.

## Подготовленные изменения

### Первый срез метаданных после авторизации, до установки .14

Текущая сессия Вадима Герасименко подтверждена, database
`odoo17-vataga-staging`, выбранная компания1. Создано отдельное TEST server
action1174 без contextual binding; три диагностических запуска читали только
метаданные и возвращали UserError. Рабочие документы не изменялись.
Подтверждены stored installed версии quality17.0.2.135,
mrp17.0.1.4.12, approvals17.0.1.0.13. У product stored17.0.1.23 при
manifest17.0.1.22; принудительное понижение/upgrade не выполнялось.
Date start/end — Date; оба Studio поля — editable stored M2O hr.employee;
PO project — M2O account.analytic.account; approval.active пока отсутствует.
Combined arch quality board, approval form и purchase form получены без
ошибок. Raw Studio условия [9,12] сохраняются в stored arch; это не результат
runtime employee_form_arch и не новые ID-зависимости бизнес-логики.

ERP-UA: advance_move_line_ids → account.move.line через
linked_purchase_order_id; purchase_advances → purchase.advance через
purchase_id. Totals вычисляет `_compute_advance_totals`; источник алгоритма
не получен. Studio payment status связан с invoice_ids.payment_state и не
подтверждает предоплату до счета. AML.payment_date зависит от discount_date /
date_maturity — это НЕ источник фактической даты платежа. Его адаптер не
использует. account.payment.bank_payment_date зависит от reconciled statement
lines. Метод найден в account_vataga/models/account_payment.py: возвращает
максимальную дату связанных выписок либо False. Текущий адаптер повторяет
эту семантику, предварительно проверяя видимость выписок, и отдельно учитывает
posted payment.date. По двум другим методам пользователь указал проверять
фактическое поведение на TEST-закупках. До такого подтверждения A05 не закрывать.

Отдельное разрешение пользователя: на staging изменены четыре группы одного
пользователя для quality-тестов. Права текущей сессии и других пользователей
не менялись; это не разрешение выполнять approvals-сценарии от чужого имени.
Повторная read-only проверка после deployment: все четыре группы сохранены;
без sudo под правами целевого пользователя mrp.workcenter read/write/create/
unlink ACL=True, search_count=1, форма get_view доступна. Рабочие центры не
создавались и не изменялись этим тестом. Выдача групп не отменяет проверок
назначенного ответственного и разделения майстра/исполнителя в документах.

1. Стандартный active, Archive/Unarchive только для Approval Admin и purchase.
   Архив исключается из запросов реестра, но не из ACL-проверки видимости
   родителя строк. Поэтому карточка архива и PO provenance сохраняют строки
   и ссылки. Удаление и повторное формирование ЗНКП не разблокированы.
2. Комментарий — отдельная разрешенная операция владельца/Approval Admin/
   Purchase Manager после проверки read/company и ACL строк. Только запись
   этого поля может обходить ограничение native write-правил по статусу.
   Узкий elevated native write не получает произвольных реквизитов. Каждое
   реальное добавление/изменение/очистка и его escaped chatter note атомарны.
   Native author/date сохраняют действующего автора и время. В обычном
   черновике работают Save/Discard; в readonly-таблице комментарий сохраняется
   отдельным RPC. Количество, описание, URL, UoM, согласующие не разблокированы.
3. Поставщик — существующий доступный партнер; native supplier search context
   без искусственного требования supplier_rank > 0. Нет quick-create и записи
   supplierinfo при выборе. Ручной выбор применяется через native seller hook
   с сохранением native veto/ошибок, допустимости количества/даты/UoM/компании.
   При отсутствии подходящей существующей цены создание ЗНКП блокируется.
   Существующая настроенная нулевая цена остается native нулевой ценой.
   Очистка ручного выбора возвращает native предложение. После закупки
   используется выбранный/фактический первоначальный поставщик, а не новая
   цена/предложение из измененного каталога. История ЗНКП блокирует выбор.
4. `!` получает конкретные причины из того же line validator, что RFQ action.
   Общие права/статус/история остаются проверками заявки. У обычного автора
   не запускается чтение недоступных supplierinfo ради индикатора. Индикатор
   не дает новых прав исправлять согласованные условия.
5. Native адаптер прогресса: тот же ACL-ограниченный набор достоверных POL
   (включая special-copy lineage), native qty_received/UoM precision,
   date_planned, payment_state, реальные payment/statement reconciliation.
   Projection не хранится общей колонкой для разных пользователей. Поиск и
   сортировка используют ту же projection; optional колонки и экспорт — те
   же значения. При отсутствии PO — пусто, при отсутствии accounting ACL или
   скрытом счете — бухгалтерские значения пусты. Latest payment date никогда
   не подменяется invoice_date; предпочтение bank statement, иначе posted
   account.payment.date. Отдельная ERP-UA адаптация авансов пока BLOCKED.
6. Стандартная Duplicate создает новую purchase-заявку с новой нумерацией,
   новым владельцем, category-маршрутом и незапущенным согласованием. Список
   переносимых входных полей явный. Source chatter, approval states, lock/
   procurement flags, FK/lineage и ручной поставщик не копируются. Пользователь
   отдельно согласовал очищение только несовместимых сотрудников в новой
   копии. Действующие проверки проекта и компаний сохраняются; пустое
   недоступное поле проекта не отправляется от обычного сотрудника.

## Актуальная матрица текущей приемки

Результаты только этой приемки восстановленной базы. Portable/Community
проверки не заменяют Enterprise и проверки отдельных ролей.

| ID | Проверка | Результат | Фактическая граница |
| --- | --- | --- | --- |
| L01 | Portable regressions | PASS / SKIP | 143 total:141 PASS,2 SKIP; архитектура внешних views не передана тестам |
| L02 | Python/XML/manifest/ACL/PO/model definitions | PASS | 73 Python,13 XML;147 ORM tests collected, не executed |
| L03 | Client handlers и URL | PASS | 9 JS handler scenarios и16 URL cases |
| L04 | Native Community17 adapter | PASS | Повторно19 проверок реальных счетов/платежей/поступлений/возврата/hidden bill, dedicated disposable DB, rollback |
| L05 | SQL projection throughput | PASS | 10k evidence rows,1 real TEST POL,0.492s; не staging benchmark |
| E01 | Свежая staging DB/версии/Studio/project metadata | PASS | odoo17-vataga-staging,uid64; approvals14,quality135; get_combined_arch без ошибки |
| E02 | Enterprise/ERP-UA ORM suite147 tests | BLOCKED | Отдельное лицензированное окружение отсутствует; на общей staging suite не запускалась |
| Q01 | Четыре подтвержденные группы Дмитро uid72 | PASS | Сохранены и перечитаны, quality manager сохранен, компании/склады не изменены |
| Q02 | Workcenter под фактическими правами uid72 | PASS | Без sudo:read/write/create/unlink ACL=True,1 видимая запись,форма читается; центры не изменялись |
| A01 | Archive/unarchive | PARTIAL | UI draft/approved и server approved+RFQ сохраняют строки/history/PO; pending/refused/cancel еще PENDING |
| A02 | Comment/audit | PARTIAL | Current owner/admin:draft add,pending edit,approved clear с old/new/author/date; after RFQ server write PASS. Отдельные роли BLOCKED |
| A03 | Supplier/native pricing/new RFQ | PARTIAL | Native vendorA→manualB,quantity3,UoMшт.,price12,total43.20; новый P16813,prices unchanged. Mixed grouping еще PENDING |
| A04 | Индикатор ! и readonly product picker | PASS | Live description/URL/product blockers; approved picker13226 сохранил quantity/URL,индикатор исчез |
| A05 | Создание нового товара обеими кнопками | BLOCKED | Company1 default supplier пуст. Запрошено отдельное разрешение настройки staging; настройка не менялась |
| A06 | Registry UI/date/no-bill/receipt/planned date | PASS | TEST151→P16813,not_invoiced/pending,19.12.2026 16:46:06,пустая дата оплаты |
| A07 | Registry sorting4 cols | PASS | Native sortable metadata и стрелки после4250; серверная SQL projection не падает |
| A08 | Registry search/export/archive | PASS | TESTV14 filter2 строки; archived filter2259; receipt filter1 строка; штатный CSV только собственной151 со всеми4 колонками |
| A09 | Native bill→partial→full payment | PASS | Staging normal uid64,rollback:posted unpaid→not_paid;10→partial/date18;33.20→in_payment/date18; ERP totals совпадают |
| A10 | Prebill UAH→bank settlement→cancel | PASS | После4251:20→partial/date17;43.20→in_payment/date18;bank match→paid/date19;cancel сохраняетpaid/date19,receiptcancel; все rollback |
| A11 | Prebill USD currency semantics | PASS | После4252:20USD→partial/date17,43.20USD→in_payment/date18;native company totals906.55/1956.45UAH;rollback |
| A12 | Ручные purchase.advance без payment FK | BLOCKED | Native totals20/43.20 подтверждены. Сами строки не доказывают проведение/банк; нужна согласованная бизнес-семантика |
| A13 | Duplicate request | PARTIAL | UI draft fresh2259/new/number3/history; server procured copy/new/no PO/audit flags/manual vendor/inputs preserved. Employees/project edge tests PENDING |
| R01 | Прямые серверные guards | PASS | 8 отказов:qty,description,URL,O2Mqty,supplier after RFQ,line history deletion,parent deletion,repeatRFQ; исходные условия сохранены |
| R02 | Другие роли/компании/полный concurrency | BLOCKED | Не меняли права текущего пользователя и не действовали за чужие approvals-роли; отдельные сессии отсутствуют |
| R03 | Full mixed browser request→approval→vendors→RFQs | PASS | TEST2261/TESTV1400005,lines153/154:existing+missing→approve→picker→A/B→P16814/P16815;2 новых RFQ,старыйP16813 не дополнен |
| P01 | Производительность реального реестра | PENDING | На фактических129 строках UI открывается/сортируется; отдельный серверный замер еще не выполнен |

## Оставшиеся границы

- Завершить USD retest после985c64c1, mixed grouping и employee/project copy.
- Подтвердить семантику ручных purchase.advance; не выдавать manual date за
  bank payment date без подтверждения. Posted payment/statement подтверждены.
- Мастер создания новых товаров требует уже запрошенной staging настройки
  vataga_default_supplier_id; другие независимые проверки продолжаются.
- Отдельные approvals-роли, полный Enterprise ORM и полный RFQ concurrency
  остаются BLOCKED. Права ради тестов не меняются.
- Production/main не публиковались. Готовность production:НЕТ до завершения
  staging приемки и разрешения перечисленных границ.

## Дополнительный UI-дефект выбора поставщика

На2259 и2261 повторно воспроизведено: vendor выбирается и сохраняется,
но click native AutoComplete anchor href="#" переводит наhome action.
Наш readonly-row wrapper делал stopPropagation, из-за чего событие не
достигало глобального native preventDefault. Добавлен .prevent только
в этот wrapper. Native Many2One XPath применен фактическим Odoo17
apply_inheritance_specs; настоящий OWL компилирует3 шаблона. Event test
проверяет defaultPrevented и отсутствие row bubbling, comment render/change
сохранены. Вложенный anchor — явно обозначенная fixture, не имитация
Enterprise workflow. Portable144 total:142 PASS,2 SKIP. UI retest PENDING.

Mixed UI flow:TEST category18,request2261/TESTV1400005,employee fixtures621/622,
project выбран из уже доступных native project accounts (не изменялся).
Approve с missing+existing product PASS; picker первого товара сохраняет3,
вторая строка2шт. NativeA+manualB создаютP16814 total36.00 иP16815 total28.80.
Счетчик2 открывает2 документа, обаdraft. СтарыйP16813 не дополнен.
Остается проверить project/registry/copy и повторить vendor click послеfix.

## Последующее подтверждение решений и целевые проверки

Пользователь разрешил staging company1 default supplier2951; настройка
сохранена через UI, reload и server read подтвердили2951. Карточка партнера
и production не изменялись. Только подтвержденные платежи/выписки считаются
оплатой; ручные purchase.advance без такой связи остаются неопределенными.
Это согласованная семантика, а не ожидающий ответа blocker.

Actions663 success, ERP-UA4253 running2026-12-18T15:16:39Z. После reload
TEST2262 выбор native supplier option остается на той же заявке, без home
navigation. Обе кнопки мастера PASS: первая создала13227+supplier13628
(2951),quantity3/URL сохранены; отмена второй modal не создала ни template,
ни variant. Повторное Create/Edit+Save создало второй товар с UoM м,
quantity2/URL сохранены. Заявка остается approved, RFQ пока не создавался.

Rollback server experiment текущим uid64: archive/unarchive во всех пяти
статусах new/pending/approved/refused/cancel, комментарий в архиве и строки
сохранены. Compatible copy сохраняет обоих сотрудников и проект. Admin
удаляет filled approved lines без RFQ, товары каталога сохраняются; удаление
returned-draft и cancelled parent PASS. Защита employee/project после
отправки PASS. Все бизнес-изменения эксперимента откатились.

Найден same-transaction copy defect: archive TEST employee622 -> public
SQL view еще возвращает622, copy сохраняет622. После native
flush_recordset(['active','company_id']) public search=[] и copy=False.
Добавлен узкий flush этих колонок перед публичным ACL-aware search.
Portable тест проверяет порядок flush/search; существующий Enterprise
регрессионный сценарий явно оставляет pending write без тестового flush.
144 portable total:142 PASS,2 SKIP;76 Python/13 XML;147 ORM tests collected.
Runtime повтор полного archive/copy experiment после публикации PENDING.
