# SciAudit

Проект команды ДИНАСТИЯ по курсу «Технологии LLM для задач R&D». Проверяем научные утверждения по полному тексту статьи и сравниваем ручную разметку, один вызов LLM и агента с поиском и самопроверкой.

В эксперименте три статьи и 18 клеймов. Baseline дал 18 ответов, агент 11 на первом проходе и ещё 5 после отдельного повтора. Для robustness подготовлено 16 вариантов, получено 13 ответов. Все доступные ответы проверены людьми.

## Результаты

- [Отчёт PDF](reports/report.pdf) и [редактируемый текст](reports/report.md): методы, метрики, ошибки, время проверки и устойчивость.
- [Вклад участников](reports/contributions.md): код, данные, проверки и коммиты.
- [Презентация PowerPoint](reports/presentation.pptx): 9 редактируемых слайдов без заметок.
- [Метрики в JSON](reports/metrics/): общая оценка, каждая статья, контрольная I-JEPA и повторы.

В основной оценке baseline правильно определил 13/18 вердиктов. Агент дал 7 правильных ответов на 18 входов, с покрытием 11/18. На общих 11 завершённых клеймах у baseline 6 правильных ответов, у агента 7. Первый проход и результаты после повторов показаны отдельно.

## Установка

Нужен Python 3.11 или новее. Из корня репозитория:

```bash
python -m venv .venv
```

Активируйте окружение: `.\.venv\Scripts\Activate.ps1` в PowerShell или `source .venv/bin/activate` в Bash. Затем:

```bash
python -m pip install -r requirements.txt
python -m pytest -q
```

Тесты работают без модели и API-ключа. При итоговой проверке на Windows прошли 362 теста, один тест символических ссылок пропущен. В песочнице Windows тестам экспорта PDF может потребоваться разрешение на создание жёстких ссылок.

## Подготовка локального текста I-JEPA

FastVLM и статья о visual reasoning находятся в `data/papers/`. Полный текст I-JEPA и его форматированная копия исключены из Git. Их можно восстановить локально:

```bash
python -m pip install -r requirements-paper.txt
python scripts/prepare_ijepa.py --download
python scripts/prepare_ijepa_format.py
```

Первый скрипт загружает PDF и HTML arXiv v3, затем создаёт JSON и страницу для сверки. Второй восстанавливает FORMAT-копию и проверяет её SHA-256 относительно замороженного эксперимента. Подробности: [I-JEPA](docs/IJEPA_PREPARATION.md), [подготовка PDF](docs/PAPER_PREPARATION.md).

## Пересчёт без API

После подготовки локальных статей все таблицы отчёта можно получить из сохранённых ответов:

```bash
python scripts/summarize_results.py --output-dir reports/metrics_recomputed
```

Каталог назначения должен быть новым. Скрипт вызывает существующие оценщики, проверяет входы, считает основной результат, отдельные повторы, общие клеймы, holdout, время человеческой проверки и robustness. Проверенные результаты уже находятся в `reports/metrics/`.

Отдельный расчёт baseline:

```bash
python scripts/score.py --gold data/submission/final_annotations.jsonl --pred data/submission/llm_raw.jsonl --corrected data/submission/llm_corrected.jsonl --holdout-paper 154
```

Для основного агента:

```bash
python scripts/score.py --gold data/submission/final_annotations.jsonl --pred data/submission/agent_raw.jsonl --corrected data/submission/agent_corrected.jsonl --holdout-paper 154 --allow-missing
```

При неполном покрытии `score.py` выводит метрики с пропусками и возвращает код 2. Общий пересчёт через `summarize_results.py` завершается успешно, а диагностические сообщения сохраняет отдельным JSON.

Проверка форматов и комплектности:

```bash
python scripts/validate.py --kind input --path data/submission/inputs.jsonl
python scripts/validate.py --kind prediction --path data/submission/agent_raw.jsonl --inputs data/submission/inputs.jsonl
python scripts/check_submission.py --data-dir data/submission
```

Последняя команда вернёт ошибку комплектности: в основном агенте отсутствуют семь ответов. Это сохранённые технические сбои. С учётом одного повтора остаются два пропуска, `157_C03` и `2611_34935_C02`. Они перечислены в [missing.json](data/experiments/missing.json). Проверка формата не подменяется проверкой полного покрытия.

## Версия модели и повторение запусков

Для итоговых прогонов использованы тег `sciaudit-eval-v2`, коммит `adf9ae359ba242666bbff69da781f144ab578d8d` и [config/gigachat_final.json](config/gigachat_final.json). Фактическая версия во всех полученных ответах: `GigaChat-2-Max:2.0.30.01`. После фиксации настройки и промпты не менялись. Сведения о заморозке находятся в [config/experiment.json](config/experiment.json).

Повторные обращения к модели выполняйте в отдельной чистой копии на этом теге. Подготовьте локальные статьи, задайте `GIGACHAT_CREDENTIALS` через окружение и при необходимости `GIGACHAT_CA_BUNDLE`. Не записывайте ключ в конфиг или команды, сохраняемые в репозитории.

Следующие команды обращаются к API и создают новые результаты:

```bash
python run.py --method baseline --stage final --config config/gigachat_final.json --input data/submission/inputs.jsonl --output outputs/baseline_new.jsonl
python run.py --method agent --stage final --config config/gigachat_final.json --input data/submission/inputs.jsonl --output outputs/agent_new.jsonl
```

Настройка клиента и TLS описана в [INTEGRATION.md](docs/INTEGRATION.md) и [GIGACHAT_ACCEPTANCE.md](docs/GIGACHAT_ACCEPTANCE.md). Пересчёт сохранённых результатов не требует ключа.

## Структура

| Путь | Содержание |
|---|---|
| `data/submission/` | 18 клеймов, ручная разметка, ревью, gold, основные raw и corrected |
| `data/experiments/retry/` | Успешные ответы отдельных повторов агента и их исправления |
| `data/experiments/available/` | Основные ответы агента вместе с успешными повторами |
| `data/robustness/` | 16 вариантов, человеческие подтверждения и 13 ответов |
| `logs/final/` | Манифесты, события и ошибки итоговых запусков |
| `src/` | Загрузка статьи, BM25, baseline, verification, self-check и валидация |
| `scripts/` | Подготовка статей, проверка данных и расчёт метрик |
| `reports/` | Отчёт PDF и Markdown, презентация PPTX, вклад и метрики |
| `docs/project.pdf` | Задание курса |
