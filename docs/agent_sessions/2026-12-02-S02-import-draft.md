# Импорт ручной разметки I-JEPA

Оператор: Андрей. Инструмент: Codex. Ветка: feature/self-check. Исходный commit: 5b4f13d3d48d413639f2b1f2107e764874322910. Этапы S01 и S02 остаются IN_PROGRESS.

По просьбе Андрея перенесены три файла из C:/Users/amust/Downloads в data/submission. Перед переносом все три целевых файла были пустыми. После переноса проверено побайтное совпадение с оригиналами. Содержательная разметка не редактировалась и повторно моделью не оценивалась.

В inputs.jsonl и manual.jsonl по шесть записей, 154_C01–154_C06. В manual сохранены method=manual, review_status=draft, reviewer_id=null и changes_from_raw=[]. Время работы сохранено из пользовательских записей, независимо не измерялось. В paper_sources.jsonl одна запись для статьи 154.

## Проверки

- `python scripts/validate.py --kind input --path data/submission/inputs.jsonl`: exit code 0, Validated 6 input record(s).
- `python scripts/validate.py --kind annotation --path data/submission/manual.jsonl --inputs data/submission/inputs.jsonl`: exit code 0, Validated 6 annotation record(s).
- `python -m pytest -q`: exit code 0, 126 passed in 9.31s.
- Загрузчик src/paper_loader.py из origin/feature/retrieval загружен отдельно из временного каталога вместе с его схемой. Он принял локальный data/papers/154.json, 217 блоков. Объект совпадает с исходным JSON, текст и bid не менялись.

SHA-256 импортированных файлов:

| Файл | SHA-256 |
|---|---|
| inputs.jsonl | 9054d0457364825606a4678de1059a925512585318af58325b33c2ecf865dd33 |
| manual.jsonl | e80a51f2182f2a8fdc6c782f5bcae5e4899dfd722c24ad764330faa07f88c024 |
| paper_sources.jsonl | 5cfd86a58a5e93a33c399e9d67d43e4de02c28c9dc3c0cf6919b93d8477ce608 |

Версия текста 154.json: SHA-256 77356088580985513cef0670ff4c8b2df44013d7fdea4532a9d37f314b6f5be5. Оригинал и полные производные остаются локальными, в Git сохраняется скрипт воспроизведения, подготовленный в предыдущей сессии.

## PR Реналя и продолжение

Проверены сведения о [PR #1](https://github.com/blurryface0906/sciaudit/pull/1). Состояние open, база main, ветка feature/retrieval, head dacd58c675442bb52e5f08396bafd55afcd0769c. Прочитаны инструкция docs/PAPER_PREPARATION.md и загрузчик, просмотрен список изменений. Полное ревью PR и его 129 тестов в этой сессии не выполнялись. Общие contracts.py и requirements.txt не изменены относительно main.

При интеграции сохранить обе библиографические записи в paper_sources.jsonl и объединить изменения docs/PROJECT_STATE.md и docs/DECISIONS.md. Различные форматы bid допустимы схемой. Уже размеченную I-JEPA повторно не разбивать.

Следующие действия: назначить независимых проверяющих, закончить человеческую проверку данных, определить контрольную статью, модель и бюджет. Отдельно выполнить ревью PR Реналя и интеграцию с self-check, затем подключить клиент и verification Гоши. Проверять интеграцию на синтетических данных, ручную разметку не передавать в runtime.

Полный check_submission пока не предназначен подтверждать готовность: отсутствуют модельные ответы, исправления, reviews, final и наборы остальных участников. Начальная manual сохраняется при дальнейшем согласовании меток.
