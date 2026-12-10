# Вклад участников

В проекте участвовали Андрей Мусташкин (`andrey`, GitHub `blurryface0906`), Георгий (`gosha`, GitHub `notquartzz`) и Реналь (`renal`, GitHub `RenRGaming`). Каждый подготовил шесть утверждений своей статьи, исходную ручную разметку и исправления полученных ответов модели.

## Андрей

Подготовил общую структуру проекта и интерфейсы компонентов. Реализовал [self-check](../src/self_check.py), [валидацию](../src/validation.py), проверку комплектности сдачи и тесты этих модулей. Объединил retrieval, verification и self-check в [агенте](../src/agent.py) и общем CLI. Добавил [расчёт основных метрик](../scripts/score.py) и синтетические тесты.

Основные коммиты: [общие интерфейсы](https://github.com/blurryface0906/sciaudit/commit/84fb6f9), [self-check и валидация](https://github.com/blurryface0906/sciaudit/commit/5b4f13d), [интеграция агента](https://github.com/blurryface0906/sciaudit/commit/4e14154), [метрики](https://github.com/blurryface0906/sciaudit/commit/cb08379).

Подготовил полный текст I-JEPA и утверждения `154_C01`–`154_C06`. Проверил шесть утверждений Георгия по FastVLM, а после прогонов также согласовал его 11 corrected-записей. Подтвердил robustness-варианты Георгия и Реналя. Провёл прогоны I-JEPA, проверил ответы, записал исправления и измеренное время. Собрал общий набор, зафиксировал контрольную статью и экспериментальную версию, объединил результаты для отчёта.

## Георгий

Реализовал [клиент LLM](../src/llm_client.py), однопроходный [baseline](../src/baseline.py), этап [verification](../src/verification.py), разбор предсказаний и соответствующие тесты. Подключил клиент к CLI и проверил baseline и агента на синтетическом примере с Gemini.

Основные коммиты: [клиент, baseline и verification](https://github.com/blurryface0906/sciaudit/commit/303e42c), [подключение к CLI и синтетические прогоны](https://github.com/blurryface0906/sciaudit/commit/93a13ea).

Подготовил статью FastVLM и утверждения `157_C01`–`157_C06`. Независимо проверил шесть утверждений Реналя. Провёл основные прогоны и один повтор технического сбоя, проверил доступные ответы и подготовил разбор ошибок. Для C02, C05 и C06 выполнил шесть robustness-запусков.

## Реналь

Реализовал [загрузчик статей](../src/paper_loader.py), [анализ утверждений](../src/claim_analysis.py), [BM25 retrieval](../src/retrieval.py) и тесты. Сравнил средства извлечения текста, подготовил двухэтапный инструмент [подготовки PDF](../scripts/prepare_papers.py) с ручной проверкой страниц и таблиц. Добавил [GigaChat](../src/gigachat_client.py), OAuth, проверку TLS и ограничение допустимых evidence ID в JSON Schema.

Основные коммиты: [загрузчик и поиск](https://github.com/blurryface0906/sciaudit/commit/9f558b5), [подготовка PDF](https://github.com/blurryface0906/sciaudit/commit/924d2ad), [интеграция GigaChat](https://github.com/blurryface0906/sciaudit/commit/0f1539d), [robustness-метрики](https://github.com/blurryface0906/sciaudit/commit/ef3ce5b).

Подготовил статью *Can image generation help visual reasoning? An empirical study* и утверждения `2611_34935_C01`–`2611_34935_C06`. Проверил шесть утверждений Андрея и robustness-варианты I-JEPA. Выполнил свои прогоны, исправления и разбор ошибок. Собрал общий robustness-набор и реализовал [его оценку](../scripts/score_robustness.py), затем рассчитал общекомандные показатели устойчивости.

## Данные и эксперименты

| Участник | Статья | Проверяющий исходную разметку | Baseline | Агент, первый проход | Агент, повтор | Robustness |
|---|---|---|---:|---:|---:|---:|
| Андрей | I-JEPA, 154 | Реналь | 6/6 | 4/6 | 2/2 | 6/6 |
| Георгий | FastVLM, 157 | Андрей | 6/6 | 5/6 | 0/1 | 5/6 |
| Реналь | 2611_34935 | Георгий | 6/6 | 2/6 | 3/4 | 2/4 |

В таблице указано число полученных ответов относительно числа входов. Повторы выполнены только для технических сбоев и сохранены отдельно от основного прохода. Результаты и человеческие исправления находятся в [data/submission](../data/submission), дополнительные результаты в [data/experiments](../data/experiments), журналы запусков в [logs/final](../logs/final). Независимые проверки исходных утверждений записаны в [reviews.jsonl](../data/submission/reviews.jsonl), согласованные решения в [final_annotations.jsonl](../data/submission/final_annotations.jsonl).
