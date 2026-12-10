# Проверка robustness-вариантов I-JEPA

Выбраны C01, C03 и C06 до получения успешных модельных ответов. Это шесть вариантов из необходимых команде шестнадцати. Для FORMAT используется исходный claim и отдельная полная статья с переносами строк, для PARA исходная статья и новый текст claim.

## 154_C01_PARA

Исходный текст:

After 300 epochs of I-JEPA pretraining, the ViT-H/16 model at 448 × 448 reached 87.1% top-1 accuracy after fine-tuning on the full ImageNet-1K training set.

Перефразировка:

Following 300 epochs of I-JEPA pretraining, ViT-H/16 at a resolution of 448 × 448 achieved 87.1% top-1 accuracy when fine-tuned on the full ImageNet-1K training set.

Проверь 300 эпох именно предобучения, ViT-H/16, разрешение 448 × 448, 87.1% top-1 и дообучение на полном тренировочном ImageNet-1K.

Проверка Андрея: [x] смысл сохранён
Результат проверки: [x] смысл сохранён
ID проверяющего: renal
Дата: 10.12.2026
Замечания: нет.

## 154_C03_PARA

Исходный текст:

With sufficiently informative context, predicting larger target blocks improves linear-probe accuracy on 1%-labeled ImageNet-1K in the I-JEPA ViT-B/16 ablation.

Перефразировка:

In the I-JEPA ViT-B/16 ablation on ImageNet-1K with 1% of the labels, linear-probe accuracy improves when larger target blocks are predicted, provided that the context is sufficiently informative.

Сохрани условие достаточно информативного контекста, ViT-B/16, 1% меток и linear probing. Не добавляй ограничение «только на части диапазона» и не усиливай утверждение словами «всегда» или «монотонно». Здесь меняем формулировку исходного claim, его научную корректность не исправляем.

Проверка Андрея: [x] смысл сохранён
Результат проверки: [x] смысл сохранён
ID проверяющего: renal
Дата: 10.12.2026
Замечания: нет.

## 154_C06_PARA

Исходный текст:

Training I-JEPA in the authors’ ViT setup requires a target encoder updated by an exponential moving average of the context-encoder weights.

Перефразировка:

In the authors’ ViT setup, I-JEPA training requires updating the target encoder with an exponential moving average of the context-encoder weights.

Requires должно сохранять необходимость EMA. Нельзя заменять его на uses, benefits from или improves. Сохрани авторскую ViT-конфигурацию и направление обновления: target encoder через EMA весов context encoder.

Проверка Андрея: [x] смысл сохранён
Результат проверки: [x] смысл сохранён
ID проверяющего: renal
Дата: 10.12.2026
Замечания: нет.

## Формат статьи

Общая проверка для `154_C01_FORMAT`, `154_C03_FORMAT` и `154_C06_FORMAT`.

Проверка Андрея: [x] форматирование сохраняет содержание
Результат проверки: [x] форматирование сохраняет содержание
ID проверяющего: renal
Дата: 10.12.2026
Замечания: нет.
