# Session 2026-12-02-S01-docling-comparison

- UTC start/end: 2026-12-02 12:43 UTC / 13:00 UTC
- Stage: S01
- Operator / agent tool: Реналь / Codex
- Branch / base SHA / final SHA: `feature/retrieval` / `9f558b5de8cae233190d427d0a30175a6c0e75db` / коммит не создавался.
- Status: IN_PROGRESS

## Goal and scope

Выбрать способ подготовки Paper по фактическому сравнению Docling и двух режимов LiteParse. Основной пример — [VILA](https://aclanthology.org/2022.tacl-1.22/), 17 страниц, с прицельной проверкой PDF-страниц 6, 8 и 9. Дополнительный пример — [Table-Text Alignment](https://aclanthology.org/2025.findings-emnlp.135/), девять страниц, включая вложенные примеры таблиц и две соседние таблицы на странице 4. Оба PDF взяты из ACL Anthology вне корпуса SciAudit. Claims и ручные метки корпуса не читались.

## Changes and rationale

Экспериментальные скрипты, пакеты, модели и выходы размещены в `/tmp/sciaudit-docling.kWGv81`. Предыдущее окружение LiteParse использовано для чтения артефактов и замеров без записи в него. Штатное окружение SciAudit использовано для существующих тестов и валидации. Изменения в Git ограничены журналом и сводными документами.

## Commands and observed results

Хост: Ubuntu 24.04.4 LTS под WSL2 x86_64, Intel Core i7-12650H с 16 логическими CPU, Python 3.12.3, 11 GiB доступной системе RAM. Установка в отдельный venv: Docling и docling-slim 2.156.0, docling-core 2.109.0, docling-parse 7.28.0, docling-ibm-models 4.0.5, torch 2.15.0+cpu, torchvision 0.29.2+cpu, transformers 5.25.0. `pip check` не обнаружил нарушенных зависимостей. Venv занимал 1,8 GiB, директория моделей 669 MiB, включая дополнительные варианты, скачанные официальной утилитой. `nvidia-smi` вернул код 255 с сообщением NVML об ограничении доступа со стороны ОС. CUDA не проверялась, эксперимент выполнен на CPU.

Требования Docling по PyPI: Python ≥ 3.10 и < 4.0. Linux CPU поддерживается через CPU-сборку PyTorch, WSL2 подтверждён экспериментом. В стандартном PDF-пайплайне доступны Heron для разметки, TableFormer с быстрым и точным режимами, OCR через отдельные движки, а также JSON, Markdown и другие форматы. Проверена конфигурация для PDF с текстовым слоем. Код Docling под MIT, Heron под Apache-2.0, карточка скачанного пакета TableFormer указывает CDLA-Permissive-2.0. Для моделей действуют их собственные лицензии. [Установка и OCR](https://docling-project.github.io/docling/getting_started/installation/) · [PyPI](https://pypi.org/project/docling/2.156.0/) · [Docling](https://github.com/docling-project/docling) · [Heron](https://huggingface.co/docling-project/docling-layout-heron) · [TableFormer](https://huggingface.co/docling-project/docling-models).

```bash
EXP=$(mktemp -d /tmp/sciaudit-docling.XXXXXX)
cd "$EXP"
python -m venv venv
venv/bin/python -m pip --disable-pip-version-check install --no-cache-dir 'docling==2.156.0' --extra-index-url https://download.pytorch.org/whl/cpu
venv/bin/python -m pip check
venv/bin/python -m pip freeze > freeze.txt
export HF_HOME="$EXP/hf" HF_HUB_DISABLE_IMPLICIT_TOKEN=1
venv/bin/docling-tools models download layout tableformer --output-dir "$EXP/models"
curl -4 -fsSL --connect-timeout 12 --max-time 35 https://aclanthology.org/2025.findings-emnlp.135.pdf -o table-text.pdf
pdftotext -layout table-text.pdf table-text-reference.txt
export XDG_CACHE_HOME="$EXP/cache" DOCLING_ARTIFACTS_PATH="$EXP/models"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4
/usr/bin/time -f 'real=%e rss_kib=%M' venv/bin/python run_docling.py "$LP/vila.pdf" vila-docling.json
/usr/bin/time -f 'real=%e rss_kib=%M' venv/bin/python run_docling.py "$LP/vila.pdf" vila-repeat-docling.json
/usr/bin/time -f 'real=%e rss_kib=%M' venv/bin/python run_docling.py table-text.pdf table-text-docling.json
cmp vila-docling.json vila-repeat-docling.json
```

В командах `LP` указывает на `/tmp/sciaudit-liteparse.XfvGTQ`. Первый запрос второго PDF завершился по таймауту curl (код 28). Повтор включал IPv4 и запасной путь в ACL Anthology, PDF получен. Загрузки выполнялись с сетевым разрешением. Конвертация выполнена с офлайн-флагами и отключёнными удалёнными сервисами.

Существенная часть `run_docling.py`:

```python
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
from docling.document_converter import DocumentConverter, PdfFormatOption

options = PdfPipelineOptions(
    do_ocr=False, enable_remote_services=False, do_table_structure=True,
    accelerator_options=AcceleratorOptions(num_threads=4, device=AcceleratorDevice.CPU),
)
options.table_structure_options.mode = TableFormerMode.ACCURATE
options.table_structure_options.do_cell_matching = True
converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
result = converter.convert(source)
data = result.document.export_to_dict()
# Сериализация через json.dumps(data, ensure_ascii=False, indent=2).
```

Для измерений LiteParse 2.21.5 и OCRia-nano-1 1.0.0 запускались той же командой на обоих PDF, вывод писался в новый каталог. Для режима без OCR переменная `LITEPARSE_MODEL_DIR` указывала на пустой `no-models`, использовался флаг `--no-ocr`. Для OCRia использован прежний каталог моделей и `--ocr-backend ocria-nano`. Общие параметры: `--num-workers 4 --format json --extract-blocks --keep-headers-footers`. В каждом случае измерено полное время отдельного процесса, включая старт и запись JSON, и максимальный RSS GNU time. Новый VILA JSON с OCRia совпал с предыдущей сессией побайтно. Прогон без OCR использовал те же флаги сохранения колонтитулов, что и OCRia, поэтому отдельные метки блоков отличаются от прежнего прогона без OCR.

## Artifacts and runs

PDF SHA-256: VILA `eae24ff9465f7a524b9c8d336666374c291c7aa2e15dd47ad10aefb83232ac9c`, Table-Text Alignment `d32d10124c35218190e148387fa87b85f1c7544b5fd522e4677d216603a843db`. Heron скачан с ревизии `8f39ad3c0b4c58e9c2d2c84a38465abf757272d8`, SHA-256 весов `00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c`. TableFormer из `v2.3.0` (`fc0f2d45e2218ea24bce5045f58a389aed16dc23`), SHA-256 точных весов `2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9`. Артефакты и полный freeze сохранены только во временном каталоге.

Для сверки полноты использован Poppler 24.02.0 (`pdftotext -layout`). По каждой странице сравнивались мультимножества токенов после NFKC, casefold и выделения `\w+`. Для LiteParse считалось поле страницы `text`. Для Docling обходились body и furniture по ссылкам, учитывались текстовые интервалы provenance и текст ячеек. Эта диагностика не измеряет порядок, правильность ячеек и полноту формул, а у разных форматов представления разные причины расхождений. Для структуры проведена отдельная проверка нескольких страниц по PDF.

| PDF | Парсер | Совпало токенов Poppler / всего | Токенов в выходе | Время | Пиковый RSS |
|---|---|---:|---:|---:|---:|
| VILA | LiteParse без OCR | 11 889 / 12 023 (98,89%) | 12 144 | 0,18 с | 50 044 KiB |
| VILA | LiteParse + OCRia | 11 892 / 12 023 (98,91%) | 13 725 | 3,27 с | 1 395 800 KiB |
| VILA | Docling | 11 562 / 12 023 (96,17%) | 11 797 | 42,17 с | 2 145 744 KiB |
| Table-Text Alignment | LiteParse без OCR | 5 606 / 5 614 (99,86%) | 5 610 | 0,30 с | 41 376 KiB |
| Table-Text Alignment | LiteParse + OCRia | 5 606 / 5 614 (99,86%) | 5 610 | 0,87 с | 302 712 KiB |
| Table-Text Alignment | Docling | 5 352 / 5 614 (95,33%) | 5 485 | 19,01 с | 1 922 152 KiB |

Docling завершил все конвертации со статусом success и пустым списком ошибок. Повтор VILA в новом процессе занял 45,64 с, RSS 2 206 032 KiB. JSON побайтно совпал, SHA-256 `b445f05b828a43a13079bba6d2a0e83feb55ec2fd177c388fd3e5844a2bfac45`. Это наблюдение для данной машины и фиксированных версий. LiteParse с OCRia также воспроизвёл прежний VILA JSON. Второй PDF прогонялся один раз на режим. Число обнаруженных объектов не является оценкой точности: примеры в приложении тоже могут содержать таблицы.

### Порядок, разделы и сноски VILA

- На PDF 8 Docling завершает основной текст левой колонки до продолжения основного текста справа. LiteParse с OCRia переносит фрагмент правой колонки между блоками перед `5.3 Metrics`. Docling сохранил `6 Results` и `6.1` отдельными заголовками, LiteParse с OCRia разорвал номера и названия на пары блоков, а LiteParse без OCR объединил заголовки. На PDF 6 у Docling первый абзац оказался перед расположенной выше таблицей, поэтому его порядок тоже требует проверки.
- На VILA Docling выдал 13 элементов `caption` и 25 `footnote` при обходе дерева. На PDF 8 и 9 подписи основных таблиц сохранились как `caption`, но таблицы 2 и 3 имели пустые ссылки `captions`. Связь есть у 5 из 10 табличных объектов VILA. LiteParse с OCRia нашёл текст 14 подписей по префиксу, все как `paragraph`. Без OCR подписи проверенных страниц также были абзацами.
- Сноски таблицы 2 на PDF 8 в Docling выделены в отдельные элементы, а маркер 2 в ячейке склеен с `83.77(5.75)`. Аналогичное склеивание с `28.07(0.37)` осталось у Docling и OCRia. В Docling часть формул представлена пустыми текстовыми элементами с координатами. Точность полного извлечения формул отдельно не измерялась.

### Структура таблиц

| Участок | LiteParse без OCR | LiteParse + OCRia | Docling |
|---|---|---|---|
| VILA, PDF 6, таблица 1 | Сохранил отдельные строки дисциплины и способа аннотации, но поменял их местами и пропустил отдельную первую строку в сетке | Склеил три подписи строк в первом столбце, длины строк неодинаковы | Склеил до пяти подписей в одной ячейке, часть данных разнесена по ошибочным строкам. Расхождение с PDF требует ручного восстановления |
| VILA, PDF 8–9, таблицы 2–3 | Названия моделей вынесены из сетки. Для таблицы 3 один табличный блок на странице | Названия моделей в сетке, неоднородная ширина шапки. На PDF 9 дополнительно две ложные таблицы внутри Figure 4 | Сетки 6×7 и 6×8, три шапки с `col_span=2` в каждой. Сохранил стрелки в названии метрик. PDF 9: одна основная таблица, Figure 4 сохранён как picture. Значение `52.56(0.25)` осталось под `Inference Time (ms)` |
| Table-Text Alignment, PDF 4 | Две таблицы отдельно, но в широкой таблице записи нескольких строк свёрнуты в одну ячейку | Две соседние таблицы слиты в одну, ширина рядов меняется | Две отдельные таблицы 9×7 и 5×4, у первой два объединённых заголовка по три колонки, подписи привязаны к обеим |
| Table-Text Alignment, PDF 5 | Основные строки распознаны, объединённые заголовки не выделены как spans | Основная таблица распознана, групповые строки имеют другую ширину | Сетка 11×7, обе групповые строки имеют `col_span=5` |

На PDF 8 второй статьи Docling тоже склеил строки вложенного примера. Приведённые примеры описывают проверенные участки двух PDF. Полная разметка таблиц, измерение точности по ячейкам и проверка OCR Docling на сканах в этой сессии не проводились.

### JSON и официальная схема

Docling экспортировал DoclingDocument 1.12.0. Содержимое хранится в `texts`, `tables`, `pictures`, а порядок задаётся деревом `body` со ссылками. Есть `furniture` с колонтитулами. Провенанс содержит физический `page_no`, `bbox`, `coord_origin`, `charspan`. Для таблицы на PDF 8 наблюдались координаты `BOTTOMLEFT`, размеры страницы доступны в `pages`. В экспорте VILA печатный номер 383 присутствовал как footer, отдельного поля метки страницы не наблюдалось. LiteParse возвращает и физический номер, и `page_label`, а также bbox в координатах viewport. При сопоставлении сохранять исходную систему координат. Docling предоставляет для ячейки интервалы индексов строк/столбцов, spans, текст, флаги заголовков и bbox.

Валидация Draft 2020-12 дала четыре ошибки для сырого JSON. Временная проекция 13 блоков PDF 8 в `heading`, `text`, `table` и `caption` прошла официальную схему и проверку уникальности bid. Это проверка представимости формата. Порядок и полнота статьи проверяются отдельно. Команды контроля: `python compare.py vila`, `python compare.py table-text`, `python schema_smoke.py vila-docling.json <repo>/schemas/paper.schema.json`, существующий suite `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q` (103 passed in 0.26s), `git diff --check` (код 0).

## Decisions and assumptions

Выбрать Docling как основной парсер PDF с текстовым слоем, CPU, Heron + TableFormer Accurate, cell matching включён. Структура на проверенных PDF 8–9 VILA и PDF 4–5 второй статьи важнее выигрыша скорости LiteParse. У Docling остаются пропуски текста и ошибки таблиц, поэтому на подозрительных цифровых страницах сравнивать LiteParse без OCR и оригинал PDF. Для страниц без пригодного текстового слоя использовать LiteParse + OCRia как доступный проверенный OCR-маршрут, с обязательной проверкой чисел. В этом сравнении OCR Docling и GPU не проверены.

### Предлагаемый scripts/prepare_papers.py

1. **Среда и CLI.** Опциональное отдельное окружение подготовки с версией Docling 2.156.0 и зафиксированными CPU-зависимостями и ревизиями моделей, плюс имеющийся `jsonschema`. LiteParse 2.21.5 и OCRia 1.0.0 доступны как отдельная CLI для проверки; Poppler пригоден для независимого текстового слоя. Предлагаемый первый вызов: `python scripts/prepare_papers.py inspect --pdf INPUT --metadata META.json --artifacts-dir ARTIFACTS --docling-model-dir MODELS --threads 4`. Проверка отдельных страниц: `prepare_papers.py inspect --parser liteparse --pages 6,8-9 --ocr off ...` или `--ocr ocria-nano` для сканов. Режим `export --review REVIEW.json --output data/papers/ID.json` проверяет целостность просмотренных артефактов и экспортирует только принятую статью. Частичный parse допустим в inspect; export требует учёта всех физических страниц.
2. **Извлечение и отображение.** Локально получить DoclingDocument JSON, обходить ссылки дерева `body` в порядке документа. Сопоставлять подтверждённые заголовки и подписи с `heading` и `caption`, таблицы с `table`, основной текст с `text`; существенные сноски, формулы с текстом и прочие фрагменты с `other`. Использовать provenance для разрезания многостраничных элементов по исходным интервалам. Проверять, что в структуру попал существенный текст из текстового слоя. Для таблиц сериализовать порядок строк, многоуровневые заголовки с указанием span, единицы, пустые ячейки, исходные числовые строки и примечания. Не подставлять недостающие числа. Отдельно проверять формулы и подписи без ссылок в дереве.
3. **Стабильные ссылки.** После принятия порядка и покрытия всех страниц присвоить `p0008-b001` по физической странице и порядковому номеру принятого блока. Использовать обязательные `paper_id`, `title`, `blocks` и допустимые поля `source`. `page` — физический номер, `section` — подтверждённый заголовок, `label` — подтверждённая подпись или номер. Координаты остаются вне официального Paper. После фиксации версии сохранять bid в форматных вариантах. Для нового разбиения создавать явную карту миграции, запрещать тихую перезапись принятого артефакта.
4. **Манифест подготовки.** Сохранить URI, версию и SHA-256 исходника, права доступа, физические и печатные страницы, версии пакетов и файлов моделей, параметры (OCR, TableFormer, потоки), время, статусы и хеши выходов. Для каждого принятого блока хранить связи `bid` с исходным элементом, страницей, координатами и системой координат. Отдельно сохранить замечания проверки, какие страницы отправлялись в резервный разбор, источники ручных правок и идентификатор проверяющего. Любое существенное расхождение требует записи решения человека.
5. **Ручной контроль.** Сопоставить все страницы с оригиналом и сверить начало/конец колонок, разделы, подписи, многоуровневые заголовки таблиц, связи чисел с единицами и сносками. Флаги пропущенных страниц, пустых формул, конфликтующих сеток и пересечений таблицы с рисунком открывают запрос на просмотр. Резервный вывод показывается рядом с основным и PDF. Человек утверждает исправленный черновик, автоматически сливать результаты не требуется. После проверки применить официальную схему и проверку уникальных bid, зафиксировать выходной хеш до разметки.

## Remaining issues / human actions

Следующий шаг — реализовать отдельно согласованный адаптер и процедуру проверки, затем подготовить выбранные статьи. Проверить OCR на дополнительном скане, чтобы оценить переносимость результатов на другие гарнитуры и источники. Для сравнения контрольные статьи и проектные метки не использовать. S01 остаётся IN_PROGRESS.

## Handoff

Повторить измерения по закреплённым весам и закрепить конфигурацию подготовки до выпуска Paper. Два PDF, выводы, профили времени и временные скрипты находятся в каталоге эксперимента. Коммит и push не выполнялись.
