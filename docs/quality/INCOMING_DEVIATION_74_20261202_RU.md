# .74: разрешение на отклонение входного брака

02.12.2026. Продолжение A11–A12 по первой схеме и утверждённым01.12 уточнениям. [Архитектура](INCOMING_DEVIATION_ARCHITECTURE_20261202_RU.md), [фактическая приёмка74](ACCEPTANCE_74_20261202_RU.md). Исправленный8e37b766 установлен на staging: Actions533/ERP4038, native Apps CSV installed_version17.0.2.74. Constructor-only отказ/reselect/принятие1 + scrap1 после good3 и независимый GQAR-only release2 подтверждены реальными native Stock; два разных обязательных согласующих остаются browser BLOCKED.

Одна неизменяемая часть incoming disposition73 получает native approval.request. Маршрут задаётся явно на обязательных quality.point через обычную approval.category; существующие строки category approvers обозначают конструктора/GQAR. Один или оба, каждый выбранный участник обязателен, два разных пользователя при двух ролях. Минимум равен составу, без менеджера/последовательности. Новых security roles, назначения людям групп или отдельного approval engine нет. Все обязательные QCP удержания должны указывать одну однозначную настроенную категорию. Не настроено — движения нет.

Выпуск допускается только для классифицированного суцільним контролем bad выбранного claim. Нужны все собственные native голоса с действующими native ACL/record rules; права техрады конструктору не выдаются и не требуются. После согласований сотрудник с прежними Quality+Stock правами отдельно исполняет стандартное Q→Stock перемещение. Нативные quantity/lot/SN/owner/package/source/destination проверяются перед и после проведения. QCFAIL не меняется. Прежняя release/bad команда без защищённого подтверждённого claim запрещена.

Отказ через существующий мастер обязательной причины оставляет approved/refused голоса в native истории, отзывает разрешение, отменяет невыполненный claim и освобождает количество для нового выбора действия. Следующее решение — другой immutable claim/request, старый голос не переносится. Изменения QCP route, category policy, роли/состава отзывают невыполненные разрешения; восстановление настроек не оживляет их. Выполненные движения и история не переписываются. Прямые writes/status/reset/delete/default-context/чужой голос защищены теми же private-token guards, что MRB; производственные MRB маршруты и C полномочия сохранены.

Критическое собственное ревью: первая отправка сериализована не только hold-lock, но и touch/flush строк QCP/category, чтобы REPEATABLE READ не позволял отправить устаревший маршрут одновременно с настройкой. Исполнение и отмена используют общий hold version; конечные native move lines дополнительно проверяются внутри savepoint. Подмена назначения имитированным native MRO откатывает picking/operation/claim целиком. Убрана избыточная кнопка перехода к тому же approval — достаточно стандартного связанного поля. Малые73 UI GAP State/Disposition и текст отменённого manual устранены в функциональном кандидате, отдельной косметической версии нет.

## Локальные результаты

| Проверка | Результат |
|---|---|
| Финальный upgrade source/native Stock | **PASS158**, `native-deviation74-fixed-upgrade.log`, исходная73 clean73final |
| Финальная чистая установка | **PASS158**, `native-deviation74-fixed-install.log`, новая clean74fixed |
| Чистые расчёты release/residual/unit | **PASS57**,18+20+19 |
| Новая конкурентность | **PASS8**: execute/execute, approve/approve, execute/revoke, execute/cancel, approve/refuse, approve/execute, send/send, send/route. Реальные PostgreSQL транзакции, штатный retry, реальные quants и native Stock |
| Прежняя конкурентная регрессия | **PASS33**:22 B/Stock/continuation/assigned/backorder +6 MRB +5 incoming claims |
| Побайтовое соответствие адаптера | **PASS28** actual model files;125 исходных test bodies AST-identical, включая14 новых deviation tests; AST/XML/manifest/diff checks |

