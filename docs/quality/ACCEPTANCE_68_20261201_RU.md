# Приёмка .68: физическая цепочка трёх MO

01.12.2026, staging,64. Коммит e7e22e2e1c76c845ac5423e52a33286768473c49. [Actions524](https://github.com/ERP-Ukraine/vataga/actions/runs/46627121295) success; ERP-UA4020 running. Штатный Apps Upgrade выполнен; Apps CSV installed_version=17.0.2.68, state installed. Main/production/права пользователей не менялись. Артефакты `output/quality-compliance-20261201/browser-68-*`, `installed-68.csv`.

| Проверка | Результат / доказательство |
|---|---|
| Новый исходный выпуск и Shop Floor | PASS .66: [MO16523 CAB/MO/05327](https://vataga-staging.erpu.cloud/web#id=16523&model=mrp.production&view_type=form),3 фактически, операции143/144, lot2470/0000270. Регистрация3 передана следующей операции. Окончательное проведение MO из стандартной формы |
| Два обязательных QC, порядок ID различается | PASS:650/651,001/002 годные,003 FAIL. После первой QC выпуск удерживался. Итог2Stock+1Q, QC обе FAIL |
| Повторная обработка той же детали | PASS: [MO16524 CAB/MO/05328](https://vataga-staging.erpu.cloud/web#id=16524&model=mrp.production&view_type=form), фактически потреблены279/280 и выпущены те же ID в Q, тот же lot. Первоначальное производство16523 и коды не менялись |
| Запрет bad-ID | PASS .66:003/281 отклонён до движения. Резерв/снятие/повторный подбор только разрешённых279/280 выполнены штатным мастером |
| Частичный FAIL при общем карантинном quant | PASS .68:652/653,001 PASS,002 FAIL, обратный порядок. Выпущен1, новый bad1 удержан отдельно от старого bad003. Фактический общий quant Q2/Stock1/reserved0 |
| Новый канонический Alert | PASS: [Alert87](https://vataga-staging.erpu.cloud/web#id=87&model=quality.alert&view_type=form), обе QC652/653, конкретный bad002, [disposition32](https://vataga-staging.erpu.cloud/web#id=32&model=quality.production.disposition&view_type=form):проверено2/выпущено1/удержано1. В его решение не входит прежний003; автоматический Alert не дублировался второй QC |
| Исправления UNIT66-B01/UNIT67-B01 без обходного порядка | PASS .68: новый [MO16525 CAB/MO/05329](https://vataga-staging.erpu.cloud/web#id=16525&model=mrp.production&view_type=form),1. Сначала явная подготовка, затем подбор001, затем исходный lot/qty и штатное проведение. Обе прежние ошибки отсутствуют, резервы/WO/guards не исправлялись вручную |
| Все обязательные PASS после третьей обработки | PASS:QC654/655, тот же001, выпуск1. Итог lot2470 Q2/Stock1/reserved0, всего3, новых единиц не возникло |
| Исходная идентичность и полная история | PASS: [unit279](https://vataga-staging.erpu.cloud/web#id=279&model=quality.production.unit&view_type=form), кодQVU:038df3d863a746f28eece4bba0aed0c9. source316357, первый release316358, текущий316367; шесть sample QC650–655, номера строк1/3/1/2/1/1. История native receipts, consumption по1 и releases CAB/INT/00094–00096 |
| Сквозной serial/SN и continuation backorder | Native ORM/Stock PASS; отдельные Enterprise browser операции ещё не выполнены, не выдаются за PASS браузера |
| Ordinary C/critical инициатор/исполнение D | BLOCKED в браузере64: узких C Master/Executor нет; реальные группы не менялись. Разделение Master≠Executor сохранено. Не заявляется списание или разборка новых bad2 |
| Назначенная отдельная post-MO QC | OPEN, следующая разработка B; свободное копирование/перезапись QC не включалось |
| Аппаратный сканер/принтер; полный licensed EE ORM | BLOCKED/не выполнено. Ручной ввод реального кода и локальный адаптер не подменяют эти проверки |

Локальный кандидат .68:47 native методов PASS, включая новый настоящий Form/web_save с операционной BoM. Четыре shared-lot/C/prepare concurrent сценария повторно PASS; прежние9 и pure54 проходили на .67, их алгоритмы не менялись. AST59/XML20 PASS. В адаптере19 исходных моделей byte-identical,11 QC методов и настоящий MRP wrapper; EE QC/QCP/ZVT base объявлен.

Во время rebuild4020 один запрос сканера получил потерю соединения. После восстановления и Apps Upgrade сначала прочитана QC652:скан не сохранился, затем выполнено новое действие. Ни таймаут, ни перезапуск не объявлены дефектом складской логики или успешной операцией.

Весь B этим срезом не закрыт; назначенный post-MO процесс и оставшиеся согласованные MRB/A/D/E продолжаются.
