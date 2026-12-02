# Session 2026-12-02-S01-prepare-papers

- UTC start/end: 2026-12-02 13:04–13:12 UTC
- Stage: S01
- Operator / agent tool: Реналь / Codex
- Branch / base SHA / final SHA: `feature/retrieval` / `9f558b5de8cae233190d427d0a30175a6c0e75db` / коммит не создавался.
- Status: IN_PROGRESS

## Goal and scope

Реализовать локальную подготовку полного текста статей после выбора парсеров. Для smoke-test использован внешний PDF VILA из предыдущей сессии, для положительных сценариев экспорта использованы синтетические данные. Holdout, claims, разметка и результаты моделей не использовались.

## Changes and rationale

- `scripts/prepare_papers.py`: inspect с Docling CPU по умолчанию, выборочные прогоны LiteParse, сохранение исходных результатов, проекция страниц и таблиц, Markdown, предупреждения и проверяемый манифест. Export применяет утверждённые правки, проверяет покрытие и хеши, назначает bid и публикует валидированный Paper рядом с его манифестом.
- `requirements-paper-preparation.txt`: версии подготовки из проверенного окружения. Общий requirements не менялся.
- `tests/test_prepare_papers.py`: синтетические тесты проекции, таблиц, ручного ревью, целостности артефактов, покрытия, стабильности bid, загрузчика и ошибок CLI.
- `docs/PAPER_PREPARATION.md`: установка, модели и лицензии, CLI, формат ручного ревью, повторная валидация и фиксация bid.
- `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`: состояние S01 и принятый порядок выпуска.

## Commands and observed results

- `git status --short --branch`, `git log -5 --oneline`, `git diff --stat`: подтверждены ветка и базовый коммит, в начале были изменения документации от предыдущих двух сессий.
- `/tmp/sciaudit-docling.kWGv81/venv/bin/python -m pip --disable-pip-version-check install --dry-run --no-index --no-cache-dir -r requirements-paper-preparation.txt`: код 0, все зависимости уже присутствовали в изолированном окружении.
- Docling CLI подготовки, переменные `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4`. Первый inspect 42,82 с, итоговый 42,90 с на WSL2/Python 3.12.3. Обработаны все 17 страниц VILA, 240 черновых блоков, 17 предупреждений исходного прогона. `cmp` подтвердил побайтовое совпадение сырого JSON с первым прогоном и с предыдущим экспериментом.
- LiteParse 2.21.5 без OCR на страницах 6,8–9, код 0, три разобранные страницы. LiteParse с OCRia-nano-1 1.0.0 на странице 8, код 0, одна разобранная страница. В обоих случаях физические страницы за пределами выборки отмечены `not_requested`.
- Export VILA с `review.template.json`: код 1 с сообщением о необходимом подтверждении, Paper и выпускной манифест не созданы. Утверждение реального содержания осталось за участником команды.
- `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q`: 121 passed in 0.58s. Положительные synthetic inspect → review → export включают сохранение знаков и единиц, два побайтно одинаковых выпуска в разные пути и повторное чтение `load_paper`.
- `git diff --check`: код 0. Для новых файлов `git diff --no-index --check /dev/null <new_file>` без диагностик пробелов (код 1 из-за наличия различий).

## Artifacts and runs

Выводы smoke-test находятся в `/tmp/sciaudit-prepare.4F9ZBQ`. Сырой JSON итогового Docling-прогона имеет SHA-256 `b445f05b828a43a13079bba6d2a0e83feb55ec2fd177c388fd3e5844a2bfac45`. Код подготовки и документация в рабочем дереве. Идентификатор запуска экспериментов с claims не создавался.

## Decisions and assumptions

Инструмент использует один выбранный парсер на inspect. Поправки хранят причины и источник, выпускаются после проверки хешей вместе с постраничным статусом. Пустая или недоступная страница требует явной записи. Схема Paper и контракт задают непустой строковый bid, поэтому форма `p0008-b001` совместима. Геометрия, табличная сетка и происхождение остаются в манифесте. Публикация через временные файлы и hard link рассчитана на файловую систему с поддержкой жёстких ссылок. Проверено на локальном Linux/WSL2.

## Remaining issues / human actions

Реальные статьи и полнота их извлечения ожидают человеческой проверки. Сканированный маршрут OCRia доступен, smoke-test CLI с OCRia в этой сессии выполнен на цифровой странице. Контрольные предупреждения эвристические. Они не подтверждают правильность чисел, строк, разделов или сносок. S01 остаётся IN_PROGRESS.

## Handoff

Прочитать `docs/PAPER_PREPARATION.md`. Подготовить согласованный PDF в изолированном окружении, сверить исходник, заполнить копию шаблона и выполнить export. Для воспроизведения smoke-test:

```bash
PY=/tmp/sciaudit-docling.kWGv81/venv/bin/python
MODELS=/tmp/sciaudit-docling.kWGv81/models
PDF=/tmp/sciaudit-liteparse.XfvGTQ/vila.pdf
OUT=$(mktemp -d /tmp/sciaudit-prepare.XXXXXX)
env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME="$OUT/hf" XDG_CACHE_HOME="$OUT/cache" OMP_NUM_THREADS=4 \
  /usr/bin/time -p "$PY" scripts/prepare_papers.py inspect --pdf "$PDF" --paper-id DEMO_VILA \
  --title VILA --docling-models "$MODELS" --output-dir "$OUT/vila"
python scripts/prepare_papers.py export --pdf "$PDF" --inspection "$OUT/vila" \
  --review "$OUT/vila/review.template.json" --output "$OUT/unsigned.json"
# Ожидается код 1 и отсутствие unsigned.json.
```

Коммит и push не выполнялись.
