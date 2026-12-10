# SciAudit v2. Дополнение robustness-h4

Общая версия уже зафиксирована Андреем. `sciaudit-code-v2` указывает на `49ef159d7e5df1f32f06b358902c9bca88a5cbfd`, `sciaudit-eval-v2` — на `adf9ae359ba242666bbff69da781f144ab578d8d`. Источник общих параметров — `config/experiment.json` на eval-теге. Итоговый конфиг Андрея побайтно совпадает с проверенным конфигом GigaChat, SHA-256 `1b1ceb46b073325cba0d29f56c66f20a680033f6ea512d74236bcad975a9c1b4`.

В eval-теге robustness JSONL пусты. Набор `robustness-h4-v1` фиксируется отдельным коммитом данных поверх общей версии. Для воспроизведения указывайте полный SHA коммита, содержащего [SHA256.json](../data/robustness/SHA256.json), и eval SHA. Коммит данных можно взять из PR после его публикации либо из main после слияния, если содержимое соответствует тем же хешам. Существующие теги остаются на своих коммитах.

## Набор и подтверждения

16 вариантов из восьми исходных claims, по одному PARA и FORMAT на исходную запись. PARA меняет `instance_id` и `claim.text`; FORMAT меняет `instance_id` и `article_path`. Проверены порядок и ID блоков, метаданные, таблицы и сохранность токенов в блоках с изменёнными переносами.

| Участник | Статья | Исходные claims для baseline и agent | Варианты для robustness agent | H4 |
|---|---|---:|---:|---|
| Андрей | 154 | 6 | 6 | Реналь подтвердил PARA для C01, C03 и C06 и общую FORMAT-копию. |
| Гоша | 157 | 6 | 6 | Сохранены шесть подтверждений Андрея для C02, C05 и C06 из исходного манифеста. |
| Реналь | 2611_34935 | 6 | 4 | Андрей подтвердил PARA и FORMAT для C02 и C05. |

Оригинал и FORMAT-копия I-JEPA остаются локальными. Передача полного текста возможна только согласованным командой способом. Их хеши фиксируются в манифесте общего эксперимента и манифесте robustness соответственно. Метки людей и исходные ответы остаются вне входа агента.

## Воспроизведение robustness

Запустите из checkout с подготовленным набором после его коммита. Укажите полный SHA коммита данных и свой `paper_id`. Для 154 оба локальных файла должны быть доступны в текущем checkout. Проверьте право передачи материалов провайдеру. Используйте настроенный GigaChat и абсолютный путь к CA, если он необходим.

Код и конфигурация используются из чистого worktree `sciaudit-eval-v2`. Варианты и статьи размещаются в отдельном корне для `--repo-root`. Файл `provenance.json` связывает хеш конкретного поднабора с версией данных и eval SHA.

