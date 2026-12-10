#!/usr/bin/env python3
"""Executable verification for the east/west one-window calibration workflow.

Runs entirely against the real CLI as separate processes (so every call is a
fresh process and SQLite persistence/restart semantics are exercised), plus a
few in-process helpers for canonical image digests.

Sections
  0. Headline: fixtures/sweep-first.jsonl then sweep-return.jsonl imported as
     two uploads into ONE window, under the adopted "reserve the single write
     for the dual-head complete image" strategy, with prepare + retry readback.
  1. Same physical sampling set imported under different upload orders,
     duplicate shipment numbers (incl. identical retransmission under new
     shipment ids) and per-slot split widths; compare readiness scope and
     device readback. Plus a conflicting-evidence negative case.
  2. A genuinely correct preparation order: real window switch + process
     restarts, unwritten old-prep rejection, consumed-prep original-receipt
     retry, same-id/content pinning, and the current window's write opportunity.
  3. The alternative early-east strategy in an isolated state directory, to
     prove the one-write-per-window trade-off and faithful device readback.

Usage:
    python3 scripts/verify_workflow.py [--workdir DIR] [--verbose]

Exits 0 only when every check passes.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
FIXTURES = ROOT / 'fixtures'
LAYOUT = FIXTURES / 'survey.json'
FIRST = FIXTURES / 'sweep-first.jsonl'
RETURN = FIXTURES / 'sweep-return.jsonl'

sys.path.insert(0, str(SRC))
from gainbench.image.service import build, export  # noqa: E402
from gainbench.layout.service import from_file  # noqa: E402

SPEC = from_file(LAYOUT)
CANON_PAYLOAD, CANON_PROFILE = build(SPEC, {'east': 12, 'west': 24})
CANON_DIGEST = CANON_PROFILE.digest
FACTORY_PAYLOAD, FACTORY_PROFILE = build(SPEC, SPEC.factory_image())
FACTORY_DIGEST = FACTORY_PROFILE.digest

EXPECTED_SCOPE = [
    {'head': 'east', 'status': 'ready', 'gain': 12, 'missing': [], 'addresses': 2,
     'totals': {'numerator': 48, 'denominator': 4, 'live': 2}, 'conflicts': 0},
    {'head': 'west', 'status': 'ready', 'gain': 24, 'missing': [], 'addresses': 2,
     'totals': {'numerator': 96, 'denominator': 4, 'live': 2}, 'conflicts': 0},
]


class Runner:
    def __init__(self, workdir, verbose=False):
        self.workdir = Path(workdir)
        self.verbose = verbose
        self.checks = []
        self.env = dict(os.environ)
        self.env['PYTHONPATH'] = str(SRC) + os.pathsep + self.env.get('PYTHONPATH', '')
        self.env['PYTHONIOENCODING'] = 'utf-8'

    def check(self, label, condition, detail=''):
        self.checks.append((label, bool(condition), detail))
        mark = 'PASS' if condition else 'FAIL'
        print(f'  [{mark}] {label}' + (f' -- {detail}' if detail and not condition else ''))
        if not condition:
            print(f'         detail: {detail}')

    def cli(self, state, *args, expect_rc=0):
        command = [sys.executable, '-m', 'gainbench', '--layout', str(LAYOUT),
                   '--state', str(state), *[str(a) for a in args]]
        if self.verbose:
            print('    $', ' '.join(command[1:]))
        proc = subprocess.run(command, cwd=ROOT, env=self.env, text=True,
                              capture_output=True, timeout=120)
        doc = None
        if proc.stdout.strip():
            try:
                doc = json.loads(proc.stdout.strip().splitlines()[-1])
            except json.JSONDecodeError:
                doc = None
        err = proc.stderr.strip()
        if proc.returncode != expect_rc:
            raise AssertionError(
                f'command rc={proc.returncode} expected {expect_rc}: '
                f'{" ".join(str(a) for a in args)}\nstdout={proc.stdout}\nstderr={err}'
            )
        if expect_rc == 2 and doc is None and err:
            try:
                doc = json.loads(err.splitlines()[-1])
            except json.JSONDecodeError:
                doc = {'error': err}
        return proc.returncode, doc, err

    def write_jsonl(self, path, records):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('w', encoding='utf-8') as handle:
            for record in records:
                handle.write(json.dumps(record, separators=(',', ':'), ensure_ascii=False) + '\n')
        return path


def load_records(path):
    records = []
    with Path(path).open(encoding='utf-8') as handle:
        for line in handle:
            if line.strip():
                records.append(json.loads(line))
    return records


def scope_of(readiness):
    scope = []
    for head in readiness['report']['heads']:
        scope.append({
            'head': head['head'],
            'status': head['status'],
            'gain': head['gain'],
            'missing': head['missing'],
            'addresses': head['addresses'],
            'totals': head['totals'],
            'conflicts': len(head['conflicts']),
        })
    return scope


def section(title):
    print(f'\n=== {title} ===')


def headline(run, base):
    section('0. Headline east-first maintenance — strategy reserve-dual-write')
    state = base / 'headline' / 'state'
    run.cli(state, 'provision', 'maint-east')
    run.cli(state, 'load', FIRST)

    _rc, early, _err = run.cli(state, 'readiness')
    west = next(h for h in early['report']['heads'] if h['head'] == 'west')
    east = next(h for h in early['report']['heads'] if h['head'] == 'east')
    run.check('after sweep-first: east ready at gain 12', east['status'] == 'ready' and east['gain'] == 12,
             json.dumps(east, ensure_ascii=False))
    run.check('after sweep-first: west not arrived (missing part 1, no valid slot)',
              west['status'] == 'missing-fragments' and west['missing'] == [1] and west['addresses'] == 1,
              json.dumps(west, ensure_ascii=False))
    run.check('readiness delivery state is incomplete', early['delivery']['state'] == 'incomplete',
              early['delivery']['state'])
    early_opt = early['options']['early_ready_heads']
    run.check('early-east option would keep west at factory gain 3',
              early_opt['available'] and early_opt['gains'] == {'east': 12, 'west': 3},
              json.dumps(early_opt))
    run.check('complete reserve option unavailable while west late',
              early['options']['reserve_complete']['available'] is False)
    device = run.cli(state, 'device')[1]
    run.check('device untouched before the reserved write (factory image, rev 0)',
              device['revision'] == 0 and device['spent'] is False
              and device['gains'] == {'east': 2, 'west': 3}
              and device['image_digest'] == FACTORY_DIGEST, json.dumps(device))

    run.cli(state, 'load', RETURN)
    _rc, ready, _err = run.cli(state, 'readiness')
    run.check('after sweep-return: both heads ready', ready['ready'] is True,
              json.dumps(scope_of(ready)))
    candidate = ready['options']['reserve_complete']
    run.check('complete calibration candidate is east=12 west=24 with canonical digest',
              candidate['available'] and candidate['gains'] == {'east': 12, 'west': 24}
              and candidate['digest'] == CANON_DIGEST, json.dumps(candidate))
    run.check('readiness reports ready-not-delivered before activation',
              ready['delivery']['state'] == 'ready-not-delivered'
              and ready['delivery']['device_matches_candidate'] is False)

    prep = run.cli(state, 'prepare', '--label', 'dual-east-west', '--id', 'sweep-dual-01',
                   '--out', base / 'headline' / 'dual.img')[1]
    p = prep['preparation']
    run.check('preparation pinned to window maint-east and baseline revision 0',
              p['prep_id'] == 'sweep-dual-01' and p['window'] == 'maint-east'
              and p['base_revision'] == 0 and p['status'] == 'prepared'
              and p['digest'] == CANON_DIGEST and p['scope'] == 'complete', json.dumps(p))

    act = run.cli(state, 'activate', '--prep', 'sweep-dual-01')[1]
    receipt = act['receipt']
    expected_receipt = {'revision': 1, 'window': 'maint-east', 'digest': CANON_DIGEST,
                        'label': 'dual-east-west'}
    run.check('first prep activation writes revision 1 and returns the dual receipt',
              act['replayed'] is False and receipt == expected_receipt, json.dumps(act))
    run.check('device readback adopts the complete dual image',
              act['device']['revision'] == 1 and act['device']['spent'] is True
              and act['device']['window'] == 'maint-east'
              and act['device']['gains'] == {'east': 12, 'west': 24}
              and act['device']['image_digest'] == CANON_DIGEST, json.dumps(act['device']))

    retry = run.cli(state, 'activate', '--prep', 'sweep-dual-01')[1]
    run.check('script retry of consumed prep returns the original receipt (replayed)',
              retry['replayed'] is True and retry['receipt'] == expected_receipt, json.dumps(retry))
    writes = run.cli(state, 'history')[1]['writes']
    run.check('exactly one device write exists after retry', len(writes) == 1
              and writes[0] == expected_receipt, json.dumps(writes))
    _rc, delivered, _err = run.cli(state, 'readiness')
    run.check('readiness now reads delivered from device readback',
              delivered['delivery']['state'] == 'delivered'
              and delivered['delivery']['device_matches_candidate'] is True,
              delivered['delivery']['state'])
    ledger = run.cli(state, 'windows')[1]
    win = ledger['windows'][0]
    run.check('window ledger records the single write in maint-east',
              ledger['current_revision'] == 1 and len(ledger['windows']) == 1
              and win['window'] == 'maint-east' and win['open'] is True
              and win['write'] == expected_receipt, json.dumps(ledger))

    return {
        'state_dir': str(state),
        'strategy': 'reserve-dual-write',
        'window': 'maint-east',
        'imports': [str(FIRST), str(RETURN)],
        'delivered_receipt': expected_receipt,
        'device_readback': run.cli(state, 'device')[1],
        'writes': writes,
    }


def parity_variants(run, base):
    section('1. Ingestion-order / duplicate-shipment / split-width parity')
    canonical = load_records(FIRST) + load_records(RETURN)
    baseline_scope = None
    variant_results = {}

    def ingest_two_files(state, vdir):
        run.cli(state, 'load', FIRST)
        run.cli(state, 'load', RETURN)

    def ingest_reordered(state, vdir):
        order = [3, 0, 2, 1]  # west-1, east-0, west-0, east-1
        run.write_jsonl(vdir / 'reordered.jsonl', [canonical[i] for i in order])
        run.cli(state, 'load', vdir / 'reordered.jsonl')

    def ingest_duplicates(state, vdir):
        # First round: the canonical two-file sweep.
        run.cli(state, 'load', FIRST)
        run.cli(state, 'load', RETURN)
        # Second round: identical files carry the same shipment numbers and
        # must be recognised as repeats (whole-batch idempotency).
        first_repeat = run.cli(state, 'load', FIRST)[1]
        return_repeat = run.cli(state, 'load', RETURN)[1]
        run.check('second import of sweep-first reuses 3 shipment ids',
                  first_repeat['repeated'] == 3 and first_repeat['inserted'] == 0,
                  json.dumps(first_repeat))
        run.check('second import of sweep-return reuses 1 shipment id',
                  return_repeat['repeated'] == 1 and return_repeat['inserted'] == 0,
                  json.dumps(return_repeat))
        resends = []
        for record in canonical:
            resent = dict(record)
            resent['shipment'] = record['shipment'] + '-resend'
            resends.append(resent)
        run.write_jsonl(vdir / 'resend-new-shipments.jsonl', resends)
        summary = run.cli(state, 'load', vdir / 'resend-new-shipments.jsonl')[1]
        run.check('identical evidence retransmitted under 4 new shipment ids is inserted',
                  summary['inserted'] == 4 and summary['repeated'] == 0, json.dumps(summary))
        # Import the same resend file again: those shipment ids are now repeated.
        again = run.cli(state, 'load', vdir / 'resend-new-shipments.jsonl')[1]
        run.check('resend file repeat is idempotent by shipment', again['repeated'] == 4,
                  json.dumps(again))

    def make_split_records():
        split = []
        for record in canonical:
            for slot in record['slots']:
                split.append({
                    'head': record['head'],
                    'generation': record['generation'],
                    'part': record['part'],
                    'shipment': f"split-{record['shipment']}-i{slot[0]}",
                    'slots': [slot],
                })
        return split

    def ingest_split(width):
        def ingest(state, vdir):
            split = make_split_records()
            chunks = [split[i:i + width] for i in range(0, len(split), width)]
            for index, chunk in enumerate(chunks):
                path = run.write_jsonl(vdir / f'split-w{width}-chunk{index}.jsonl', chunk)
                run.cli(state, 'load', path)
        return ingest

    variants = [
        ('two-files', ingest_two_files),
        ('reordered', ingest_reordered),
        ('duplicate-shipments', ingest_duplicates),
        ('split-chunk-1', ingest_split(1)),
        ('split-chunk-2', ingest_split(2)),
        ('split-chunk-4', ingest_split(4)),
    ]

    for name, ingest in variants:
        vdir = base / 'parity' / name
        state = vdir / 'state'
        run.cli(state, 'provision', 'parity')
        ingest(state, vdir)
        readiness = run.cli(state, 'readiness')[1]
        scope = scope_of(readiness)
        if baseline_scope is None:
            baseline_scope = scope
        run.check(f'[{name}] readiness scope matches canonical read-once result',
                  scope == EXPECTED_SCOPE, json.dumps(scope, ensure_ascii=False))
        run.check(f'[{name}] readiness equals two-files baseline scope', scope == baseline_scope,
                  f'{scope} != {baseline_scope}')
        image_path = vdir / 'candidate.img'
        assembled = run.cli(state, 'assemble', image_path)[1]
        run.check(f'[{name}] assembled gains east=12 west=24 and canonical digest',
                  assembled['gains'] == {'east': 12, 'west': 24}
                  and assembled['digest'] == CANON_DIGEST, json.dumps(assembled))
        receipt = run.cli(state, 'activate', image_path, '--expected-revision', '0',
                          '--label', 'parity')[1]
        device = run.cli(state, 'device')[1]
        run.check(f'[{name}] device readback digest/gains match canonical image',
                  receipt['revision'] == 1 and device['image_digest'] == CANON_DIGEST
                  and device['gains'] == {'east': 12, 'west': 24}, json.dumps(device))
        variant_results[name] = {'scope': scope, 'digest': device['image_digest'],
                                 'gains': device['gains']}

    # Conflict negative case.
    cdir = base / 'conflict'
    cstate = cdir / 'state'
    run.cli(cstate, 'provision', 'conflict-window')
    run.cli(cstate, 'load', FIRST)
    run.cli(cstate, 'load', RETURN)
    conflict_record = {'head': 'east', 'generation': 'field-7', 'part': 0,
                       'shipment': 'conflict-east-0', 'slots': [[0, 10, 1, 1]]}
    run.write_jsonl(cdir / 'conflict.jsonl', [conflict_record])
    run.cli(cstate, 'load', cdir / 'conflict.jsonl')
    readiness = run.cli(cstate, 'readiness')[1]
    east = next(h for h in readiness['report']['heads'] if h['head'] == 'east')
    west = next(h for h in readiness['report']['heads'] if h['head'] == 'west')
    conflict = east['conflicts'][0] if east['conflicts'] else {}
    evidence_shipments = {tuple(item['shipments']) for item in conflict.get('evidence', [])}
    run.check('conflicting east evidence -> east status conflict with queryable trail',
              east['status'] == 'conflict' and len(east['conflicts']) == 1
              and conflict.get('address') == 'east:0:0'
              and evidence_shipments == {('east-0',), ('conflict-east-0',)},
              json.dumps(east['conflicts'], ensure_ascii=False))
    run.check('conflict does not taint the other head (west still ready 24)',
              west['status'] == 'ready' and west['gain'] == 24, json.dumps(west))
    rc, doc, err = run.cli(cstate, 'assemble', cdir / 'blocked.img', expect_rc=2)
    run.check('assemble refuses a conflicted probe and keeps the reason',
              rc == 2 and 'conflicting evidence' in err, err)
    rc, doc, err = run.cli(cstate, 'prepare', '--label', 'must-not-run', expect_rc=2)
    run.check('prepare refuses a conflicted calibration', rc == 2 and 'conflicting evidence' in err, err)
    device = run.cli(cstate, 'device')[1]
    writes = run.cli(cstate, 'history')[1]['writes']
    run.check('conflicted state never wrote the device',
              device['revision'] == 0 and device['gains'] == {'east': 2, 'west': 3}
              and writes == [], json.dumps({'device': device, 'writes': writes}))
    return variant_results


def lifecycle(run, base):
    section('2. Preparation orders: window switch, process restart, retry semantics')
    state = base / 'lifecycle' / 'state'
    run.cli(state, 'provision', 'maint-a')
    run.cli(state, 'load', FIRST)
    run.cli(state, 'load', RETURN)

    p1 = run.cli(state, 'prepare', '--label', 'dual-easy', '--id', 'correct-dual')[1]['preparation']
    run.check('correct prep issued at maint-a / revision 0',
              p1['window'] == 'maint-a' and p1['base_revision'] == 0 and p1['digest'] == CANON_DIGEST)
    act1 = run.cli(state, 'activate', '--prep', 'correct-dual')[1]
    r1 = act1['receipt']
    run.check('correct prep activated once: receipt revision 1 in maint-a',
              act1['replayed'] is False and r1 == {'revision': 1, 'window': 'maint-a',
                                                   'digest': CANON_DIGEST, 'label': 'dual-easy'},
              json.dumps(act1))

    retry = run.cli(state, 'activate', '--prep', 'correct-dual')[1]
    run.check('same-process-script retry replays original receipt',
              retry['replayed'] is True and retry['receipt'] == r1)
    run.check('retry did not add a write', len(run.cli(state, 'history')[1]['writes']) == 1)

    old = run.cli(state, 'prepare', '--label', 'old-pending-label', '--id', 'old-pending')[1]['preparation']
    run.check('unwritten old prep is bound to the post-write baseline revision 1',
              old['prep_id'] == 'old-pending' and old['window'] == 'maint-a'
              and old['base_revision'] == 1 and old['status'] == 'prepared', json.dumps(old))

    factory_path = base / 'lifecycle' / 'factory.img'
    export(factory_path, FACTORY_PAYLOAD, SPEC)
    rc, doc, err = run.cli(state, 'activate', str(factory_path), '--prep', 'correct-dual', expect_rc=2)
    run.check('same prep id with inconsistent image content is rejected on activate',
              rc == 2 and 'content mismatch' in err and FACTORY_DIGEST in err, err)
    rc, doc, err = run.cli(state, 'prepare', '--label', 'changed', '--id', 'correct-dual',
                          '--image', factory_path, expect_rc=2)
    run.check('same prep id cannot be re-issued for inconsistent content across restarts',
              rc == 2 and 'already used for different content' in err, err)

    rolled = run.cli(state, 'roll', 'maint-b')[1]
    run.check('real window switch keeps revision 1 and the adopted image, resets budget',
              rolled['window'] == 'maint-b' and rolled['revision'] == 1 and rolled['spent'] is False
              and rolled['image_digest'] == CANON_DIGEST, json.dumps(rolled))

    # Every cli() call is a brand-new interpreter; this listing proves the order
    # table survived the process restart and the window roll.
    listings = run.cli(state, 'preparations')[1]['preparations']
    by_id = {p['prep_id']: p for p in listings}
    run.check('preparation records persisted across process restart',
              set(by_id) >= {'correct-dual', 'old-pending'}
              and by_id['correct-dual']['status'] == 'consumed'
              and by_id['correct-dual']['receipt_revision'] == 1
              and by_id['old-pending']['status'] == 'prepared', json.dumps(listings))

    rc, doc, err = run.cli(state, 'activate', '--prep', 'old-pending', expect_rc=2)
    run.check('unwritten old prep after window change is rejected even though revision unchanged',
              rc == 2 and 'stale preparation old-pending' in err
              and "prepared for window 'maint-a'" in err and "active window is 'maint-b'" in err, err)
    run.check('rejected old prep did not write', len(run.cli(state, 'history')[1]['writes']) == 1)
    device = run.cli(state, 'device')[1]
    run.check('active image/revision untouched by rejection (maint-b, rev 1, dual image)',
              device['window'] == 'maint-b' and device['revision'] == 1
              and device['image_digest'] == CANON_DIGEST and device['gains'] == {'east': 12, 'west': 24},
              json.dumps(device))

    replay_after_roll = run.cli(state, 'activate', '--prep', 'correct-dual')[1]
    run.check('consumed prep retry after window switch+restart returns the ORIGINAL receipt',
              replay_after_roll['replayed'] is True and replay_after_roll['receipt'] == r1
              and replay_after_roll['receipt']['window'] == 'maint-a', json.dumps(replay_after_roll))
    run.check('original-receipt retry still writes nothing',
              len(run.cli(state, 'history')[1]['writes']) == 1)

    new_b = run.cli(state, 'prepare', '--label', 'dual-b', '--id', 'new-b')[1]['preparation']
    run.check('current window can issue a fresh prep against its own baseline',
              new_b['window'] == 'maint-b' and new_b['base_revision'] == 1, json.dumps(new_b))
    act_b = run.cli(state, 'activate', '--prep', 'new-b')[1]
    r2 = act_b['receipt']
    run.check('current window opportunity delivers the complete calibration at revision 2',
              act_b['replayed'] is False and r2 == {'revision': 2, 'window': 'maint-b',
                                                    'digest': CANON_DIGEST, 'label': 'dual-b'},
              json.dumps(act_b))
    retry_b = run.cli(state, 'activate', '--prep', 'new-b')[1]
    run.check('new-window prep retry replays revision 2 receipt',
              retry_b['replayed'] is True and retry_b['receipt'] == r2)

    ledger = run.cli(state, 'windows')[1]
    windows = {w['window']: w for w in ledger['windows']}
    run.check('window write records show one write per window with correct receipts',
              ledger['current_revision'] == 2
              and windows['maint-a']['write'] == r1 and windows['maint-b']['write'] == r2
              and windows['maint-a']['open'] is False and windows['maint-b']['open'] is True
              and windows['maint-a']['starting_revision'] == 0
              and windows['maint-b']['starting_revision'] == 1, json.dumps(ledger))
    final_device = run.cli(state, 'device')[1]
    run.check('final active image is the complete calibration at revision 2',
              final_device['revision'] == 2 and final_device['window'] == 'maint-b'
              and final_device['spent'] is True and final_device['gains'] == {'east': 12, 'west': 24}
              and final_device['image_digest'] == CANON_DIGEST, json.dumps(final_device))
    return {'r1': r1, 'r2': r2, 'ledger': ledger}


def early_strategy(run, base):
    section('3. Alternative policy contrast: spend the east write early (isolated state)')
    state = base / 'early' / 'state'
    run.cli(state, 'provision', 'maint-early')
    run.cli(state, 'load', FIRST)
    readiness = run.cli(state, 'readiness')[1]
    early_opt = readiness['options']['early_ready_heads']
    run.check('early option computes east=12 over device west=3',
              early_opt['available'] and early_opt['gains'] == {'east': 12, 'west': 3},
              json.dumps(early_opt))
    early_digest = early_opt['digest']

    prep = run.cli(state, 'prepare', '--scope', 'active-patch', '--label', 'east-first',
                   '--id', 'east-early')[1]['preparation']
    run.check('early prep pins the active-patch image at maint-early/rev0',
              prep['scope'] == 'active-patch' and prep['digest'] == early_digest
              and prep['window'] == 'maint-early' and prep['base_revision'] == 0, json.dumps(prep))
    act = run.cli(state, 'activate', '--prep', 'east-early')[1]
    run.check('early strategy actually delivers east=12 while west keeps original gain 3',
              act['replayed'] is False
              and act['receipt'] == {'revision': 1, 'window': 'maint-early',
                                     'digest': early_digest, 'label': 'east-first'}
              and act['device']['gains'] == {'east': 12, 'west': 3}
              and act['device']['image_digest'] == early_digest, json.dumps(act))

    # Late west evidence keeps arriving after the window's write is spent.
    run.cli(state, 'load', RETURN)
    readiness = run.cli(state, 'readiness')[1]
    run.check('late evidence is accepted and makes the complete calibration ready',
              readiness['ready'] is True and readiness['options']['reserve_complete']['digest'] == CANON_DIGEST)
    run.check('readback distinguishes the adopted partial image from the complete candidate',
              readiness['delivery']['state'] == 'ready-not-delivered'
              and readiness['delivery']['device_matches_candidate'] is False
              and [d['head'] for d in readiness['delivery']['differing_heads']
                   if d['delta'] not in (0, None)] == ['west'],
              json.dumps(readiness['delivery']))

    late = run.cli(state, 'prepare', '--label', 'late-dual', '--id', 'late-dual')[1]['preparation']
    run.check('complete prep after early write binds current baseline revision 1',
              late['base_revision'] == 1 and late['window'] == 'maint-early')
    rc, doc, err = run.cli(state, 'activate', '--prep', 'late-dual', expect_rc=2)
    run.check('same window cannot write the complete image a second time',
              rc == 2 and 'window write already used' in err, err)

    run.cli(state, 'roll', 'maint-next')
    rc, doc, err = run.cli(state, 'activate', '--prep', 'late-dual', expect_rc=2)
    run.check('the pre-switch complete prep is stale in the new window',
              rc == 2 and 'stale preparation late-dual' in err, err)
    next_prep = run.cli(state, 'prepare', '--label', 'dual-next', '--id', 'dual-next')[1]['preparation']
    act_next = run.cli(state, 'activate', '--prep', 'dual-next')[1]
    run.check('new window delivers the complete dual calibration',
              next_prep['window'] == 'maint-next' and next_prep['base_revision'] == 1
              and act_next['receipt'] == {'revision': 2, 'window': 'maint-next',
                                           'digest': CANON_DIGEST, 'label': 'dual-next'}
              and act_next['device']['gains'] == {'east': 12, 'west': 24}, json.dumps(act_next))
    ledger = run.cli(state, 'windows')[1]
    windows = {w['window']: w for w in ledger['windows']}
    run.check('each window wrote exactly once; maint-early keeps the east image receipt',
              windows['maint-early']['write']['digest'] == early_digest
              and windows['maint-early']['write']['label'] == 'east-first'
              and windows['maint-next']['write']['digest'] == CANON_DIGEST
              and len(run.cli(state, 'history')[1]['writes']) == 2, json.dumps(ledger))
    return {'early_digest': early_digest}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Verify the east/west maintenance workflow')
    parser.add_argument('--workdir', default=None)
    parser.add_argument('--verbose', action='store_true')
    parser.add_argument('--skip-early', action='store_true')
    args = parser.parse_args(argv)

    if args.workdir:
        base = Path(args.workdir)
        if base.exists():
            shutil.rmtree(base)
        base.mkdir(parents=True, exist_ok=True)
    else:
        base = Path(tempfile.mkdtemp(prefix='gsb-verify-'))
    print(f'WORKDIR={base}')
    print(f'CANONICAL_DIGEST={CANON_DIGEST}')
    print(f'FACTORY_DIGEST={FACTORY_DIGEST}')

    run = Runner(base, verbose=args.verbose)
    report = {'workdir': str(base), 'canonical_digest': CANON_DIGEST, 'sections': {}}
    try:
        report['headline'] = headline(run, base)
        report['parity'] = parity_variants(run, base)
        report['lifecycle'] = lifecycle(run, base)
        if not args.skip_early:
            report['early_strategy'] = early_strategy(run, base)
    except AssertionError as error:
        print(f'\nVERIFICATION ABORTED: {error}')
        (base / 'verify-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False))
        return 1

    failed = [label for label, ok, _detail in run.checks if not ok]
    report['checks_total'] = len(run.checks)
    report['checks_failed'] = len(failed)
    report['failed'] = failed
    (base / 'verify-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False))

    print('\n=== STRATEGY OUTCOME (east-first maintenance, window maint-east) ===')
    h = report['headline']
    print('Adopted policy: reserve the window’s single whole-image write for the '
          'complete east+west calibration (reserve-dual-write).')
    print(f"  imports in order : {[Path(p).name for p in h['imports']]} (two imports, one window)")
    print(f"  first import     : east ready gain 12; west missing part 1 -> the reserved write "
          f"is not spent; device keeps factory east=2, west=3")
    print(f"  second import    : west ready gain 24 -> complete image "
          f'{h["delivered_receipt"]["digest"][:16]}…')
    print(f"  actual delivery  : receipt revision {h['delivered_receipt']['revision']} "
          f'in window {h["delivered_receipt"]["window"]}, label {h["delivered_receipt"]["label"]}')
    print(f"  device readback  : {h['device_readback']['gains']} digest "
          f'{h["device_readback"]["image_digest"][:16]}… spent={h["device_readback"]["spent"]}')
    print(f'  retries          : consumed prep replays receipt; total device writes = '
          f'{len(h["writes"])} in this window')

    print(f'\nChecks: {len(run.checks) - len(failed)}/{len(run.checks)} passed')
    if failed:
        print('FAILED:')
        for label in failed:
            print(f'  - {label}')
        print(f'\nReport: {base / "verify-report.json"}')
        return 1
    print(f'ALL VERIFICATION CHECKS PASSED. Report: {base / "verify-report.json"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
