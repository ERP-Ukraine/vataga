# 17.0.1.0.14 — результаты доступной staging-приемки

18 декабря 2026. База `odoo17-vataga-staging`, текущая сессия uid64.
Production и main не изменялись. Приемка отдельных ролей и полный
Enterprise-прогон не заменяются проверками текущего администратора.

## Публикация и состояние среды

Последний runtime-коммит: `486b30e6c5994da8b72900fa6f075fd9c349bc09`.
[Actions #664](https://github.com/ERP-Ukraine/vataga/actions/runs/50326371971)
успешен; ERP-UA build **4255 running**, 2026-12-18T15:27:09Z.
Odoo доступен во внутреннем браузере; после deployment выполнена целевая
повторная приемка. Stored DB и available version approvals:17.0.1.0.14.
Quality17.0.2.135, mrp17.0.1.4.12, account_vataga17.0.1.31.
Product stored version17.0.1.23 при manifest17.0.1.22: не понижался и не
изменялся; это существующее различие другого модуля.

Восстановление staging ранее потребовало отдельно согласованного quality135:
`c826cb4e7443c628c3195391513137048689685d`, Actions654/ERP4244 running.
Причина из серверного traceback: production_case_mo_id отсутствовал в
родительской форме quality_alert_board_form при использовании в invisible.
Новые approvals-изменения не вносят правок в quality или другие модули.

## Согласованные решения и настройки

- Только staging company1: default supplier2951 установлен через UI,
  сохранен, перечитан после reload и подтвержден сервером. Сам партнер
  и production не изменялись. Это отдельное разрешение пользователя.
- Оплату подтверждают только проведенные платежи/выписки по достоверной
  native связи. Ручные purchase.advance без подтверждения оставляют
  финансовый статус и дату неопределенными. Вымышленных дат нет.
- При копировании очищаются только несовместимые сотрудники новой заявки;
  совместимые сотрудники, проект и исходная заявка сохраняются.
- Дмитро uid72: сохранены четыре отдельно подтвержденные группы stock
  manager, mrp manager, quality production master/executor. Существующий
  quality manager сохранен. Компании и разрешенные склады не менялись.
  Read-only with_user(72), без sudo: workcenter read/write/create/unlink
  ACL=True, одна видимая запись, форма доступна. Рабочие центры не менялись.

## Подтвержденные дефекты и исправления

1. OWL при добавлении первой строки: Many2One extractProps терял dynamicInfo.
   Сохранен второй аргумент native descriptor; добавление строки проходит.
2. Save черновика ошибочно отвергал computed supplier=False как audit input.
   Удаляется только пустой computed supplier; positive/audit injection
   остаются запрещенными. Supplier readonly до разрешенного состояния.
3. Registry scalar compute падал из-за depends_context(active_test): native
   cache key ожидает relational field.context. Убрана эта зависимость,
   поиск evidence нормализован active_test=False с прежними ACL/company.
4. Серверная сортировка четырех progress-полей существовала, но native
   metadata запрещала UI-сортировку. Sortable=True только для этих четырех
   полей, независимо от custom action context, который view_service удаляет.
5. Подтвержденные ERP-UA prebill advances игнорировались bill-only расчетом.
   Добавлен optional adapter по native advance ledger/posted payment/statement
   и фактическим датам. Неполная/недоступная цепочка дает неизвестное значение.
6. USD опыт опроверг предположение о валютах native totals. Фактически
   advance_total_amount — PO currency, converted_amount — company currency.
   Сравнения исправлены; native conversion не воспроизводится догадками.
7. Supplier option href="#" переводил на Home: stopPropagation обходил
   глобальный native preventDefault. Узкий .stop.prevent сохраняет выбор
   и текущую заявку; проверено с другим поставщиком и возвратом исходного.
8. В одной транзакции archive employee -> copy сохранял неактивного сотрудника:
   public SQL view не flush-ит pending write source-модели. Перед public
   ACL-aware search выполняется flush только active/company_id выбранных
   сотрудников, без sudo. До fix copy622; после fix recipient=False,
   initiator/project/source сохранены. Повторный runtime PASS.

Исправления не повышают версию выше согласованной .14, не ослабляют
утвержденные условия, удаление, procurement history и правила компаний.

## Матрица текущей приемки

Это только текущая приемка восстановленной базы. Старые PASS не прибавлены.
PASS означает указанный объем; ограничения других ролей вынесены в R02.

| ID | Проверка | Результат | Фактическое доказательство / граница |
| --- | --- | --- | --- |
| L01 | Portable regressions | PASS / SKIP | 146 total:144 PASS,2 SKIP; внешняя Enterprise view architecture не предоставлена |
| L02 | Python/XML/manifest/ACL/PO/definitions | PASS | 79 Python,13 XML;147 ORM tests collected, не executed |
| L03 | JS handlers и URL | PASS | 9 handler scenarios,16 URL cases; native descriptor/domain/context сохранены |
| L04 | Native Community adapter | PASS | 19 реальных native bill/payment/receipt/return/hidden bill/SQL checks, отдельная disposable DB, rollback |
| L05 | Native OWL templates | PASS | Реальный Odoo apply_inheritance_specs и OWL:3 шаблона compile, comment render/change, supplier defaultPrevented/no bubbling; nested autocomplete anchor явно fixture |
| L06 | Projection throughput | PASS | 10k evidence rows/1 native POL,0.492s; это local projection benchmark, не staging |
| E01 | Staging versions/Studio/project | PASS | approvals14,quality135; combined arch доступен, Date dates/employee M2O/project metadata совместимы |
| E02 | Enterprise/ERP-UA ORM suite | BLOCKED | 147 tests только collected; отдельного лицензированного окружения нет, shared DB suite запрещена |
| Q01 | Четыре группы Дмитро | PASS | Все четыре True после последнего deployment; исходные компании/склады сохранены |
| Q02 | Workcenter uid72 | PASS | Без sudo ACL R/W/C/D=True,search_count1,get_view(form) доступен; это не полный quality workflow |
| A01 | Archive/unarchive | PASS | UI draft/approved; server new/pending/approved/refused/cancel и approved+RFQ: status/lines/history/PO сохранены |
| A02 | Comment и audit текущего owner/admin | PASS | Draft add,pending edit,approved clear с old/new/author/date; after RFQ и во всех archived статусах server write PASS |
| A03 | Native supplier/pricing/new RFQs | PASS | NativeA/manualB,qty3×10 и2×12; P16814/P16815 новые draft RFQ, P16813 не дополнен; supplierinfo не менялись |
| A04 | Индикатор ! и approved picker | PASS | Missing description/URL/product; picker сохраняет qty/URL. Vendor без price: точный blocker, кнопка RFQ скрыта; возврат native seller убирает !/возвращает кнопку без reload |
| A05 | Обе кнопки product wizard | PASS |13227 первая кнопка;13228 Create/Edit+Save,quantity2,UoM м в product/purchase/line,URL сохранен; supplier2951 автоматически у обоих |
| A06 | Cancel modal без лишних товаров | PASS | До Save count template/variant0; после повторного Save ровно1/1, first product не изменен |
| A07 | Registry no-bill/receipt/planned date | PASS |151→P16813,изначально not_invoiced/pending,date planned19; позднее confirmed advance меняет только финансовые колонки |
| A08 | Sorting четырех колонок | PASS | Реальные native arrows работают; server sort также измерен на текущем объеме |
| A09 | Search/archive/export | PASS | TEST number/receipt filter; archived2259; CSV только собственной151,все4 progress поля |
| A10 | Bill→partial→full | PASS | Staging normal uid64 rollback:posted unpaid;10→partial/date18;33.20→in_payment/date18, native totals совпали |
| A11 | UAH prebill→bank match→cancel | PASS |20→partial/date17;43.20→in_payment/date18;statement match→paid/date19;cancel сохраняет paid/date19,receiptcancel; rollback |
| A12 | USD prebill | PASS |20USD/43.20USD→partial/in_payment,date17/18; company906.55/1956.45UAH, native currency semantics; rollback |
| A13 | Manual advance без подтверждения | PASS |Native20/43.20 не считаются доказательством. Повтор на clean TEST17063:statusFalse,dateFalse; rollback |
| A14 | Direct posted statement без payment | PASS |Clean TEST17063, native AML balance20/statement link/paymentFalse;partial,date16,оба assertionTrue; rollback |
| A15 | Browser confirmed advance/filter/CSV | PASS |Persistent own TEST payment15992,posted20UAH/date17,RFQ P16813 draft;UI Частково оплачено/date17,filter1,CSV partial/2026-12-17/P16813/qty3 |
| A16 | Duplicate request | PASS |UI draft fresh2259/new/new number/current owner; procured copy no PO/audit flags/manual supplier. Compatible employees/project preserved; inactive recipient only cleared after fix |
| A17 | Project/employee registry/grouping | PASS |Project489 request2261 и оба RFQ;employees621/622 в обеих строках. UI employee groups2rows/qty5;PO groups P16814 qty3 иP16815 qty2,ссылка открывает17063 |
| A18 | Supplier dropdown navigation | PASS |После4253/4255 native option остается на request2262; другой vendor и возврат default без Home navigation |
| R01 | Server terms/history guards | PASS |Qty/description/URL/O2Mqty/supplier after RFQ/history line delete/approved parent delete/repeat RFQ denied; employee/project после отправки denied |
| R02 | Другие approvals-роли/компании/concurrency | BLOCKED |Только текущая административная сессия; не выдавались права ради тестов, чужие approval actors не имитировались |
| R03 | Mixed browser flow | PASS |2261 existing+missing→approve→picker→vendorsA/B→2 новых RFQ,count2/list2,source unchanged |
| R04 | Регрессия admin deletion .12/.13 | PASS |Filled approved lines без RFQ удаляются,product catalog сохранен; returned-draft и cancelled parent удаляются; все rollback |
| P01 | Фактическая скорость staging registry | PASS |133 видимых строки,80 read:0.085436s;sort payment0.031290s,receipt0.019089s,planned0.023015s,payment date0.022236s;server timing без network/browser,массовых fixtures нет |

## Данные и воспроизводимость

Созданы только собственные TEST fixtures: category18/prefixTESTV14,
requests2258/2259/2261/2262, lines150/151/153–156, vendors6169/6170,
products13226–13228, employees621/622 без linked user, draft RFQs17062–17064.
Проект489 выбран из доступных, сам проект не изменялся. Это ID тестового
прогона, не ID-зависимость runtime бизнес-логики.

Persisted TEST payment15992:20UAH,date17,ref `TEST V14 UI partial prebill P16813`.
Он создан штатным manual API и native writable ledger link для UI приемки,
без bank export/send/PO confirmation. Отдельные accounting эксперименты
возвращают UserError и полностью откатились. Последняя read-only сверка:
rollback payments0,rollback statements0,оба TEST employees активны.

Manual scripts `scripts/v14_staging_*` имеют staging/own-TEST guards; они
не автозапускаются и не привязаны к рабочим моделям/menu/cron. Metadata/
registry check read-only; fixture scripts явно mutating; experiment scripts
rollback. Их нельзя выдавать за production read-only диагностику.
Все safe_eval helpers проходят реальный Odoo opcode compiler.

Локальный CSV evidence: `.cache/approvals-review-evidence/v14/registry-partial-payment-export.csv`.
Экспорт native dynamic Selection использует ключ `partial`; дата2026-12-17
совпадает с UI17.12.2026, без timezone shift. Рабочие документы не экспортировались.

## Оставшиеся риски

- Нет полного Enterprise/ERP-UA ORM-прогона, отдельной приемки ordinary owner,
  purchase-only и других компаний, настоящего конкурентного RFQ теста.
- Совместное наличие manual advances, скрытых ledger частей или неопределенной
  платежной цепочки дает unknown; проверенные posted payment/statement paths
  не означают покрытия всех возвратов/курсовых/смешанных ERP-UA алгоритмов.
-133 строки staging и local benchmark не гарантируют скорость большой
  production-базы. Staging после восстановления не считается идентичной
  будущему production по правам/настройкам/Studio/dependencies.
- Product stored/manifest version mismatch существовал до .14 и не исправлялся
  в рамках approvals. Его следует согласовать с владельцем product_vataga.
- Доступная приемка завершена, открытых подтвержденных дефектов в проверенных
  сценариях нет. Это не разрешение на production. Main/production не публиковались.