Новые14 tests включают constructor-only/GQAR-only/both, один голос недостаточен; mixed5=good3+deviation1+scrap1; отказ/reselect/history; route/member/role/minimum revoke; direct/default/foreign/reset/delete; no-Stock actor; legacy bad release запрет; serial/owner/package; exact native destination rollback; default claim не получает чужое approval; реальный отдельный native approver tree вместо несуществующего inline tree.

## Обнаруженный дефект VIEW74-01

Первый commit `1c32fd98b35309efb4842a90410c970260d20fa1` опубликован на staging, [Actions532](https://github.com/ERP-Ukraine/vataga/actions/runs/46893824490) **FAIL**, ERP-UA4036 failed. Apps Upgrade не запускался. Staging продолжил обслуживать .73 (проверено в Apps). GitHub содержит только status failed, полный ERP-UA traceback недоступен без отдельной авторизованной vendor session; повтор вслепую не запускался.

Независимо через штатные средства разработчика прочитана фактическая Enterprise архитектура: [view1638](https://vataga-staging.erpu.cloud/web?debug=1#id=1638&model=ir.ui.view&view_type=form), `approvals.approval_category_view_form`, содержит только `<field name="approver_ids"/>`. Дерево автоматически подставляется из отдельного [view1640](https://vataga-staging.erpu.cloud/web?debug=1#id=1640&model=ir.ui.view&view_type=form), `approvals.approval_category_approver_view_tree`. Исходный XPath74 ошибочно искал inline tree. Объявленный адаптер содержал выдуманный inline tree, поэтому первоначальные157 не выявили интеграционный дефект.

После приведения адаптера к реально прочитанной структуре старый кандидат воспроизвёл **RED ParseError: XPath cannot be located in parent view**, `native-deviation74-actual-parent-RED.log`. Исправление наследует отдельный native tree модели approval.category.approver. Добавлен негативный тест старого XPath и положительная проверка правильного subview. Повторные158 upgrade/install относятся к исправленному кандидату; прежние157 остаются историческим preflight. Native views читались без редактирования/сохранения. Это установленный дефект кода и вероятная причина4036; причинность конкретного ERP-UA traceback не подменяется догадкой.

Граница: лицензированные базовые Quality/Approvals модели и часть parent views объявлены адаптером; фактические расширения и Community Stock/MRP загружены. Это **не полная Enterprise ORM приёмка**. Первый preflight154 имел2 ошибки настройки тестового coordinator (не имел Quality Manager); fixture исправлена, серверная проверка не ослаблена. Первый race preflight использовал неактивный локальный OdooBot как согласующего и корректно получил отказ; заменён отдельным активным локальным test voter. Финальные157/57/41 PASS относятся к актуальному исходному коду. Полные EE ORM, две авторизованные сессии для two-voter/C Master≠Executor, hardware scanner/printer остаются BLOCKED. Браузер64 проверяется отдельно и не заменяется адаптером.

## Upgrade и границы

ORM добавляет nullable ссылки QCP→category, claim↔request, selection роли и kind; unique nullable claim/request допускает все исторические NULL. Новых таблиц/групп/ACL/cron/ручных SQL/data migrations нет. Исторические QCP/категории/пользователи не настраиваются автоматически. Stock guard, B/C складские executors, Shop Floor и workflow не изменены. Штатный staging push-triggered deploy → успешная ERP-UA build → Apps Upgrade только quality_vataga → native installed_version CSV → отдельные AQC-C-TEST реальные операции. Main/production/другие модули/права реальных людей не затрагивать.

Артефакты: `output/quality-compliance-20261201/validation-74.json`, `native-deviation74-release-*`, `pure74-*`, `deviation-concurrency74-release.log/json`, `regression-concurrency74.log` и семь дочерних логов. Сначала подтвердить браузером constructor-only own vote/refusal/reselect/exact bad transfer, исходный FAIL и regression; затем component recall/D/replacement/E продолжаются независимо от отсутствующих124/125.
