from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, urlsplit

ROUTES = {
    'GET': ['/healthz', '/routes', '/layout', '/inspection', '/readiness', '/device',
            '/journal', '/writes', '/windows', '/preparations'],
    'POST': ['/shipments', '/provision', '/maintenance-window'],
}


def dispatch(app, method, target, payload=None):
    uri = urlsplit(target)
    if uri.path not in ROUTES.get(method, ()):
        return 404, {'error': 'unknown operation'}
    try:
        if method == 'POST':
            if not isinstance(payload, dict):
                raise ValueError('object required')
            if uri.path == '/shipments':
                return 201, app.receive(payload.get('fragments'))
            action = app.provision if uri.path == '/provision' else app.roll
            return 200, action(payload.get('window'))
        if uri.path == '/journal':
            fields = parse_qs(uri.query)
            after = int(fields.get('after', ['0'])[0])
            limit = int(fields.get('limit', ['100'])[0])
            return 200, app.journal(after, limit)
        getter = {
            '/healthz': lambda: {'ready': True}, '/routes': lambda: ROUTES,
            '/layout': app.layout, '/inspection': app.inspect, '/readiness': app.readiness,
            '/device': app.device,
            '/writes': app.history, '/windows': app.windows,
            '/preparations': app.preparations,
        }[uri.path]
        return 200, getter()
    except ValueError as error:
        return 400, {'error': str(error)}


def serve(factory, host, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.reply(*dispatch(factory(), 'GET', self.path))

        def do_POST(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 1 <= length <= 2_000_000:
                    raise ValueError('invalid content length')
                payload = json.loads(self.rfile.read(length))
            except ValueError as error:
                self.reply(400, {'error': str(error)})
                return
            self.reply(*dispatch(factory(), 'POST', self.path, payload))

        def reply(self, status, document):
            content = json.dumps(document).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.serve_forever()
