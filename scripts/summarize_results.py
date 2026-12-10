"""Recompute the final team tables from saved results, without model requests."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.score import load_records, score_files, summarize
from scripts.score_robustness import score_files as score_robustness
from scripts.check_submission import check_submission
from src.validation import validate_file


def build(root):
    data = root / 'data/submission'
    inputs, gold = data/'inputs.jsonl', data/'final_annotations.jsonl'
    for name, kind in [('manual', 'annotation'), ('reviews', 'review'), ('final_annotations', 'annotation')]:
        validate_file(kind, data/f'{name}.jsonl', repo_root=root, inputs_path=inputs)
    paths = {
        'baseline': (data/'llm_raw.jsonl', data/'llm_corrected.jsonl'),
        'agent_primary': (data/'agent_raw.jsonl', data/'agent_corrected.jsonl'),
        'agent_available': (root/'data/experiments/available/agent_raw.jsonl', root/'data/experiments/available/agent_corrected.jsonl'),
        'agent_retry': (root/'data/experiments/retry/agent_raw.jsonl', root/'data/experiments/retry/agent_corrected.jsonl'),
    }
    reports = {name: score_files(gold, raw, inputs_path=inputs, repo_root=root,
                               allow_missing=True, holdout_papers=['154'], corrected_path=corrected)
               for name, (raw, corrected) in paths.items()}
    gold_records = load_records(gold)
    retry_ids = set(gold_records) - set(load_records(paths['agent_primary'][0]))
    retry_predictions = load_records(paths['agent_retry'][0])
    assert set(retry_predictions) <= retry_ids
    retry_gold = {i:gold_records[i] for i in sorted(retry_ids)}
    reports['agent_retry']['overall'] = summarize(retry_gold, retry_predictions)
    reports['agent_retry']['complete'] = set(retry_predictions) == retry_ids
    reports['agent_retry']['scope'] = 'Seven claims missing after the primary run, one retry each.'
    items = load_records(inputs)
    for pid in reports['agent_retry']['by_paper']:
        ids = {i for i in retry_ids if items[i]['paper_id']==pid}
        reports['agent_retry']['by_paper'][pid] = summarize({i:retry_gold[i] for i in sorted(ids)}, {i:retry_predictions[i] for i in sorted(ids) if i in retry_predictions})
    reports['agent_retry']['holdout']['metrics'] = reports['agent_retry']['by_paper']['154']
    manual = load_records(data/'manual.jsonl')
    manual_predictions = {iid: {'verdict': r['verdict'], 'predicted_eids': r['supporting_eids']} for iid,r in manual.items()}
    reports['manual'] = {'overall': summarize(gold_records, manual_predictions),
                         'note': 'Descriptive agreement before adjudication. Final annotations partly derive from manual annotations.'}
    common = set(load_records(paths['baseline'][0])) & set(load_records(paths['agent_primary'][0]))
    paired = {'instance_ids': sorted(common)}
    for name in ['baseline', 'agent_primary']:
        predictions, corrected = (load_records(p) for p in paths[name])
        paired[name] = summarize({i:gold_records[i] for i in sorted(common)}, {i:predictions[i] for i in sorted(common)})
        paired[name]['human_minutes'] = sum(corrected[i]['human_minutes'] for i in sorted(common))
    reports['paired_primary'] = paired
    human = {}
    for name,(raw,corrected) in paths.items():
        a,b=load_records(raw),load_records(corrected)
        human[name] = {}
        for author in sorted({r['annotator_id'] for r in b.values()}):
            ids=[i for i,r in b.items() if r['annotator_id']==author]
            human[name][author] = {'count':len(ids), 'minutes':sum(b[i]['human_minutes'] for i in ids),
                'verdict_changes':sum(a[i]['verdict']!=b[i]['verdict'] for i in ids),
                'evidence_changes':sum(set(a[i]['predicted_eids'])!=set(b[i]['supporting_eids']) for i in ids)}
    reports['human_review'] = human
    robustness = root/'data/robustness'
    reports['robustness'] = score_robustness(inputs, robustness/'inputs.jsonl', robustness/'manifest.jsonl',
        data/'agent_raw.jsonl', robustness/'predictions.jsonl', gold, repo_root=root, allow_missing=True)
    index=json.loads((root/'logs/final/index.json').read_text(encoding='utf-8'))
    usage=defaultdict(lambda: {'model_attempts':0,'client_events':0,'reported_tokens':0,'llm_seconds':0,'completed':0,'failed':0})
    for run in index['runs']:
        values=usage[run['category']]
        values['completed']+=run['completed']
        values['failed']+=run['failed']
        for line in (root/run['path']/'events.jsonl').read_text(encoding='utf-8').splitlines():
            event=json.loads(line)
            if event['stage']!='llm': continue
            details=event['details']
            values['client_events']+=1
            if run['category']!='setup_baseline':
                values['model_attempts']+=details.get('attempts',1)
            values['reported_tokens']+=(details.get('usage') or {}).get('total_tokens',0) or 0
            values['llm_seconds']+=(event.get('duration_ms') or 0)/1000
    reports['run_usage']={'by_category':dict(usage),'note':'Reported tokens only. Failed calls may have unreported usage. Duration is summed LLM event time, not human review time or wall-clock project duration.'}
    reports['submission_check']={'errors':check_submission(data,repo_root=root),
        'note':'The strict completeness check reports documented missing primary agent outputs. It is not bypassed.'}
    reports['dataset']={'gold_labels':dict(Counter(r['verdict'] for r in gold_records.values())),
        'reviews_agreed':dict(Counter(str(r['agreed']) for r in load_records(data/'reviews.jsonl').values())),
        'final_status':dict(Counter(r['review_status'] for r in gold_records.values()))}
    return reports


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True,help='New directory for JSON tables')
    args=parser.parse_args()
    reports=build(ROOT)
    args.output_dir.mkdir(parents=True,exist_ok=False)
    for name,report in reports.items():
        (args.output_dir/f'{name}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(f'Saved {len(reports)} reports in {args.output_dir}. Documented missing outputs remain in submission_check.json.')


if __name__=='__main__':
    main()
