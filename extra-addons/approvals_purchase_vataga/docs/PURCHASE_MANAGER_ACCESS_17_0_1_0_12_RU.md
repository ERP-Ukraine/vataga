# Закупочный администратор и удаление заявок / 17.0.1.0.12

16.12.2026. Только staging. Production/main не публикуются. Новых групп, изменения implied groups и назначений существующих пользователей нет.

## Права

Используется purchase.group_purchase_manager. Native purchase ACL уже дают создание/редактирование product.product/product.template/supplierinfo; дополнительные ACL каталога не нужны. Пять новых групповых record rules дают read purchase request/line/approver в активных разрешенных компаниях и write approved request/line для проверяемых операций заполнения товара/RFQ. Create/unlink и write approver этим правилам не выдаются. Native global multi-company rules продолжают пересекаться с ними. Старые Approvals rules/ACL не изменяются.

Реестр освобождает именно purchase manager от owner-only ограничения. Обычный purchase user и сотрудники без Approvals-роли остаются в собственном scope. Контекст реестра ничего не расширяет. Чтение договорных/спецификационных заявок новыми правилами не разрешается.

Новый пользовательский compute vataga_purchase_operator_only отделяет доступ по роли закупщика от native полномочий владельца, назначенного согласующего, настроенного руководителя и Approvals-ролей. Для оператора доступны read и ограниченные private технические записи после проверенных бизнес-операций. Произвольная запись реквизитов/условий блокируется сервером; утвержденная строка разрешает только прежний one-shot resolve missing product и закрытый RFQ FK. Все шесть публичных workflow methods отклоняются для оператора до делегирования native MRO. Если у человека независимо есть native полномочия владельца/согласующего/Approvals, полная штатная цепочка сохраняется; сама покупочная роль не создает этих полномочий.

На форме оператору закрыты workflow-кнопки и редактирование реквизитов, сохранены native/ERP/Studio modifiers. Мастер работает в readonly-таблице. Проект доступен purchase manager на существующем account.analytic.account с native domain/компаниями/ACL, без analytics/Approvals membership и без sudo. Никакого дополнительного доступа к analytic accounts, сотрудникам, договорам или другим бизнес-моделям не выдается.

## Удаление

Approvals administrator = approvals.group_approval_manager. Только для него исключение из консервативного lock: текущие new («До розгляду») или cancel («Скасовано»), включая ранее отправленные/утвержденные и возвращенные заявки, можно удалить при отсутствии истории RFQ. Текущие pending/approved/refused этим исключением не разрешаются.

История RFQ: исходный маркер либо native purchase_order_line_id либо сохранившаяся reverse связь PO. Последняя проверяется SQL EXISTS, возвращающим только boolean для отказа; Approvals admin не получает PO read ACL. Даты/авторы/история не дописываются. Удаленная до установки история без свидетельств не восстанавливается догадками.

Остальные пользователи сохраняют прежние ограничения и native unlink rules. Покупочная роль сама не разрешает unlink; существующее право владельца никогда не отправленного unlocked draft не отменяется. Удаление родителя всегда проходит native ACL/rules и company check. Штатное правило удаления строк допускает только cancel и иначе блокирует требуемое удаление возвращенной заявки new даже Approvals admin. Поэтому только внутри проверенного удаления целого родителя его товарные строки удаляются с узким sudo после повторной проверки роли, состояния, отсутствия RFQ, native parent unlink, child ACL и компании. Прямое удаление строк так не разрешается. Доступность штатного пункта Delete управляется vataga_can_delete через собственный form controller; чужой js_class не заменяется, серверная защита остается обязательной.

## Проверка

Исходная rollback-проба на чистой purchase-manager роли: чужая TEST2097 read denied, registry0, native product create разрешен. TEST-user полностью откатан.

Локально114 portable/16 URL PASS,58 Python/12 XML,9 JS syntax PASS;125 EE tests только collected, execution BLOCKED. Добавлены изолированные Enterprise regression для роли/неpurchase/защиты/мастера/RFQ и admin deletion. TransactionCase/HttpCase на общей staging не запускаются.

После публикации планируется actual ORM rollback-проба из текущей авторизованной сессии с временными TEST users/категориями/заявками/RFQ. Существующие пользователи/права/пароли и рабочие документы не меняются. Отдельно проверяются assembled view/web_read под фактической ролью и UI текущего администратора. Полная интерактивная приемка в отдельной роли не объявляется пройденной по одной административной сессии.

Результаты deployment/Upgrade/повторных runtime-проб будут добавлены после фактической проверки.


## Native unlink and condition protection

The separate vataga_purchase_terms_readonly flag protects agreed conditions (including reason and ERP fields) for purchase managers who independently have a native approver/owner role. Their native workflow remains available; Approvals administrator authority is preserved.

Native approval.request.unlink explicitly unlinks its product lines. The exception uses process-local REQUEST_DELETE scoped to the exact checked parent IDs. RPC booleans/strings cannot reproduce it. Native parent rules and child ACL remain mandatory; the native child cancel-only unlink rule is bypassed solely for this checked Approvals-admin parent deletion. Direct locked-line unlink and One2many mutations remain denied. No record rule, group membership or persistent user privilege is broadened for deletion.

Intermediate deployments: Actions620 / ERP-UA4187 and Actions621 / ERP-UA4188 reached running. Actions622 failed with HTTP exit22 at rebuild request before a build ID was returned. Final runtime verification follows successful publication of the complete fix.
