# Готовность разметки I-JEPA к прогонам

Дата: 06.12.2026. Оператор: Андрей. Инструмент: Codex. Ветка: feature/self-check. Исходный commit: d32a01baf3f09e669dede07efb89d963b7efbea2. Этапы S01 и S02 остаются IN_PROGRESS.

По просьбе Андрея проверены форматы и оставшиеся шаги подготовки. Научное содержание ручных меток не оценивалось и не менялось. Код, промпты и входные данные не изменены. Модельные вызовы не выполнялись.

Проверки завершились с exit code 0:

- python scripts/validate.py --kind paper --path data/papers/154.json: 1 paper.
- python scripts/validate.py --kind input --path data/submission/inputs.jsonl: 6 inputs.
- python scripts/validate.py --kind annotation --path data/submission/manual.jsonl --inputs data/submission/inputs.jsonl: 6 annotations.

SHA-256 154.json совпадает с зафиксированным при импорте: 77356088580985513cef0670ff4c8b2df44013d7fdea4532a9d37f314b6f5be5. Все шесть manual имеют annotator_id=andrey, reviewer_id=null, review_status=draft. human_pdf_review_complete=false. Reviews, final и оба raw пусты. Полные тесты повторно не запускались, программных изменений нет.

До итоговых прогонов остаются подтверждение человеком качества извлечения, независимая проверка шести claims и фиксация состава данных, dev/holdout split и конфигурации. По нашему AGENTS.md независимая проверка входит в H1 до основного запуска. В задании она описана также как часть итогового согласования. Исходный manual сохраняется, согласованные ответы записываются отдельно. Статус draft исходного manual не нужно автоматически заменять на agreed.

Следующий шаг: Андрей сверяет PDF и локальную страницу 154.review.html, другой участник независимо проверяет claims, затем сравнивает своё решение с manual. Реальные результаты проверки записываются в reviews.jsonl, итоговые решения в final_annotations.jsonl. После запуска Андрей проверяет raw и заполняет corrected с фактическим временем. До получения результатов людей записи проверки не создавать. Разметку не передавать модели и не использовать для настройки holdout.
