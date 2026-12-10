# SciAudit

Проект команды ДИНАСТИЯ по курсу «Технологии LLM для задач R&D». Проверяем утверждения из научных статей: ищем подтверждающие или опровергающие фрагменты, определяем вердикт и объясняем его. Сравним ручную разметку, один вызов LLM и агента с поиском и самопроверкой.

В `main` объединены загрузчик статей, анализ утверждений и BM25 Реналя с нашим self-check и валидацией. Общий агент выполняет до двух поисков и передаёт собранные блоки на проверку. `run.py` обрабатывает набор утверждений, сохраняет результаты и логи. Подключены клиент LLM, однопроходный baseline и verification Гоши. Настройка адреса API, модели и ключа описана в docs/INTEGRATION.md. Объединённый код проверен локально без API, синтетический прогон с Gemini ранее выполнил Гоша.

## Быстрый старт

Нужен Python 3.11 или новее и доступ к закрытому репозиторию.

Windows PowerShell:

```powershell
git clone https://github.com/blurryface0906/sciaudit.git
cd sciaudit
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

На Linux и macOS путь к Python окружения: `.venv/bin/python`. Если окружение уже подготовлено, достаточно `python -m pytest -q`.

Тесты работают без API-ключей и обращений к модели. Они проверяют форматы, сигнатуры, self-check, валидацию и тестовый клиент. Команды проверки данных и устройство нашей части описаны в [docs/SELF_CHECK.md](docs/SELF_CHECK.md).

## Общая версия для итоговых прогонов

После ревью PR #3 выбрана модель `GigaChat-2-Max`. Версия запуска: тег `sciaudit-eval-v2`, конфиг `config/gigachat_final.json`, этап `--stage final`. В `config/experiment.json` зафиксированы версия кода, хеши конфига, промптов и входных данных. Контрольная статья: I-JEPA, ID 154. Общий набор содержит 18 согласованных утверждений.

Для baseline, агента и robustness используем эту версию с включённым ограничением evidence ID. Конфиг сохраняет настройки проверенных синтетических прогонов: 4096 выходных токенов, таймаут 120 секунд, без автоматических повторов, восемь кандидатов и один дополнительный поиск. Temperature и seed не передаются. Ключ задаётся через `GIGACHAT_CREDENTIALS`, при необходимости сертификат через `GIGACHAT_CA_BUNDLE`.

Обновите `main` и теги через `git pull --ff-only` и `git fetch --tags`. Для экспериментов используйте checkout тега `sciaudit-eval-v2`. В логах сверяйте фактическую версию модели. При её изменении приостановите оставшиеся запуски и согласуйте общую версию. Предыдущие попытки с Gemini остаются отдельно. Старый локальный `run_ijepa_final.py` рассчитан на Gemini и для этой версии не подходит.

## Синтетическая проверка GigaChat

Создайте проект GigaChat API для физических лиц в Studio. В разделе «Настройки API» нажмите «Получить ключ». Используйте готовое значение **Authorization Key** для `GIGACHAT_CREDENTIALS`. Python читает переменные из окружения процесса. [Быстрый старт GigaChat](https://developers.sber.ru/docs/ru/gigachat/individuals-quickstart).

Если системное хранилище не доверяет цепочке, получите сертификат НУЦ Минцифры по официальной инструкции и укажите абсолютный путь к PEM-файлу в `GIGACHAT_CA_BUNDLE`. Клиент добавляет этот CA к системным доверенным сертификатам. Для OAuth и генерации включены проверка цепочки и имени хоста. [Настройка сертификатов GigaChat](https://developers.sber.ru/docs/ru/gigachat/certificates).

Для baseline, verification и self-check GigaChat отправляет исходную схему вызова в `response_format` с `type=json_schema` и `strict=true`. Локальная проверка JSON Schema остаётся обязательной. Bearer-токен используется только для официального endpoint `https://api.giga.chat/v1/chat/completions`. [Structured output GigaChat](https://developers.sber.ru/docs/ru/gigachat/guides/structured-output).

На `SYNTH_C01` до включения structured output baseline прошёл (`20261210T152347Z-09bc2e17f1`, `warranted`, `b003`), а agent остановился на verification (`20261210T152354Z-4159445304`): ответ содержал Markdown и пояснение после JSON. Последующие проверки описаны в [результатах приёмки](docs/GIGACHAT_ACCEPTANCE.md).

