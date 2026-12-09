"""Hand-calculated synthetic metrics, no model or real annotations."""
import json
from copy import deepcopy

import pytest

from scripts.score import main, score_files, summarize
from src.contracts import PipelineError


def gold(iid, verdict="warranted", bids=()):
    return dict(instance_id=iid, method="final", verdict=verdict, supporting_eids=list(bids),
                rationale="Synthetic annotation", annotator_id="author", reviewer_id="reviewer",
                changes_from_raw=[], review_status="agreed", human_minutes=1)


def prediction(iid, verdict="warranted", bids=()):
    return dict(instance_id=iid, verdict=verdict, predicted_eids=list(bids),
                confidence=0.8, issue_tags=[], rationale_short="Synthetic prediction")


def write_rows(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_hand_calculated_metrics():
    gs = [gold("a", bids=["x","y"]), gold("b"), gold("c","contradicted",["z"])]
    ps = [prediction("a",bids=["x","z"]), prediction("b","overclaimed",["x"]), prediction("c","contradicted")]
    result = summarize({g["instance_id"]: g for g in gs}, {p["instance_id"]: p for p in ps})
    assert result["verdict"]["accuracy"] == {"numerator":2,"denominator":3,"value":2/3}
    assert result["verdict"]["macro_f1"]["value"] == pytest.approx((2/3+0+1+0)/4)
    assert result["verdict"]["confusion_matrix"]["counts"]["warranted"]["overclaimed"] == 1
    evidence = result["evidence"]
    assert [evidence["micro"][k] for k in ["tp","fp","fn"]] == [1,2,2]
    assert evidence["micro"]["precision"]["value"] == pytest.approx(1/3)
    assert evidence["micro"]["recall"]["value"] == pytest.approx(1/3)
    assert evidence["macro"]["precision"]["value"] == .25
    assert evidence["macro"]["recall"]["value"] == .25
    assert evidence["macro"]["f1"]["value"] == pytest.approx(1/6)
    assert evidence["macro"]["precision"]["undefined_count"] == 1
    assert evidence["exact_match"]["numerator"] == 0


def test_empty_evidence_and_all_missing_are_distinct():
    g={"a":gold("a","insufficient")}
    both=summarize(g,{"a":prediction("a","insufficient")})
    assert both["evidence"]["micro"]["precision"]["value"] is None
    assert both["evidence"]["micro"]["f1"]["value"] is None
    assert both["evidence"]["exact_match"]["value"] == 1
    missing=summarize(g,{})
    assert missing["verdict"]["accuracy"]["value"] == 0
    assert missing["verdict"]["accuracy_on_returned"]["value"] is None
    assert missing["verdict"]["confusion_matrix"]["counts"]["insufficient"]["missing"] == 1
    assert missing["evidence"]["evaluated_records"] == 0
    assert missing["evidence"]["exact_match"]["value"] is None


def test_same_bid_in_different_claims_does_not_create_match():
    g={"a":gold("a",bids=["x"]), "b":gold("b",bids=["y"])}
    p={"a":prediction("a",bids=["y"]),"b":prediction("b",bids=["x"])}
    assert summarize(g,p)["evidence"]["micro"]["tp"] == 0


@pytest.fixture
def files(tmp_path, fixture_data):
    paper=fixture_data("paper")
    inputs=[]
    for pid in ["SYNTH_A","SYNTH_B"]:
        copy=deepcopy(paper); copy["paper_id"]=pid
        (tmp_path/f"{pid}.json").write_text(json.dumps(copy),encoding="utf-8")
        inputs.append(dict(instance_id=pid+"_C01",paper_id=pid,article_path=f"{pid}.json",claim={"text":"Synthetic claim"}))
    write_rows(tmp_path/'inputs.jsonl',inputs)
    gs=[gold(x['instance_id'],bids=['b003']) for x in inputs]
    ps=[prediction(x['instance_id'],bids=['b003']) for x in inputs]
    write_rows(tmp_path/'gold.jsonl',gs); write_rows(tmp_path/'pred.jsonl',ps)
    return tmp_path,gs,ps


def evaluate(root, **options):
    return score_files(root/'gold.jsonl',root/'pred.jsonl',inputs_path=root/'inputs.jsonl',repo_root=root,**options)


def test_paper_and_holdout_split_and_order(files):
    root,g,p=files
    p[1]['verdict']='overclaimed'; write_rows(root/'pred.jsonl',list(reversed(p)))
    before=deepcopy((g,p))
    r=evaluate(root,holdout_papers=['SYNTH_B'])
    assert r['overall']['verdict']['accuracy']['value']==.5
    assert r['by_paper']['SYNTH_A']['verdict']['accuracy']['value']==1
    assert r['holdout']['metrics']['verdict']['accuracy']['value']==0
    assert (g,p)==before
    with pytest.raises(PipelineError): evaluate(root,holdout_papers=['UNKNOWN'])


@pytest.mark.parametrize('case',['draft','manual','same_reviewer','duplicate_gold','duplicate_pred','unknown_bid','unknown_id','missing_gold','bad_json','duplicate_key','nan'])
def test_reject_invalid_data(files,case):
    root,g,p=files
    if case=='draft': g[0]['review_status']='draft'
    if case=='manual': g[0]['method']='manual'
    if case=='same_reviewer': g[0]['reviewer_id']='author'
    if case=='duplicate_gold': g.append(g[0])
    if case=='duplicate_pred': p.append(p[0])
    if case=='unknown_bid': p[0]['predicted_eids']=['not-a-block']
    if case=='unknown_id': p[0]['instance_id']='UNKNOWN'
    if case=='missing_gold': g.pop()
    write_rows(root/'gold.jsonl',g); write_rows(root/'pred.jsonl',p)
    if case=='bad_json': (root/'pred.jsonl').write_text('{bad}')
    if case=='duplicate_key': (root/'pred.jsonl').write_text('{"instance_id":"a","instance_id":"b"}')
    if case=='nan': p[0]['confidence']=float('nan'); write_rows(root/'pred.jsonl',p)
    with pytest.raises(PipelineError): evaluate(root)


def test_partial_report_cli_and_output_preservation(files,capsys):
    root,g,p=files; write_rows(root/'pred.jsonl',p[:1])
    args=['--repo-root',str(root),'--gold','gold.jsonl','--pred','pred.jsonl']
    assert main(args)==1
    assert main(args+['--allow-missing','--output','metrics.json'])==2
    report=json.loads((root/'metrics.json').read_text())
    assert report['complete'] is False
    assert report['overall']['verdict']['accuracy']['value']==.5
    assert report['overall']['evidence']['excluded_missing']==1
    saved=(root/'metrics.json').read_bytes()
    assert main(args+['--allow-missing','--output','metrics.json'])==1
    assert (root/'metrics.json').read_bytes()==saved
    (root/'pred.jsonl').write_bytes(b'')
    assert main(args+['--allow-missing'])==2
    report=json.loads(capsys.readouterr().out)
    assert report['overall']['coverage']['numerator']==0


def test_corrections_and_time(files):
    root,g,p=files
    corrected=deepcopy(g)
    for c in corrected: c['method']='agent_corrected'
    corrected[0].update(verdict='overclaimed',human_minutes=3,changes_from_raw=['verdict'])
    corrected[1].update(supporting_eids=['b001'],human_minutes=5,changes_from_raw=['evidence'])
    write_rows(root/'corrected.jsonl',corrected)
    r=evaluate(root,corrected_path=root/'corrected.jsonl')['human_corrections']
    assert r['verdict_changed']==r['evidence_changed']==1
    assert r['human_minutes_total']==8 and r['human_minutes_mean']==4
    assert r['listed_changes']==2
    corrected.pop(); write_rows(root/'corrected.jsonl',corrected)
    with pytest.raises(PipelineError): evaluate(root,corrected_path=root/'corrected.jsonl')


def test_success_cli_stdout(files,capsys):
    root,_,_=files
    assert main(['--repo-root',str(root),'--gold','gold.jsonl','--pred','pred.jsonl'])==0
    assert json.loads(capsys.readouterr().out)['complete'] is True
