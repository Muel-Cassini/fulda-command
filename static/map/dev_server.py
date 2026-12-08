#!/usr/bin/env python3
"""M2-only local runner: same M0 routes, temporary DB, map-compatible CSP.

Does not modify server.py or the user's .runtime. QA writes are opt-in and only
accepted from the local same-origin page, to the explicitly selected temp dir.
"""
import argparse
import base64
import json
from pathlib import Path
import sys
from http.server import ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import server

CSP="default-src 'self'; script-src 'self'; worker-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
class Handler(server.Handler):
    def send_header(self,key,value):
        if key.lower()=='content-security-policy':value=CSP
        super().send_header(key,value)
    def do_POST(self):
        if self.path not in ('/__m2/qa','/__m2/map-preview'):return super().do_POST()
        if not self.allowed() or not self.server.qa_dir:return self.respond({'error':'QA disabled'},403)
        if not self.headers.get('Content-Type','').startswith('application/json'):return self.respond({'error':'JSON required'},415)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=5000000:raise ValueError('size')
            payload=json.loads(self.rfile.read(size))
            if self.path.endswith('map-preview'):
                encoded=payload['png'];prefix='data:image/png;base64,'
                if not encoded.startswith(prefix):raise ValueError('PNG required')
                raw=base64.b64decode(encoded[len(prefix):],validate=True)
                if not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('PNG required')
                (self.server.qa_dir/'map-preview.png').write_bytes(raw)
            else:
                (self.server.qa_dir/'latest.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
            self.respond({'ok':True})
        except (ValueError,KeyError,TypeError):self.respond({'error':'Invalid QA result'},400)

def main():
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8872);p.add_argument('--data-dir',type=Path,required=True);p.add_argument('--qa-dir',type=Path);args=p.parse_args()
    server.DB_PATH=args.data_dir/'campaign.sqlite3'
    server.WORLD=server.load_world()
    http=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    http.qa_dir=args.qa_dir
    if http.qa_dir:http.qa_dir.mkdir(parents=True,exist_ok=True)
    print('Local: http://127.0.0.1:%s/map/demo.html%s'%(args.port,'?qa=1' if http.qa_dir else ''),flush=True)
    try:http.serve_forever()
    except KeyboardInterrupt:pass
    finally:http.server_close()
if __name__=='__main__':main()
