"""M1 local resource delivery through the unchanged M0 HTTP resource seam."""
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

import server


class GeoAssetHTTPTests(unittest.TestCase):
    def test_real_map_resources_match_manifest_and_have_correct_mime(self):
        root=Path(__file__).resolve().parents[1]/'maps/fulda-huenfeld'
        manifest=json.loads((root/'manifest.json').read_text())
        tile=next(p for p in manifest['files'] if p.startswith('terrain/') and p.endswith('.png'))
        original=server.DB_PATH
        self.addCleanup(setattr,server,'DB_PATH',original)
        with tempfile.TemporaryDirectory() as directory:
            server.DB_PATH=Path(directory)/'campaign.sqlite3'
            http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                base=f'http://127.0.0.1:{http.server_port}/map-assets/{manifest["map_id"]}/{manifest["map_version"]}/'
                for name,mime in [('terrain/source.json','application/json'),
                                  ('vector/roads.geojson','application/geo+json'),(tile,'image/png'),
                                  ('historical/source.json','application/json')]:
                    with urllib.request.urlopen(base+name,timeout=20) as response:
                        self.assertTrue(response.headers['Content-Type'].startswith(mime))
                        self.assertEqual(hashlib.sha256(response.read()).hexdigest(),manifest['files'][name])
            finally:
                http.shutdown();http.server_close();thread.join()
                server.DB_PATH=original


if __name__=='__main__':
    unittest.main()
