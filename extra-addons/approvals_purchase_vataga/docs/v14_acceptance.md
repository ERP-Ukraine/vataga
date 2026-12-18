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
и обычные формы не меняются. Runtime retest окончательной корректировки PENDING.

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
runtime retest после публикации PENDING; этот FAIL не объявлен PASS заранее.

## Подготовленные изменения

### Метаданные после повторной авторизации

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

## Матрица приемки

PASS ниже относится только к указанной проверке; локальный контракт не
заменяет Enterprise ORM/браузерную приемку. Старые browser PASS не перенесены.

| ID | Проверка | Результат | Доказательство/граница |
| --- | --- | --- | --- |
| L01 | Portable regressions и политики .14 | PASS / SKIP | После восстановления повторно:128 PASS,2 SKIP из130; реальные определения/Query/safe_eval Odoo17 там, где указано тестом; SKIP не считать приемкой |
| L02 | Python/XML/manifest/ACL/i18n и model definitions | PASS | 67 Python, 13 XML; импорт на Community17; 144 EE-теста только collected |
| L03 | URL-policy | PASS | 16 cases |
| L04 | JS syntax и handlers metadata | PASS | 10 JS syntax; 8 actual-handler unit scenarios, включая draft Save/Discard и отказ save |
| L05 | Native OWL inheritance/compile/render | PASS | 3 шаблона с фактическим OWL Odoo17; textarea value/change/read-only render |
| L06 | Native purchase/account/stock адаптер | PASS | 19 checks в disposable Community17; реальные bills/payments/stock receipt/return; все изменения rollback |
| L07 | Отказ доступа к счету без sudo | PASS | Native account reader, реальный ir.rule скрывает TEST bill — финансовая projection пустая |
| L08 | Projection throughput, не staging performance | PASS | 10 000 evidence rows / один настоящий TEST POL, фильтрация/сортировка четырех колонок, 0.370 s. Бизнес-записи массово не создавались |
| L09 | Сохранение SQL lock protocol | PASS | 2 concurrent repeatable-read гонки и rollback на local dedicated PostgreSQL; не доказательство полного Enterprise RFQ concurrency |
| E01 | Версии/поля/Studio/controllers после восстановления | BLOCKED | 404 устранен, но нужна повторная авторизация пользователя; старые metadata и TEST ID не считаются актуальными |
| A01 | Архив/разархив по всем статусам через UI | BLOCKED | .14 не установлена; нужен скриншот, проверка родительских строк/PO links и реестра |
| A02 | Комментарии трех ролей, audit/clear/UI | BLOCKED | portable политики PASS, Enterprise и реальный readonly x2many еще не проверены |
| A03 | Предложение/выбор поставщика, цены/группировка RFQ | BLOCKED | нужен фактический полный MRO ERP-UA и browser flow; supplierinfo не изменять |
| A04 | `!`, tooltip и исчезновение проблемы | BLOCKED | native OWL compile PASS; полная реактивность и кнопка в ERP-UA UI еще не проверены |
| A05 | Все четыре колонки, filters/sort/export и частичные состояния | BLOCKED | native адаптер проверен, ERP-UA авансы/Studio semantics и реальный реестр недоступны |
| A06 | Duplicate обычной/архивной/закупленной заявки через UI | BLOCKED | policies/EE tests подготовлены; fresh numbering/route и source immutability требуют runtime |
| F01 | Полный browser flow request → approve → vendors → RFQ → registry | BLOCKED | недоступная среда; не заменять скриптом |
| R01 | Регрессии .13 delete/resolve/project/special copy/other categories/roles | BLOCKED | локальные старые проверки повторно PASS; staging/EE suite не выполнялись |
| P01 | Производительность реального реестра восстановленной staging | BLOCKED | локальный throughput не доказывает производительность фактического объема и ERP-UA computes |

## Требуется после восстановления

1. Проверить hostname staging, пользователя/компании и свежую базу. Не открывать
   старый server action по ID 1161 для записи: после восстановления это может
   быть другой документ. Найти собственный TEST action по имени либо создать
   новый отдельный TEST read-only action без binding к рабочим моделям.
2. Выполнить `scripts/v14_staging_metadata.py`. Он safe_eval-совместим, read-only,
   без imports/SQL/sudo и возвращает только metadata через UserError. Проверить
   `latest_version` (stored installed version Odoo17), а не только вычисляемую
   из manifest `installed_version`; затем версии зависимостей, Studio, `active`,
   PO project и сторонние js_class. Существующие рабочие views не изменять.
3. В сохраненной старой реальной ERP-UA форме есть `x_studio_payment_status`,
   `advance_move_line_ids`, `advance_total_amount`,
   `advance_total_converted_amount`, `purchase_advances`. Их наличие/контракты
   на восстановленной БД и связь с фактическими платежами пока не проверены.
   Не считать ручной Studio статус доказательством оплаты и не выводить
   частичную/полную оплату авансов по догадке. Завершить адаптер по фактическим
   ERP-UA данным до закрытия A05 и публикации .14.
4. Согласованные определения native адаптера: receipt — net native quantity
   с UoM precision (возвраты по native to_refund semantics); отмененные PO
   исключаются из live receipt/planned date; все отмененные — cancel; плановая
   дата — последняя дата живых связанных позиций. Несколько native payment
   states агрегируются без сложения разных валют. ERP/custom mixed states
   неизвестного значения дают пусто. Дополнительные ERP-UA авансы нельзя
   считать покрытыми этим native-only адаптером.
5. После metadata/adaptation выполнить собственную staging-публикацию .14,
   дождаться реального ERP-UA running и доступности; затем Apps Upgrade только
   нашего модуля. Не удалять его ради теста. Перепроверить stored installed
   version после Upgrade и сохранить данные/Studio metadata.
6. Новые TEST category/requests/products/vendors/RFQs создавать заново. Ручная
   приемка всех шести функций, полного flow и четырех registry колонок
   обязательна со скриншотами и TEST-only отрицательными сценариями. Никакие
   рабочие документы/права не менять. TransactionCase/HttpCase в общей staging
   не запускать; 144 EE-теста требуют отдельного лицензированного окружения.

**Готовность к production: НЕТ.** Нет завершенной staging-приемки,
Apps Upgrade и проверки ERP-UA финансовых контрактов. Перенос в main/
production не выполняется и этой задачей не разрешен.
