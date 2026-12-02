# Кандидат .73: количественные решения входного брака

02.12.2026. База — установленная72/fee27dd92. [Архитектура](INCOMING_DISPOSITIONS_ARCHITECTURE_20261202_RU.md), [реальная приёмка MRB72](ACCEPTANCE_72_20261202_RU.md). Этот отчёт описывает локального кандидата; installed_version73 и browser PASS до фактической установки не заявляются.

Новый `quality.incoming.disposition` хранит только назначение части существующего hold: action/bucket/quantity/reason/actor/time и конечный результат либо отмену с причиной. Возврат, scrap и «Інше» не занимают одно количество одновременно. Исходная QC не меняется. Stock и quants остаются единственным складским учётом. Одна оправданная постоянная модель, без новых групп, меню, JS или ещё одного approval registry.

Под прежним hold lock/version-touch свободный bucket вычитает active claims. Это относится и к прежним приёмке/быстрому возврату, и к переклассификации при сплошном контроле. Чужое ожидающее unchecked-количество нельзя превратить в свободное bad/good. Private execution исключает только собственный claim; зарезервированный ключ нельзя занять старым мастером или JSON boolean-context. Повтор исполнения возвращает тот же документ.

Quality User фиксирует решение контроля, Stock User выполняет стандартный return/scrap своими правами. Для Quality-only проверяется readonly Stock evidence собственного уже доступного hold; generic Stock ACL, проведение через sudo и новые группы не выдаются. Существующее требование Quality+Stock для приёмки не ослаблено. Мастер/складское разделение производственного C не менялось.

Scrap — только доказанный bad после полного контроля, точные product/lot/company/owner/package/source, стандартный stock.scrap из входного Q, replenish=False. После проведения проверяются реальные move lines и количество; неожиданный результат native MRO откатывает всю транзакцию. Новый readonly link и неизменяемая operation сохраняют аудит. Picking обязателен для прежних release/return, scrap — для нового kind; move обязателен всегда. Баланс: received = released + returned + scrapped + held. Старые данные соответствуют новому SQL check без миграции.

UI — одно действие из поступления/hold/входного Alert, существующий мастер подтверждения, обычная форма решения и связанные stock documents в подробностях. «Інше» требует комментарий, остаётся вQ и не имеет исполнения Stock. Неисполненное решение отменяется с причиной без удаления. Два небольших MRB UI GAP72 включены в этот функциональный кандидат: локализованный мастер причины без технического Mode, скрытая повторная доработка уже возвращённого Alert.

| Проверка | Фактический результат |
|---|---|
| Полный source/Stock/MRP upgrade | **PASS144/0/0**: прежние132 +12 новых. `native-incoming73-final3.log` |
| Чистая установка финального источника | **PASS144/0/0**, новая isolated localhost DB quality_units_clean73final; `native-incoming73-clean-final.log` |
| Новые негативные/Stock | **PASS12**: scrap2+return2+manual1, запрет legacy overlap/bad release, repeat/key collision, cancel/reselect/history, no FAIL/no fullcontrol, forged create/write/default-context, scrap child/ML tamper, SN/owner/package, Quality-only не исполняет Stock, UI release свободногоgood, reclassification overlap, rollback реального движения при подмене native destination |
| Pure | **PASS57**: release18/residual20/unit19 |
| Конкуренция | **PASS33**: прежние22,6 MRB,5 новых incoming. Claim/claim, claim/return, execute/execute, cancel/execute, claim/inspect — реальные PostgreSQL connections/native retry. Двойных движений нет |
| Подлинность | 27 byte-identical actual model files,111 actual test method bodies; actual incoming parent forms/new views валидированы над явно объявленной недоступной EE базой. `validation-73.json` |
| Независимое собственное ревью | Исправлены до публикации: переклассификация занятого unchecked, коллизия legacy ключа, подмена scrap child и контроль posted scope. Отдельный повтор MRB race был прерван конфликтом двух параллельных fixture setup в одной disposable DB; после завершения другого harness повтор6PASS, без изменения бизнес-кода |

Локальный адаптер **не является полной Enterprise-приёмкой**. Полный licensed ORM, аппаратный scanner/printer, C Master124/Executor125 и два MRB голоса в отдельных сессиях остаются BLOCKED. Native QUnit70:56 functional assertions PASS/2 environmental teardown FAIL, не clean PASS.

Upgrade — только штатный staging deploy и Apps Upgrade quality_vataga. ORM создаёт модель/ссылки/check/selection. SQL/data/backfill/stock migration и назначения прав не нужны; workflow/server/другие модули не меняются. После фактической установки — отдельный AQC-C-TEST receipt и реальный цикл mixed return/scrap/manual/cancel, quants/move lines, QCFAIL и регрессия MRB/C-G01/B.

Оставшиеся deviation constructor/GQAR/both, repair/recheck, recall, D, replacement и E **не объявляются реализованными** этим срезом. Следующие кандидаты продолжают согласованный процесс по зависимостям.
