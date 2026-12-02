import json, os, sqlite3, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest.mock import patch
import app
from clinical_utils import tokenize

class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.old_db=app.DB;cls.old_manifest=app.MANIFEST
        app.DB=Path(cls.temp.name)/'test.sqlite'
        with sqlite3.connect(app.DB) as db:
            db.executescript('''CREATE TABLE posts(post_key TEXT PRIMARY KEY,record_json TEXT);
             CREATE VIRTUAL TABLE search_fts USING fts5(post_key UNINDEXED,title_tokens,body_tokens,reply_tokens);
             CREATE TABLE segments(segment_id TEXT,post_key TEXT,reply_id TEXT,text TEXT,source_role TEXT,source_column TEXT);''')
            cases=[('1','胃肠镜后腹痛呕吐','患者性别：女\n患者年龄：33岁\n主诉：腹痛、呕吐1小时。患者无明显诱因下出现腹痛，3小时前接受胃肠镜检查。无胸痛。'),('2','腹痛病例','患者性别：男\n患者年龄：70岁\n患者腹痛、呕吐2天。'),('3','阴性症状病例','患者性别：女\n患者年龄：33岁\n患者无腹痛、呕吐，正常体检。')]
            for pid,title,body in cases:
                r={'post_key':'test:'+pid,'post_id':pid,'title':title,'post_time':'2026-01-01','body_text':body,'reply_count_in_export':0,'image_markup_count':0,'source':{'row':int(pid)+1,'file_name':'synthetic_test.xlsx'},'quality_flags':[]}
                db.execute('INSERT INTO posts VALUES(?,?)',(r['post_key'],json.dumps(r,ensure_ascii=False)))
                db.execute('INSERT INTO search_fts VALUES(?,?,?,?)',(r['post_key'],tokenize(title),tokenize(body),''))
        app.MANIFEST={'counts':{'posts':3},'quality_flags':{},'source_time_range':['2026-01-01','2026-01-01'],'schema_version':'test'}
        cls.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.server.server_port)
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();app.DB=cls.old_db;app.MANIFEST=cls.old_manifest;cls.temp.cleanup()
    def test_negation_and_absence_of_trigger(self):
        s=app.symptoms('患者无明显诱因下突发腹痛、呕吐，无胸痛、胸闷。')
        self.assertEqual(s['腹痛'],'mentioned');self.assertEqual(s['呕吐'],'mentioned')
        self.assertEqual(s['胸痛'],'negative');self.assertEqual(s['胸闷'],'negative')
    def test_question_is_not_patient_positive(self):
        self.assertEqual(app.symptoms('是否发热？')['发热'],'question')
    def test_patient_matching_and_negative_exclusion(self):
        r=app.search_cases({'query':'女性，33岁，胃肠镜后腹痛、呕吐。请检索相似病例。','age':'33','sex':'女'})
        self.assertEqual(r['cases'][0]['post_id'],'1')
        self.assertNotIn('3',[c['post_id'] for c in r['cases']])
        self.assertEqual([m['value'] for m in r['cases'][0]['matches'] if m['label']=='背景线索'],['胃肠镜'])
    def test_grounded_snippet(self):
        r=app.search_cases({'query':'腹痛 呕吐'})
        for c in r['cases']:
            d=app.case_detail(c['post_key']);e=c['evidence']
            self.assertEqual(d['body'][e['start']:e['end']],e['quote'])
    def test_unknown_query_has_no_results(self):
        self.assertEqual(app.search_cases({'query':'ZXQ99887766'})['cases'],[])
    def test_validation(self):
        for q in ({'query':''},{'query':'腹痛','age':'999'},{'query':'a'*5001}):
            with self.assertRaises(ValueError):app.search_cases(q)
    def test_missing_model_is_explicit(self):
        with patch.dict(os.environ,{'CASE_AGENT_API_KEY':'','CASE_AGENT_MODEL':''}):
            with self.assertRaisesRegex(ValueError,'连接模型'):app.generate_answer({'query':'腹痛'})
    def test_case_not_found(self):
        self.assertIsNone(app.case_detail('missing'))
    def test_untrusted_key_is_parameterized(self):
        self.assertIsNone(app.case_detail("' OR 1=1 --"))
    def test_http_auth_and_static_files(self):
        with patch.dict(os.environ,{'CASE_AGENT_ACCESS_TOKEN':'test-only-token'}):
            with self.assertRaises(urllib.error.HTTPError) as ctx:urllib.request.urlopen(self.base+'/api/health')
            self.assertEqual(ctx.exception.code,401)
            req=urllib.request.Request(self.base+'/api/health',headers={'Authorization':'Bearer test-only-token'})
            self.assertEqual(json.load(urllib.request.urlopen(req))['counts']['posts'],3)
            response=urllib.request.urlopen(self.base+'/');self.assertEqual(response.status,200);self.assertIn("frame-ancestors 'none'",response.headers['Content-Security-Policy'])
    def test_cross_origin_rejected(self):
        req=urllib.request.Request(self.base+'/api/search',data=b'{"query":"test"}',headers={'Origin':'https://untrusted.example','Content-Type':'application/json'})
        with self.assertRaises(urllib.error.HTTPError) as ctx:urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code,403)
    def test_no_source_data_static_route(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:urllib.request.urlopen(self.base+'/outputs/case_index_20261202/case_index.sqlite')
        self.assertEqual(ctx.exception.code,404)

if __name__=='__main__':unittest.main()