В Bash из корня репозитория введите ключ при запросе. Строку с путём к PEM задайте при необходимости.

```bash
read -rsp 'GigaChat Authorization Key: ' GIGACHAT_CREDENTIALS
export GIGACHAT_CREDENTIALS
printf '\n'
# export GIGACHAT_CA_BUNDLE=/absolute/path/to/ca-bundle.pem

run_dir="$(mktemp -d outputs/gigachat_structured_XXXXXXXX)" || exit 1
python run.py --method baseline --stage development --config config/gigachat_dev.json \
  --input tests/fixtures/contracts/inputs.jsonl \
  --output "$run_dir/baseline.jsonl"
python run.py --method agent --stage development --config config/gigachat_dev.json \
  --input tests/fixtures/contracts/inputs.jsonl \
  --output "$run_dir/agent.jsonl"
```

Для каждого прогона CLI создаёт собственный каталог в `logs/` и выводит его путь. В `run_manifest.json` проверьте `stage=development`, `completed=1` и `failed=0`. В событиях `llm` проверьте `details.parameters.response_format`, исходный `raw_text`, версию модели и usage, включая вызов self-check у агента. Эти команды предназначены для синтетических проверок.

### Экспериментальное ограничение ссылок

В повторных прогонах со structured output baseline (`20261210T153309Z-fdd7fe5776`) и agent (`20261210T153326Z-ab959ba5c9`) вернули читаемый JSON и `warranted`, но оба указали отсутствующий `c003`. Проверка отклонила обе записи. Baseline упомянул `b003` только в обосновании. Agent остановился до self-check.

Для нового эксперимента запустите обе команды выше с `--config config/gigachat_evidence_dev.json`. Новый временный каталог сохранит предыдущие outputs и логи. Флаг `constrain_evidence_ids` добавляет в схему этого вызова все ID переданных блоков и единственный фактический `instance_id`. Baseline использует блоки статьи, agent использует кандидатов текущего шага, включая объединённый список после второго поиска. Для пустого контекста допустим только пустой список ссылок.

Сверьте enum в trace с полным набором ID из фактически отправленного контекста. На пяти синтетических сценариях оба метода завершились без технических ошибок, агент выполнил пять `accept` и один `retrieve`. В RETRIEVE baseline вернул `contradicted`, а агент завершился с `insufficient`. Реальная проверка отдельного длинного входа подтвердила приём enum из 303 блоков для baseline и вложенной схемы self-check для агента. Допустимый ID может указывать на нерелевантный блок. [Результаты, ограничения и команды воспроизведения](docs/GIGACHAT_ACCEPTANCE.md).

## Где что лежит

| Путь | Содержание |
|---|---|
| `AGENTS.md`, раздел 3.4 | Распределение работы и контракт версии 1 |
| `src/contracts.py` | Общие типы, интерфейсы функций и клиента LLM, ошибки |
| `tests/fakes.py` | FakeLLMClient с очередью ответов и MemoryTrace с событиями в памяти |
| `tests/fixtures/contracts/` | Полная синтетическая статья, claim и промежуточные результаты |
| `tests/conftest.py` | Загрузка fixtures и официальных схем для тестов |
| `tests/test_contracts.py` | Проверки схем, связей между примерами и сигнатур |
| `tests/test_fakes.py` | Проверки fake-клиента, ошибок и изоляции данных |
| `schemas/` | Пять неизменённых схем преподавателя |
| `docs/project.pdf` | Задание курса |
| `docs/IJEPA_PREPARATION.md` | Полный текст I-JEPA, воспроизведение подготовки и список сверки с PDF |
| `docs/INTEGRATION.md` | Сборка агента, запуск и подключение части Гоши |
| `docs/REVIEW_RETRIEVAL_PR1.md` | Результаты ревью PR Реналя и внесённые исправления |
| `docs/PROJECT_STATE.md` | Состояние этапов и точка продолжения |
| `docs/template_source.json` | Версия официального шаблона и хеши его файлов |
| `docs/TEMPLATE_README.md` | Исходный README преподавателя |
| `config/defaults.json` | top_k=8, один дополнительный поиск, модель ещё не выбрана |

