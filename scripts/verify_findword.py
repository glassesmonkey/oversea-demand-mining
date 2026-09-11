#!/usr/bin/env python3
"""Fail-closed 找词 snapshot check: SIM「规模」>=3000 gate, SEM volume cannot admit."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

from research_io import read_jsonl
from source_keywords import inspect_findword_snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screen', type=Path, required=True)
    args = parser.parse_args(argv)
    screen = args.screen
    ledger_path = screen / 'keyword-ledger.jsonl'
    csv_path = screen / 'keep-for-serp.csv'
    if not ledger_path.is_file():
        print(json.dumps({'complete': False, 'errors': [f'missing {ledger_path}']}, ensure_ascii=False, indent=2))
        return 1
    ledger = read_jsonl(ledger_path)
    csv_text = csv_path.read_text(encoding='utf-8') if csv_path.is_file() else ''
    result = inspect_findword_snapshot(ledger, csv_text)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
