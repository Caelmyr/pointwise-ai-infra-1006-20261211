import argparse
import json
from pathlib import Path
import sys
import tempfile

from .app import Application
from .http import serve


def parser():
    command = argparse.ArgumentParser(description='Configure a depth inference probe')
    command.add_argument('--layout', default='fixtures/survey.json')
    command.add_argument('--state', default='state')
    group = command.add_subparsers(dest='action', required=True)
    group.add_parser('layout')
    group.add_parser('inspect')
    group.add_parser('readiness')
    group.add_parser('device')
    group.add_parser('history')
    group.add_parser('coverage')
    group.add_parser('windows')
    group.add_parser('qualify')
    group.add_parser('preparations')
    preparation_show = group.add_parser('preparation')
    preparation_show.add_argument('prep_id')
    group.add_parser('layout-change').add_argument('path')
    group.add_parser('dropped').add_argument('head')
    preview = group.add_parser('preview')
    preview.add_argument('path')
    preview.add_argument('--limit', type=int, default=5)
    timings = group.add_parser('timings')
    timings.add_argument('--cycles', type=int, default=5)
    timings.add_argument('--points', type=int, default=3)
    timings.add_argument('--repeats', type=int, default=5)
    review = group.add_parser('review')
    review.add_argument('path')
    review.add_argument('--warning-delta', type=int, default=16)
    group.add_parser('demo')
    journal = group.add_parser('journal')
    journal.add_argument('--after', type=int, default=0)
    journal.add_argument('--limit', type=int, default=100)
    for name in ('provision', 'roll'):
        group.add_parser(name).add_argument('window')
    group.add_parser('load').add_argument('path')
    group.add_parser('assemble').add_argument('path')
    group.add_parser('image').add_argument('path')
    prepare = group.add_parser('prepare')
    prepare.add_argument('--label', required=True)
    prepare.add_argument('--id', dest='prep_id', default=None,
                         help='stable preparation id; auto-derived from content/binding when omitted')
    prepare.add_argument('--image', default=None,
                         help='register an already assembled DPG1 image instead of rebuilding from inspection')
    prepare.add_argument('--out', default=None, help='also export the sealed image to this path')
    prepare.add_argument('--scope', choices=('complete', 'active-patch'), default='complete',
                         help='complete needs every head ready; active-patch overlays ready heads on device gains')
    activate = group.add_parser('activate')
    activate.add_argument('path', nargs='?',
                          help='image path for legacy direct activation, or optional content check with --prep')
    activate.add_argument('--expected-revision', type=int, default=None)
    activate.add_argument('--label', default=None)
    activate.add_argument('--prep', dest='prep_id', default=None,
                           help='activate a persisted preparation order (retry-safe)')
    repeatability = group.add_parser('repeatability')
    repeatability.add_argument('--seed', type=int, default=1)
    repeatability.add_argument('--replicates', type=int, default=8)
    bench = group.add_parser('bench')
    bench.add_argument('--cycles', type=int, default=20)
    bench.add_argument('--repeats', type=int, default=5)
    fuzz = group.add_parser('fuzz')
    fuzz.add_argument('--trials', type=int, default=20)
    fuzz.add_argument('--seed', type=int, default=7)
    server = group.add_parser('serve')
    server.add_argument('--host', default='127.0.0.1')
    server.add_argument('--port', type=int, default=8080)
    return command


def demo(layout_path):
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / 'survey.img'
        app = Application(layout_path, temporary)
        app.provision('survey')
        source = Path(layout_path).with_name('calibration.jsonl')
        upload = app.load(source)
        report = app.inspect()
        app.assemble(path)
        receipt = app.activate(path, 0, 'survey')
        return {'upload': upload, 'report': report, 'receipt': receipt, 'device': app.device()}


def main(argv=None):
    fields = vars(parser().parse_args(argv))
    name = fields.pop('action')
    layout = fields.pop('layout')
    state = fields.pop('state')
    try:
        if name == 'demo':
            result = demo(layout)
        elif name == 'serve':
            serve(lambda: Application(layout, state), **fields)
            return 0
        else:
            app = Application(layout, state)
            result = getattr(app, name.replace('-', '_'))(**fields)
    except (ValueError, OSError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
