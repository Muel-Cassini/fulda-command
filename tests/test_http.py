"""Real loopback HTTP tests, with a local fake model. Never contacts a paid API."""
import copy
import http.cookiejar
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

import server


class ModelHandler(BaseHTTPRequestHandler):
    requests=[]
    response={'orders':[{'unit_id':'R01','target':'fulda','posture':'attack','reason':'公开目标优先'}],'summary':'依据本方已知态势'}
    def log_message(self,*args):pass
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.requests.append((self.path,data,self.headers.get('Authorization')))
        payload=json.dumps({'choices':[{'message':{'content':json.dumps(self.response)}}],'usage':{'prompt_tokens':123,'completion_tokens':24}}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();server.DB_PATH=Path(cls.temp.name)/'db.sqlite3'
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.model=ThreadingHTTPServer(('127.0.0.1',0),ModelHandler)
        for instance in (cls.http,cls.model):threading.Thread(target=instance.serve_forever,daemon=True).start()
        cls.base='http://127.0.0.1:'+str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.model.shutdown();cls.http.server_close();cls.model.server_close();cls.temp.cleanup()

    def setUp(self):
        server.WORLD=server.e.new_game(server.default_scenario(),{'event_rate':0})
        server.SESSION_CONFIG.clear();ModelHandler.requests=[]
        self.client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self,path,data=None,origin=None):
        headers={'Content-Type':'application/json'}
        if origin:headers['Origin']=origin
        raw=None if data is None else json.dumps(data).encode()
        return self.client.open(urllib.request.Request(self.base+path,data=raw,headers=headers),timeout=15)

    def obj(self,path,data=None):
        with self.req(path,data) as r:return json.load(r)

    def configure(self):
        return self.obj('/api/config',dict(base_url='http://127.0.0.1:'+str(self.model.server_port)+'/v1',api_key='test-secret',model='fake',enabled=True,call_limit=20))

    def test_static_page_and_cookie(self):
        with self.req('/') as r:self.assertIn('FULDA COMMAND',r.read().decode());self.assertIn("connect-src 'self'",r.headers['Content-Security-Policy'])
        self.assertEqual(self.obj('/api/state')['turn'],0)

    def test_modes_permissions_and_advice_readonly(self):
        self.obj('/api/settings',{'mode':'advisor'})
        self.obj('/api/advice',{})
        self.assertTrue(all(not u['pending'] for u in server.WORLD['units'] if u['side']=='blue'))
        self.obj('/api/settings',{'mode':'intent'})
        with self.assertRaises(urllib.error.HTTPError) as exc:self.obj('/api/orders',{'orders':[dict(unit_id='B01',target='fulda',posture='move')]})
        self.assertEqual(exc.exception.code,400)
        self.obj('/api/advance',{});self.assertEqual(self.obj('/api/state')['turn'],1)

    def test_approved_and_outdated_advice_is_cleared(self):
        self.obj('/api/settings',{'mode':'advisor'})
        advice=self.obj('/api/advice',{})['orders']
        uid=advice[0]['unit_id']
        self.obj('/api/orders',{'orders':[advice[0]]})
        self.assertNotIn(uid,[o['unit_id'] for o in server.WORLD['last_advice']])
        self.obj('/api/advance',{})
        self.assertEqual(server.WORLD['last_advice'],[])

    def test_actual_model_http_roundtrip_and_secret_never_exported(self):
        self.configure();self.obj('/api/advance',{})
        self.assertEqual(ModelHandler.requests[0][0],'/v1/chat/completions')
        self.assertEqual(ModelHandler.requests[0][2],'Bearer test-secret')
        state=self.obj('/api/state');self.assertEqual(state['usage']['input_tokens'],123)
        for obj in (state,self.obj('/api/export?kind=save'),self.obj('/api/export?kind=scenario')):self.assertNotIn('test-secret',json.dumps(obj))
        with self.req('/api/export?kind=save') as r:self.assertIn('attachment',r.headers['Content-Disposition'])
        self.assertNotIn('test-secret',server.DB_PATH.read_bytes().decode(errors='ignore'))

    def test_ai_event_and_adjudication_use_real_adapter(self):
        self.configure()
        original=ModelHandler.response
        try:
            ModelHandler.response=dict(kind='weather',title='模拟锋面',description='测试事件',side='blue',duration=2,severity=.2,visibility='public')
            self.obj('/api/generate-event',{})
            self.assertEqual(server.WORLD['event_queue'][0]['origin'],'AI生成')
            ModelHandler.response=dict(modifier=.05,reason='未覆盖摩擦项')
            self.obj('/api/adjudicate',{'case':'一项额外协调摩擦'})
            self.assertEqual(server.WORLD['adjudications'][0]['modifier'],.05)
        finally:ModelHandler.response=original

    def test_import_invalid_save_atomic_and_valid_roundtrip(self):
        save=self.obj('/api/export?kind=save');before=copy.deepcopy(server.WORLD)
        bad=copy.deepcopy(save);bad['world']['units'][0]['strength']=99
        with self.assertRaises(urllib.error.HTTPError):self.obj('/api/import',{'payload':bad})
        self.assertEqual(server.WORLD,before)
        self.obj('/api/import',{'payload':save});self.assertEqual(self.obj('/api/state')['turn'],0)
        s=self.obj('/api/export?kind=scenario');s['title']='自定义战役'
        self.obj('/api/import',{'payload':s});self.assertEqual(self.obj('/api/state')['scenario']['title'],'自定义战役')

    def test_cross_origin_mutation_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as exc:self.req('/api/advance',{},'https://untrusted.example')
        self.assertEqual(exc.exception.code,403);self.assertEqual(server.WORLD['turn'],0)

    def test_budget_exhaustion_falls_back_without_network(self):
        self.configure();server.WORLD['usage']['calls']=20
        self.obj('/api/advance',{})
        self.assertEqual(ModelHandler.requests,[])
        self.assertTrue(any('调用上限' in l['body'] for l in server.WORLD['logs']))


if __name__=='__main__':unittest.main()