```bash
dataset_commit=FULL_DATASET_COMMIT_SHA
paper_id=2611_34935  # Андрей: 154; Гоша: 157; Реналь: 2611_34935
repo="$(pwd -P)"
out="$(mktemp -d "$repo/outputs/robustness-h4-${paper_id}-XXXXXXXX")" || exit 1
git worktree add --detach "$out/eval" refs/tags/sciaudit-eval-v2 || exit 1
cd "$out/eval" || exit 1
test -z "$(git status --porcelain)" || exit 1

python - "$repo" "$dataset_commit" "$paper_id" "$out" <<'PY' || exit 1
import hashlib, json, re, subprocess, sys
from pathlib import Path
from src.validation import index_records, read_jsonl, validate_file

repo, commit, pid, out = sys.argv[1:]
repo, out = Path(repo), Path(out)

def require(condition, label):
    if not condition:
        raise SystemExit(f"Robustness provenance mismatch: {label}")

def blob(relative):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{commit}:{relative}"])

def sha(data):
    return hashlib.sha256(data).hexdigest()

def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as file:
        file.write(data)

require(re.fullmatch(r"[a-f0-9]{40}", commit) is not None, "full dataset SHA")
pins = json.loads(blob("data/robustness/SHA256.json"))
exp = json.loads(Path("config/experiment.json").read_text())
head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
require(pins["eval_ref"] == exp["run_ref"] and head == pins["eval_commit"], "eval commit")
require(sha(Path(exp["run_config"]).read_bytes()) == exp["config_sha256"], "config")
require({p.name: sha(p.read_bytes()) for p in Path("config/prompts").glob("*.txt")}
        == exp["prompts_sha256"], "prompts")
overlay = out / "run-data"
family = {}
for path, digest in pins["sha256"].items():
    if path == "data/robustness/papers/154_linewrap.json":
        if pid != "154":
            continue
        data = (repo / path).read_bytes()
    else:
        data = blob(path)
    require(sha(data) == digest, path)
    family[path] = data
variants_path = "data/robustness/inputs.jsonl"
manifest_path = "data/robustness/manifest.jsonl"
store(out / "h4_manifest.jsonl", family[manifest_path])
manifest = index_records(read_jsonl(out / "h4_manifest.jsonl"), label="H4", key="variant_instance_id")
all_rows = family[variants_path].splitlines(keepends=True)
all_ids = [json.loads(row)["instance_id"] for row in all_rows]
require(len(all_ids) == 16 and len(set(all_ids)) == 16 and set(all_ids) == manifest.keys()
        and all(row["semantic_equivalence_checked"] is True and row["checked_by"]
                for row in manifest.values()), "16 confirmed variant IDs")
rows = [line for line in all_rows if json.loads(line)["paper_id"] == pid]
expected = {"154": 6, "157": 6, "2611_34935": 4}[pid]
require(len(rows) == expected, "participant variant count")

original = f"data/papers/{pid}.json"
source = (repo / original).read_bytes() if pid == "154" else Path(original).read_bytes()
require(sha(source) == exp["data_versions"][pid]["paper_sha256"], original)
store(overlay / original, source)
formatted = f"data/robustness/papers/{pid}_linewrap.json"
store(overlay / formatted, family[formatted])
selected = overlay / variants_path
store(selected, b"".join(rows))
require(validate_file("input", selected, repo_root=overlay) == expected, "validated inputs")
store(out / "provenance.json", (json.dumps({
    "dataset_version": pins["dataset_version"], "dataset_commit": commit, "eval_commit": head,
    "paper_id": pid, "expected_count": expected, "input_sha256": sha(selected.read_bytes()),
    "manifest_sha256": pins["sha256"][manifest_path], "config_sha256": exp["config_sha256"],
}, ensure_ascii=False, indent=2) + "\n").encode())
PY

python run.py --method agent --stage final --repo-root "$out/run-data" \
  --config "$PWD/config/gigachat_final.json" --input data/robustness/inputs.jsonl \
  --output "$out/robustness_agent.jsonl" --log-dir "$out/robustness-agent-logs"

python scripts/validate.py --kind prediction --repo-root "$out/run-data" \
  --path "$out/robustness_agent.jsonl" --inputs data/robustness/inputs.jsonl
```

Сверьте `code_commit`, `dirty_tree=false`, SHA входа и конфига с `provenance.json`, хеши статей и промптов с заморозками, `completed` с числом вариантов участника и `failed=0`. Сверьте множество ID результата с поднабором и фактическую версию во всех `llm`-событиях. При смене версии приостановите оставшиеся прогоны и согласуйте общую версию по политике eval-тега. Успешные исходные agent-предсказания переиспользуются при совпадении кода, конфига, модели, промптов и входов. Итоговое покрытие robustness — 16 уникальных вариантов, сопоставленных с восемью оригиналами.

## Коммит и PR

Выполните из worktree ветки `feature/robustness-h4`:

```bash
git add -- .gitignore data/robustness/SHA256.json data/robustness/inputs.jsonl \
  data/robustness/manifest.jsonl data/robustness/papers/157_linewrap.json \
  data/robustness/papers/2611_34935_linewrap.json \
  docs/EXPERIMENT_V2.md docs/DECISIONS.md docs/PROJECT_STATE.md
git diff --cached --check
git diff --cached --stat
git commit -m "Импортировать подтверждённый robustness-набор H4"
git push -u origin feature/robustness-h4
gh pr create --base main --head feature/robustness-h4 \
  --title "Импорт подтверждённого robustness-набора H4" \
  --body "16 подтверждённых вариантов, отдельно закреплённые SHA-256 данных и инструкция запуска с неизменным sciaudit-eval-v2. Обе копии I-JEPA остаются локальными."
```
