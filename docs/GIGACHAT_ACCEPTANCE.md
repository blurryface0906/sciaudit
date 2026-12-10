# Приёмка GigaChat перед PR

Конфигурация `config/gigachat_evidence_dev.json` предназначена для синтетических development-прогонов. Фиксация общей экспериментальной версии ожидает ревью Андрея.

## Офлайн-проверки

Все функции в таблице находятся в `tests/test_gigachat_client.py`. Ветви модели проверяются с подменой HTTP, с реальным разбором ответа, проверкой схемы и оркестрацией.

| Критерий | Тестовая функция | Проверка |
|---|---|---|
| Accept | `test_dynamic_schemas_follow_retrieval_and_merge` | После повторной verification self-check возвращает неизменный draft, итог совпадает с ним. |
| Revise | `test_dynamic_self_check_revision_reaches_final_prediction` | Self-check заменяет ссылку на другой допустимый ID. Исправление возвращается агентом и записывается в final trace. |
| Retrieve | `test_dynamic_schemas_follow_retrieval_and_merge` | Второй поиск частично пересекается с первым. Merge удаляет дубликат, а повторные verification и self-check получают полный enum объединённого контекста. |
| Empty evidence | `test_empty_evidence_respects_verification_context` | Пустые ссылки проходят при непустых и пустых кандидатах. Пустой контекст отклоняет непустые ссылки. |
| Invalid evidence | `test_verification_rejects_id_outside_context_without_repair` | Отклоняются несуществующий `c003` и существующий в статье `b005`, отсутствующий среди кандидатов. |
| No gold leakage | `test_dynamic_schema_ignores_human_annotations` | Enum и instance_id для baseline, verification и self-check совпадают с их контекстом при исходном, изменённом, отсутствующем и недоступном содержимом `manual.jsonl`, `final_annotations.jsonl` и `reviews.jsonl`. Любая попытка открыть эти файлы через файловый интерфейс проекта останавливает тест. |
| Длинный контекст | `test_baseline_schema_includes_all_mixed_format_ids` | Запрос baseline содержит все 303 ID, включая `p0004-b003`, `appendix:table-A` и 300 служебных записей. Trace сохраняет тот же enum. |
| Реалистичность fixtures | `test_acceptance_fixtures_have_intended_retrieval_contexts` | Штатный BM25 находит блоки для численной сверки, не находит совпадений в пустом сценарии и поднимает пропущенную таблицу по `ZEPHYRLEDGER`. |

Полный набор `python -m pytest -q`: 343 passed. Сеть в тестах заблокирована.

## Наблюдавшиеся реальные результаты

Оператор ранее запустил оба метода на `SYNTH_C01` с динамической схемой. В обоих манифестах зафиксированы `development`, `completed=1`, `failed=0`. API вернул `GigaChat-2-Max:2.0.30.01`, в trace сохранены enum и usage.

| Метод | Run ID | Результат |
|---|---|---|
| Baseline | `20261210T154008Z-c7772dd33b` | `warranted`, `b003`. |
| Agent | `20261210T154012Z-2dde11676b` | Verification вернул `warranted`, `b003`. Self-check выбрал `accept` и сохранил результат. |

### Пять acceptance-сценариев

Оба метода завершили 5 записей без технических ошибок. Все вызовы вернули `GigaChat-2-Max:2.0.30.01`.

| Метод | Run ID | Вызовы LLM | Токены API, сумма `total_tokens` | Время LLM, сумма `duration_ms` |
|---|---|---:|---:|---:|
| Baseline | `20261210T154658Z-c1d2cc4a15` | 5 | 13 998 | 19,34 с |
| Agent | `20261210T154720Z-14daa51ae9` | 12 | 9 081 | 32,58 с |

Self-check выбрал `accept` пять раз и `retrieve` один раз. В REVISE verification сразу вернул `contradicted`, и self-check принял ответ. Ветвь `revise` подтверждена офлайн с подменой HTTP.