Официальные синтетические примеры сохранены в `data/examples/`. В `data/submission/` собраны 18 утверждений, исходная ручная разметка, независимые проверки и согласованные итоговые метки трёх участников. Итоговые модельные результаты ещё предстоит получить. Для получения локального `154.json` используй [инструкцию подготовки](docs/IJEPA_PREPARATION.md).

## Как начать свою часть

Общая основа находится в `main`. Каждый работает в своей ветке. Ветка Андрея `feature/self-check` создана вместе с репозиторием, остальные можно создать от `main`.

| Участник | Ветка | С чего начать |
|---|---|---|
| Реналь | `feature/retrieval` | `paper_loader.py`, `claim_analysis.py`, `retrieval.py` |
| Гоша | `feature/llm-verification` | `llm_client.py`, `baseline.py`, `verification.py` |
| Андрей | `feature/self-check` | `self_check.py`, `validation.py`, скрипты проверки |

Начните с `AGENTS.md`, раздела 3.4, и файлов своей части. Сохраняйте согласованные сигнатуры. Сборка в `agent.py` и `run.py` уже доступна в `main`. Подключение модельных компонентов описано в `docs/INTEGRATION.md`.

Коммиты делаем от своего имени. Перед первым коммитом проверьте `git config user.name` и `git config user.email`. Почта должна быть привязана к вашему GitHub. Настройки автора задаются локально в вашей копии репозитория, чужое имя из примера копировать не нужно.

Агенту можно дать такой запрос, подставив своё имя:

> Я Реналь. Прочитай AGENTS.md и docs/PROJECT_STATE.md, посмотри существующий код. Начни мою часть из раздела 3.4. Общие типы и тестовые примеры уже готовы. Сохраняй интерфейсы и добавь тесты для своей реализации. Модули остальных участников пока не трогай. Коммиты делай с моими настройками автора в Git. В конце запиши, что готово и что осталось.

## Как пользоваться тестовым клиентом

В своих pytest-тестах используйте готовые `fixture_data` и `official_schema`:

```python
from tests.fakes import FakeLLMClient, MemoryTrace

def test_client_example(fixture_data, official_schema):
    client = FakeLLMClient([fixture_data("prediction")])
    trace = MemoryTrace(instance_id="SYNTH_C01")

    result = client.complete_json(
        [{"role": "user", "content": "Synthetic test"}],
        schema=official_schema("prediction"),
        call_id="verify:0",
        trace=trace,
    )

    assert result["predicted_eids"] == ["b003"]
    assert client.call_count == 1
    assert trace.events[0]["status"] == "ok"
```

Когда напишете `verify_claim` или `self_check`, передавайте этот client и trace в свою функцию. Клиент выдаёт подготовленные ответы по очереди. Для проверки ошибок можно передать `ModelError` или строку со сломанным JSON. Если ответы закончились, клиент сообщит об этом.

У self_check_accept.json черновиком является prediction.json. У self_check.json черновиком является draft.json. Для запроса дополнительного поиска используйте retrieval_partial.json вместе с self_check_retrieve.json.

Тестовый клиент проверяет структуру ответа по переданной схеме. Проверки существования bid, принадлежности статье и допустимости действия self-check реализуются отдельно в соответствующих модулях.

## Что остаётся согласовать

Нужно подтвердить распределение работы, выбрать модель и бюджет, определить контрольную статью и поделить интеграцию, метрики и проверку устойчивости. Андрей берёт I-JEPA, Софья согласовала её под ID 154. Утверждения из статей и ручную разметку каждый подготовит отдельно.

Основа проекта взята из [шаблона преподавателя](https://github.com/mcpushka/project-repo). Его версия и хеши файлов сохранены в `docs/template_source.json`.

## Оценка результатов

`python scripts/score.py --gold data/submission/final_annotations.jsonl --pred data/submission/agent_raw.jsonl` считает метрики по согласованной разметке. Для baseline укажи `llm_raw.jsonl`. Отдельная контрольная оценка, человеческие исправления и правила расчёта описаны в [docs/SCORING.md](docs/SCORING.md).
