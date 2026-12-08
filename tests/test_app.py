import io, json, os, sqlite3, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import app
import guideline_search
from clinical_utils import tokenize
from patient_store import PatientStore

class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.old_db=app.DB;cls.old_manifest=app.MANIFEST;cls.old_patients=app.PATIENTS
        app.DB=Path(cls.temp.name)/'test.sqlite'
        app.PATIENTS=PatientStore(Path(cls.temp.name)/'patients.sqlite')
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
        cls.server.shutdown();cls.server.server_close();app.DB=cls.old_db;app.MANIFEST=cls.old_manifest;app.PATIENTS=cls.old_patients;cls.temp.cleanup()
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

    def test_followup_uses_prior_patient_details_and_resolves_case_reference(self):
        history = [{'question': '胃肠镜后腹痛、呕吐1小时。', 'age': '33', 'sex': '女',
                    'answer': '症状见病例2。', 'citations': [{'citation': '病例2', 'post_key': 'test:1'}]}]
        result = app.search_cases({'query': '病例2还应核对什么？', 'conversation_history': history})
        self.assertEqual(result['query'], '病例2还应核对什么？')
        self.assertEqual(result['cases'][0]['post_key'], 'test:1')
        self.assertEqual(result['cases'][0]['citation'], '病例2')
        self.assertEqual(result['profile']['age'], 33)
        self.assertEqual(result['profile']['sex'], '女')
        self.assertIn('腹痛', result['profile']['positive_terms'])
        revised = app.search_cases({'query': '更正为42岁，患者无呕吐。', 'conversation_history': history})
        self.assertEqual(revised['profile']['age'], 42)
        self.assertIn('呕吐', revised['profile']['negative_terms'])
        self.assertNotIn('呕吐', revised['profile']['positive_terms'])

    def test_followup_sends_context_and_preserves_citations_for_qwen(self):
        history = [{'question': '胃肠镜后腹痛、呕吐。', 'age': '33', 'sex': '女',
                    'answer': '上一轮引用了[病例2]。', 'citations': [{'citation': '病例2', 'post_key': 'test:1'}]}]
        with patch('app.urllib.request.build_opener') as build_opener:
            opener = build_opener.return_value
            response = {'choices': [{'message': {'content': '继续分析。[病例2][病例9]'}}]}
            opener.open.return_value = io.BytesIO(json.dumps(response).encode())
            answer = app.generate_answer({'query': '那还要核对什么？', 'case_keys': ['test:2', 'test:1'],
                                          'case_numbering': [{'citation': '病例8', 'post_key': 'test:3'}],
                                          'conversation_history': history,
                                          'model_config': {'api_key': 'mock', 'model': 'qwen-max', 'protocol': 'qwen'}})
            request = json.loads(opener.open.call_args.args[0].data)
            context = json.loads(request['messages'][-1]['content'])
        self.assertEqual(context['question'], '那还要核对什么？')
        self.assertEqual(context['patient_profile']['age'], 33)
        self.assertEqual(context['conversation_history'][0]['answer'], history[0]['answer'])
        self.assertEqual(context['conversation_history'][0]['citations'][0],
                         {'previous_citation': '病例2', 'post_key': 'test:1', 'current_citation': '病例2'})
        self.assertEqual([c['post_key'] for c in answer['case_citations']], ['test:1', 'test:2'])
        self.assertEqual([c['citation'] for c in context['retrieved_cases']], ['病例9', '病例2'])

    def test_case_reference_from_earlier_round_uses_full_conversation_numbers(self):
        history = [{'question': '腹痛？', 'citations': [{'citation': '病例9', 'post_key': 'test:2'}]}]
        result = app.search_cases({'query': '病例12还记录了什么？', 'conversation_history': history,
                                   'case_numbering': [{'citation': '病例12', 'post_key': 'test:1'}]})
        self.assertEqual((result['cases'][0]['post_key'], result['cases'][0]['citation']), ('test:1', '病例12'))
    def test_validation(self):
        for q in ({'query':''},{'query':'腹痛','age':'999'},{'query':'a'*5001}):
            with self.assertRaises(ValueError):app.search_cases(q)
    def test_missing_model_is_explicit(self):
        with patch.dict(os.environ,{'CASE_AGENT_API_KEY':'','CASE_AGENT_MODEL':''}):
            with self.assertRaisesRegex(ValueError,'连接模型'):app.generate_answer({'query':'腹痛'})
    def test_qwen_endpoint_uses_workbench_sources_for_online_answers(self):
        source = {'kind': 'guideline', 'title': '示例指南', 'url': 'https://pubmed.ncbi.nlm.nih.gov/123/',
                  'summary': '模拟指南摘要。'}
        external = {'status': 'found', 'sources': [source], 'terms': ['abdominal pain']}
        for endpoint in (app.QWEN_API_URL, app.QWEN_API_URL.removesuffix('/chat/completions')):
            for online in (False, True):
                with self.subTest(endpoint=endpoint, online=online), patch('app.urllib.request.build_opener') as build_opener, \
                     patch('app.search_external', return_value=external) as lookup:
                    provider = {'choices': [{'message': {'content': '模拟回答 [病例1]'}}]}
                    opener = build_opener.return_value
                    opener.open.return_value = io.BytesIO(json.dumps(provider).encode())
                    answer = app.generate_answer({'query': '腹痛', 'case_keys': ['test:1'], 'online': online,
                                                  'model_config': {'api_key': 'test-key', 'base_url': endpoint,
                                                                   'model': 'qwen-max', 'protocol': 'qwen'}})
                    request = opener.open.call_args.args[0]
                    body = json.loads(request.data)
                    self.assertEqual(request.full_url, app.QWEN_API_URL)
                    self.assertEqual(body['model'], 'qwen-max')
                    self.assertNotIn('enable_search', body)
                    self.assertEqual(lookup.call_count, int(online))
                    self.assertEqual(json.loads(body['messages'][-1]['content'])['external_sources'], [source] if online else [])
                    self.assertEqual(answer['online_requested'], online)
                    self.assertEqual(answer['online_searched'], online)
                    self.assertEqual(answer['sources'], [source] if online else [])
                    self.assertEqual(answer['case_citations'], [{'citation': '病例1', 'post_key': 'test:1',
                                                                  'post_id': '1', 'title': '胃肠镜后腹痛呕吐'}])

    def test_public_search_sends_only_medical_terms_without_model(self):
        guideline_search.search_guidelines.cache_clear()
        guideline_search.search_labels.cache_clear()
        responses = [
            {'esearchresult': {'idlist': ['123']}},
            {'data': [{'setid': '65f7e8c6-95b4-4776-ba42-4a2fb04fbfda', 'title': 'Test label'}]},
        ]
        xml = (b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article>'
               b'<ArticleTitle>Test guideline</ArticleTitle><Abstract><AbstractText><b>Abstract</b></AbstractText></Abstract>'
               b'</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>')
        with patch.dict(os.environ, {'CASE_AGENT_API_KEY': ''}), \
             patch('guideline_search.read_json', side_effect=responses) as lookup, \
             patch('guideline_search.read_public_response', return_value=xml) as abstract:
            result = app.search_cases({'query': '张某，住院号 98765，房颤且正在用阿哌沙班。', 'online': True})
        self.assertEqual(abstract.call_args.args[1]['id'], '123')
        self.assertEqual(str(lookup.call_args_list).count('98765'), 0)
        self.assertNotIn('张某', str(lookup.call_args_list))
        external = result['external_evidence']
        self.assertEqual(external['status'], 'found')
        self.assertEqual(external['terms'], ['atrial fibrillation', 'apixaban'])
        self.assertEqual(external['sources'][0]['summary'], 'Abstract')
        self.assertTrue(external['sources'][1]['url'].startswith('https://dailymed.nlm.nih.gov/'))
        guideline_search.search_guidelines.cache_clear()
        guideline_search.search_labels.cache_clear()

    def test_public_search_failure_preserves_local_case_results(self):
        guideline_search.search_guidelines.cache_clear()
        with patch('guideline_search.read_json', side_effect=TimeoutError):
            result = app.search_cases({'query': '胃肠镜后腹痛、呕吐', 'online': True})
        self.assertEqual(result['cases'][0]['post_key'], 'test:1')
        self.assertEqual(result['external_evidence']['status'], 'unavailable')

    def test_server_key_uses_server_endpoint(self):
        server_config = {'CASE_AGENT_API_KEY': 'test-server-key', 'CASE_AGENT_BASE_URL': app.QWEN_API_URL,
                         'CASE_AGENT_MODEL': 'qwen-max', 'CASE_AGENT_PROTOCOL': 'qwen'}
        with patch.dict(os.environ, server_config), patch('app.urllib.request.build_opener') as build_opener:
            opener = build_opener.return_value
            provider = {'choices': [{'message': {'content': '模拟回答 [病例1]'}}]}
            opener.open.return_value = io.BytesIO(json.dumps(provider).encode())
            app.generate_answer({'query': '腹痛', 'case_keys': ['test:1'],
                                 'model_config': {'protocol': 'chat', 'base_url': 'https://other.example/v1'}})
            self.assertEqual(opener.open.call_args.args[0].full_url, app.QWEN_API_URL)

    def test_citations_only_resolve_to_retrieved_posts(self):
        cases = [{'citation': '病例1', 'post_key': 'test:1', 'post_id': '1', 'title': '示例病例'}]
        citations, insufficient = app.validate_case_references('原帖记录了症状 [病例1]【病例1】。', cases)
        self.assertEqual(citations, cases)
        self.assertFalse(insufficient)
        with self.assertRaisesRegex(ValueError, '当前检索中没有'):
            app.validate_case_references('病例证据不足。[病例2]', cases)
        with self.assertRaisesRegex(ValueError, '未给出可定位'):
            app.validate_case_references('没有引用的答复。', cases)
        self.assertEqual(app.validate_case_references(
            '先核对关键检查结果。\n\n## 病例依据与局限\n当前原帖未覆盖本问题。', cases), ([], True))

    def test_answer_begins_with_the_response_when_case_support_is_limited(self):
        opening = '先核对关键检查结果，再判断需要补充哪些信息。'
        for text in (
            opening + '\n\n## 病例依据与局限\n本次病例未覆盖所问的检查。',
            '## 病例证据不足\n\n' + opening,
            '**病例证据不足**：' + opening,
        ):
            with self.subTest(text=text), patch('app.urllib.request.build_opener') as build_opener:
                opener = build_opener.return_value
                provider = {'choices': [{'message': {'content': text}}]}
                opener.open.return_value = io.BytesIO(json.dumps(provider).encode())
                answer = app.generate_answer({'query': '下一步该核对什么？', 'case_keys': ['test:1'],
                                              'model_config': {'api_key': 'mock', 'model': 'qwen-max', 'protocol': 'qwen'}})
                request = json.loads(opener.open.call_args.args[0].data)
                self.assertIn('第一句话直接回答医生问的具体问题', request['messages'][0]['content'])
                self.assertTrue(answer['text'].startswith(opening))
                self.assertIn('\n\n## 病例依据与局限\n', answer['text'])
                self.assertTrue(answer['insufficient_evidence'])
                self.assertEqual(answer['case_citations'], [])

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

    def test_patient_session_persists_and_cannot_move_to_another_patient(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'patients.sqlite'
            store = PatientStore(path)
            first = store.save({'name': '测试 A', 'age': 0, 'sex': '女'})
            other = store.save({'name': '测试 B'})
            session_id, turn_id = str(uuid4()), str(uuid4())
            write = {'patient_id': first['id'], 'session_id': session_id, 'turn_id': turn_id,
                     'turn': {'payload': {'query': '追问'}, 'result': {'cases': []}, 'answer': {'text': '测试回答'}}}
            store.save_turn(write)
            reopened = PatientStore(path)
            self.assertEqual(reopened.get(first['id'])['age'], 0)
            self.assertEqual(reopened.session(first['id'], session_id)['turns'][0]['answer']['text'], '测试回答')
            write['turn']['answer'] = None
            reopened.save_turn(write)
            self.assertEqual(reopened.detail(first['id'])['sessions'][0]['turn_count'], 1)
            self.assertEqual(reopened.session(first['id'], session_id)['turns'][0]['answer']['text'], '测试回答')
            with self.assertRaises(KeyError):
                reopened.session(other['id'], session_id)
            with self.assertRaises(KeyError):
                reopened.save_turn({**write, 'patient_id': other['id']})
            reopened.archive(first['id'], True)
            self.assertTrue(reopened.detail(first['id'])['patient']['archived'])
            self.assertEqual(len(reopened.session(first['id'], session_id)['turns']), 1)
            with self.assertRaisesRegex(ValueError, '已归档'):
                reopened.save_turn(write)
            self.assertFalse(reopened.archive(first['id'], False)['archived'])

    def test_attach_chat_to_new_patient_and_retry_with_completed_answer(self):
        query = '女性，33岁，胃肠镜后腹痛，类似病例有哪些？'
        first = {'id': str(uuid4()), 'payload': {'query': query}, 'result': {'cases': []}, 'answer': None}
        second = {'id': str(uuid4()), 'payload': {'query': '病例1还有哪些线索？'},
                  'result': {'cases': [{'post_key': 'test:1'}]}, 'answer': {'text': '参考[病例1]'}}
        payload = {'session_id': str(uuid4()), 'patient': {'name': '建档测试', 'age': 33, 'sex': '女'},
                   'turns': [first, second]}

        def attach():
            request = urllib.request.Request(self.base + '/api/patients/attach',
                                             data=json.dumps(payload).encode(),
                                             headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(request) as response:
                return json.load(response)

        patient = attach()
        self.assertIsNone(app.PATIENTS.session(patient['id'], payload['session_id'])['turns'][0]['answer'])
        first['answer'] = {'text': '建档后完成回答'}
        self.assertEqual(attach()['id'], patient['id'])
        first['answer'] = None
        self.assertEqual(attach()['id'], patient['id'])
        detail = app.PATIENTS.detail(patient['id'])
        self.assertEqual([s['turn_count'] for s in detail['sessions']], [2])
        session = app.PATIENTS.session(patient['id'], payload['session_id'])
        self.assertEqual([t['id'] for t in session['turns']], [first['id'], second['id']])
        self.assertEqual(session['turns'][0]['payload']['query'], query)
        self.assertEqual(session['turns'][0]['answer']['text'], '建档后完成回答')
        self.assertEqual(session['turns'][1]['result']['cases'], second['result']['cases'])
        self.assertEqual(len([p for p in app.PATIENTS.all() if p['name'] == '建档测试']), 1)

    def test_attach_chat_to_existing_patient_and_roll_back_on_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            store = PatientStore(Path(folder) / 'patients.sqlite')
            patient = store.save({'name': '已有患者', 'complaint': '原档案主诉'})
            other = store.save({'name': '其他患者'})
            turn = {'id': str(uuid4()), 'payload': {'query': '新问题'}, 'result': {'cases': []}, 'answer': None}
            payload = {'session_id': str(uuid4()), 'patient_id': patient['id'], 'turns': [turn]}
            store.archive(patient['id'], True)
            with self.assertRaisesRegex(ValueError, '已归档'):
                store.attach_session(payload)
            store.archive(patient['id'], False)
            self.assertEqual(store.attach_session(payload)['complaint'], '原档案主诉')
            with self.assertRaisesRegex(ValueError, '已关联'):
                store.attach_session({**payload, 'patient_id': other['id']})
            new_turn = {**turn, 'id': str(uuid4())}
            with self.assertRaises(KeyError):
                store.attach_session({'session_id': str(uuid4()), 'patient': {'name': '不会留下空档案'},
                                      'turns': [new_turn, turn]})
            self.assertEqual({p['id'] for p in store.all()}, {patient['id'], other['id']})
            self.assertEqual(len(store.detail(patient['id'])['sessions']), 1)
            self.assertEqual(store.detail(other['id'])['sessions'], [])

    def test_patient_background_supports_retrieval_without_sending_alias_to_model(self):
        patient = app.PATIENTS.save({'name': '代称不应发给模型', 'age': 33, 'sex': '女',
                                    'complaint': '胃肠镜后腹痛、呕吐', 'notes': '脱敏病史'})
        payload = {'query': '有没有类似病例？', 'patient_id': patient['id']}
        results = app.search_cases(payload)
        self.assertEqual(results['cases'][0]['post_key'], 'test:1')
        self.assertEqual(results['profile']['age'], 33)
        with patch('app.urllib.request.build_opener') as build_opener:
            opener = build_opener.return_value
            response = {'choices': [{'message': {'content': '测试回答。[病例1]'}}]}
            opener.open.return_value = io.BytesIO(json.dumps(response).encode())
            app.generate_answer({**payload, 'case_keys': ['test:1'],
                                 'model_config': {'api_key': 'mock', 'model': 'qwen-max', 'protocol': 'qwen'}})
            request = json.loads(opener.open.call_args.args[0].data)
            content = request['messages'][-1]['content']
        self.assertNotIn(patient['id'], content)
        self.assertNotIn(patient['name'], content)
        self.assertEqual(json.loads(content)['patient_background']['notes'], '脱敏病史')

if __name__=='__main__':unittest.main()
