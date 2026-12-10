import tempfile
import unittest
from gainbench.__main__ import demo
from gainbench.app import Application
from gainbench.http import dispatch
from sample import FIXTURES, fragment


class TestWorkflow(unittest.TestCase):
    def test_demo_writes_device(self):
        result = demo(FIXTURES / 'survey.json')
        self.assertEqual(result['receipt']['revision'], result['device']['revision'])
        self.assertEqual(result['device']['gains'], {'east': 12, 'west': 24})

    def test_http_shipment_visible_in_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Application(FIXTURES / 'survey.json', directory)
            code, receipt = dispatch(app, 'POST', '/shipments', {'fragments': [fragment()]})
            self.assertEqual((code, receipt['inserted']), (201, 1))
            code, page = dispatch(app, 'GET', '/journal?limit=1')
            self.assertEqual(code, 200)
            self.assertEqual(page['fragments'][0]['shipment'], 'sensor')

    def test_http_unknown_route(self):
        self.assertEqual(dispatch(None, 'GET', '/missing')[0], 404)
