# Ревью и интеграция PR Реналя

Оператор: Андрей. Инструмент: Codex. Ветка feature/self-check, исходный commit 3a6d670192cd6d68dfe4d71be71ef5c2ec61bdf3. Входящая ветка feature/retrieval, commit dacd58c675442bb52e5f08396bafd55afcd0769c. Задача интеграции поручена Андреем явно. S04/S05 остаются IN_PROGRESS до подключения модельных компонентов и реального прогона.

## Изменения

Прочитаны код и документация PR #1, в отдельном checkout запущены его тесты. Ветка объединена локально, конфликты в paper_sources.jsonl, DECISIONS.md и PROJECT_STATE.md разрешены с сохранением данных обеих частей. Старые журналы Реналя сохранены. Подробнее о находках: docs/REVIEW_RETRIEVAL_PR1.md.

В paper_loader.py подключены read_json и resolve_article_path из validation. Добавлены регрессионные тесты неоднозначного JSON и Windows-путей. Тест UTF-8 исправлен, отсутствие привилегии создания символической ссылки фиксируется как skip.

Реализованы src/agent.py и run.py. Интеграционные проверки используют настоящий loader, анализатор, retrieval, self-check и validation. Только verifier и клиент подменены синтетическими реализациями. src/llm_client.py, src/verification.py и src/baseline.py не изменялись. Схемы, contracts.py и основные requirements.txt сохранены.

## Команды и результаты

- Исходный PR, `python -m pytest -q` в Windows-песочнице: 122 passed, 7 failed. Вне песочницы: 127 passed, 2 failed. Экспортные ошибки WinError 5 исчезли вне песочницы. Остались тест кодировки и создание symlink без привилегии.
- Синтетический диагностический пример подтвердил принятие повторного paper_id и C:paper.json загрузчиком, отказ на UTF-8 BOM. После исправления соответствующие проверки вошли в pytest.
- Полный объединённый набор, `python -m pytest -q`, вне песочницы: exit code 0, 247 passed, 1 skipped in 6.55s. Единственный skip: Windows WinError 1314 при создании реальной символической ссылки.
- `python scripts/validate.py --kind input --path data/submission/inputs.jsonl`: 6 input records, exit code 0.
- `python scripts/validate.py --kind annotation --path data/submission/manual.jsonl --inputs data/submission/inputs.jsonl`: 6 annotation records, exit code 0.
- Обе статьи загружены общим loader и проверены validate_paper. I-JEPA: 217 блоков, SHA-256 77356088580985513cef0670ff4c8b2df44013d7fdea4532a9d37f314b6f5be5. Статья Реналя: 363 блока, SHA-256 fe6249c7b1a93b15a57e93622bcc7a935c185dd27cd74dc9cd665e009bddaa7f.
- inputs.jsonl и manual.jsonl побайтно совпадают с файлами пользователя из Downloads. Все шесть статусов draft сохранены. В paper_sources.jsonl находятся обе статьи.

## Продолжение

Прочитать docs/INTEGRATION.md. Перенести часть Гоши, заполнить run.build_client под его конструктор и настройки. Проверить один синтетический пример с настоящим клиентом, затем выполнить подготовку и фиксацию экспериментальной конфигурации. Промпты, модель, бюджет и holdout до финальных запусков ещё надо согласовать.

Полное извлечение Docling и научные вердикты реальных claims не запускались. Ревью данных требует уточнения предварительного ID статьи Реналя. Готовность итоговой сдачи не заявляется. PR в main отдельно не закрывался и не объединялся через GitHub, изменения публикуются в ветке Андрея.
