"""Rebuild the frozen I-JEPA FORMAT copy from the locally prepared article."""
import hashlib
import json
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA = '77356088580985513cef0670ff4c8b2df44013d7fdea4532a9d37f314b6f5be5'
TARGET_SHA = '7b98a5456c387772991c20ccc6be0d30ed883a2780a3bd26a7fd322a65ca98cf'


def main():
    source = ROOT/'data/papers/154.json'
    target = ROOT/'data/robustness/papers/154_linewrap.json'
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA:
        raise ValueError('I-JEPA source differs from the frozen experiment')
    paper = json.loads(data)
    for block in paper['blocks']:
        if block['kind'] == 'text':
            block['text'] = textwrap.fill(block['text'], width=88, break_long_words=False, break_on_hyphens=False)
    result = (json.dumps(paper, ensure_ascii=False, indent=2)+'\n').encode('utf-8')
    if hashlib.sha256(result).hexdigest() != TARGET_SHA:
        raise ValueError('Rebuilt FORMAT copy differs from the frozen experiment')
    if target.exists():
        if target.read_bytes() != result:
            raise ValueError('Existing FORMAT file differs, refusing to overwrite')
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result)
    print('I-JEPA FORMAT copy matches the frozen SHA-256.')


if __name__ == '__main__':
    main()