В RETRIEVE baseline вернул `contradicted` со ссылкой на `p0004-b003`. Агент вернул `insufficient` без ссылок. Self-check запросил поиск с фактически отправленным запросом `A`. Все четыре результата второго поиска уже были среди исходных восьми кандидатов. После объединения измерение осталось вне контекста агента. Сырые результаты сохранены.

### Отдельный длинный контекст

Оба прогона на `SYNTH_GIGA_LONG_C01` завершились с `completed=1`, `failed=0` и вернули `warranted`, `p0004-b003`. Во всех вызовах API вернул `GigaChat-2-Max:2.0.30.01`.

| Метод | Run ID | Блоки / размер их текста в каждом вызове | Вызовы LLM | Токены API вход / выход / всего | Сумма времени LLM | Время прогона |
|---|---|---|---:|---|---:|---:|
| Baseline | `20261210T155050Z-73bef883c6` | 303 блока, 144 100 символов, 144 101 байт UTF-8 | 1 | 27 590 / 113 / 27 703 | 5,11 с | 5,18 с |
| Agent | `20261210T155055Z-017cd37777` | 8 кандидатов, 3 385 символов, 3 386 байт UTF-8 в каждом вызове | 2 | 3 233 / 233 / 3 466 | 9,76 с | 9,96 с |

В логе baseline enum содержит все 303 ID. У агента verification занял 2,52 с (1 170 входных и 113 выходных токенов), self-check с действием `accept` — 7,24 с (2 063 входных и 120 выходных токенов). Размер текста измерен по полям `text` блоков в фактически отправленном сообщении. Токены приведены по данным API, без пересчёта `precached_prompt_tokens`.

Отдельный длинный вход хранится локально в `outputs/gigachat_long_gpbfeLVg/inputs.jsonl`. Репозиторный WIDE в наборе ниже также содержит 303 блока, но использует более короткий текст.

## Воспроизведение

[Входной JSONL](../tests/fixtures/gigachat_acceptance/inputs.jsonl) содержит пять вымышленных случаев:

| Суффикс instance_id | Что даёт повод проверить сценарий |
|---|---|
| `NORMAL_C01` | Таблица прямо подтверждает заявленное значение. |
| `REVISE_C01` | Резюме приводит 96% без условия, таблица указывает 81% при 45 °C. Если verification уже учтёт условие, `accept` уместен. |
| `RETRIEVE_C01` | Первый поиск находит описание и целевое значение. Один из блоков ссылается на `ZEPHYRLEDGER`, поиск по этому имени находит измерение. |
| `EMPTY_C01` | Статья не касается утверждения, первый поиск возвращает ноль кандидатов. |
| `WIDE_C01` | Среди 303 блоков есть таблица с измерением. Baseline проверяет передачу полного enum, agent использует кандидатов поиска. |

Запустите из корня репозитория в Bash с экспортированным `GIGACHAT_CREDENTIALS` и при необходимости с `GIGACHAT_CA_BUNDLE`.

```bash
run_dir="$(mktemp -d outputs/gigachat_acceptance_XXXXXXXX)" || exit 1
fixture=tests/fixtures/gigachat_acceptance/inputs.jsonl
config=config/gigachat_evidence_dev.json

python run.py --method baseline --stage development \
  --config "$config" --input "$fixture" --output "$run_dir/baseline.jsonl"
python run.py --method agent --stage development \
  --config "$config" --input "$fixture" --output "$run_dir/agent.jsonl"
```

Для короткого прогона подставьте `tests/fixtures/contracts/inputs.jsonl` вместо `fixture`. Для отдельного длинного прогона подставьте локальный вход выше, если он доступен. Каждый набор запускайте в новом каталоге outputs.

Запишите реально наблюдавшиеся действия по `instance_id` из `details.result.action` событий `self_check`. Для `retrieve` проверьте второй `retrieval`, `evidence_merge` и схемы последующих вызовов. Для длинного baseline проверьте 303 ID в trace. Действия модели и время могут различаться между запусками. Допустимый ID может ссылаться на нерелевантный блок, поэтому научную корректность ссылок проверяют отдельно.
