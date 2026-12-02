import collections, decimal, hashlib, json, sqlite3, zipfile
from pathlib import Path
from lxml import etree
from search_cases import search

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/case_index_20261202'
manifest=json.loads((OUT/'manifest.json').read_text())
checks={}; errors=[]; counts=collections.Counter()
ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
def cid(x):
    if x in ('',None): return ''
    return str(int(decimal.Decimal(x)))
with zipfile.ZipFile(manifest['source_file']) as z, (OUT/'source_archive.jsonl').open() as ar:
    with z.open('xl/worksheets/sheet1.xml') as source:
        for _,row in etree.iterparse(source,events=('end',),tag='{'+ns['s']+'}row'):
            rn=int(row.attrib['r'])
            data={}
            for c in row:
                col=''.join(ch for ch in c.attrib['r'] if ch.isalpha())
                if c.attrib.get('t')=='inlineStr': text=''.join(c.xpath('./s:is//s:t/text()',namespaces=ns))
                else: text=c.findtext('s:v',default='',namespaces=ns)
                formula=c.find('s:f',namespaces=ns)
                if formula is not None: text='='+(formula.text or '')
                data[col]=text
            if rn>1 and any(data.values()):
                raw=json.loads(next(ar))
                counts['source_posts']+=1
                assert cid(data.get('A'))==raw['post_id'],rn
                assert rn==raw['source_row'],rn
                for col,field in [('B','title'),('E','raw_post_content')]:
                    if (data.get(col) or '')!=(raw.get(field) or ''):
                        errors.append({'row':rn,'column':col,'kind':'raw_text_mismatch'})
                source_replies=[]
                for slot in range(1,11):
                    idcol=chr(ord('F')+(slot-1)*2); textcol=chr(ord('G')+(slot-1)*2)
                    rid=cid(data.get(idcol)); text=data.get(textcol) or ''
                    if rid or text: source_replies.append({'slot':slot,'reply_id':rid or None,'raw_content':text or None})
                counts['source_replies']+=len(source_replies)
                if source_replies!=raw['replies']:
                    errors.append({'row':rn,'kind':'raw_reply_mismatch'})
            row.clear()
            while row.getprevious() is not None: del row.getparent()[0]
        assert next(ar,None) is None,'Unexpected archive rows'
checks['source_vs_archive_raw_text_mismatches']=len(errors)
checks['source_post_count']=counts['source_posts']
checks['source_reply_count']=counts['source_replies']
with sqlite3.connect((OUT/'case_index.sqlite').as_uri()+'?mode=ro',uri=True) as db:
    checks['sqlite_quick_check']=db.execute('PRAGMA quick_check').fetchone()[0]
    for name in ['posts','segments','features','chunks','search_fts']:
        checks[name+'_rows']=db.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0]
    checks['invalid_feature_spans']=db.execute('''SELECT COUNT(*) FROM features f JOIN segments s ON f.segment_id=s.segment_id
      WHERE f.start<0 OR f.end<f.start OR f.end>length(s.text)
         OR substr(s.text,f.start+1,f.end-f.start)!=json_extract(f.evidence_json,'$.quote')''').fetchone()[0]
    checks['invalid_chunk_spans']=db.execute('''SELECT COUNT(*) FROM chunks c JOIN segments s ON c.segment_id=s.segment_id
      WHERE c.start<0 OR c.end<c.start OR c.end>length(s.text)
         OR substr(s.text,c.start+1,c.end-c.start)!=c.text''').fetchone()[0]
    checks['orphan_segments']=db.execute('SELECT COUNT(*) FROM segments s LEFT JOIN posts p ON p.post_key=s.post_key WHERE p.post_key IS NULL').fetchone()[0]
    checks['orphan_features']=db.execute('SELECT COUNT(*) FROM features f LEFT JOIN segments s ON s.segment_id=f.segment_id WHERE s.segment_id IS NULL').fetchone()[0]
    smoke=[]
    for query,must in [('月经稀发 腰胀痛',['月经']),('有机磷中毒 呼吸衰竭 休克',['有机磷']),('发热 皮疹',[]),('腹痛 呕吐',[]),('ZXQ99991827',[])]:
        hits=search(db,query,3,False,must)
        if query=='ZXQ99991827': assert not hits
        smoke.append({'query':query,'must':must,'hit_count':len(hits),'top_hits':[{'post_id':h['post_id'],'title':h['title'],'source_row':h['source_row']} for h in hits]})
        assert all(e['source_role']!='reply_unattributed' for h in hits for e in h['evidence'])
        for h in hits:
            for e in h['evidence']:
                text=db.execute('SELECT text FROM segments WHERE segment_id=?',(e['segment_id'],)).fetchone()[0]
                assert text[e['start']:e['end']]==e['quote']
    checks['retrieval_smoke_tests']=smoke
checks['source_sha256_unchanged']=hashlib.file_digest(Path(manifest['source_file']).open('rb'),'sha256').hexdigest()==manifest['source_sha256']
assert checks['source_post_count']==checks['posts_rows']==checks['search_fts_rows']==manifest['counts']['posts']
assert checks['source_reply_count']==manifest['counts']['replies']
assert checks['features_rows']==manifest['counts']['features']
assert checks['segments_rows']==manifest['counts']['segments']
assert checks['chunks_rows']==manifest['counts']['chunks']
assert not errors,errors[:10]
assert all(checks[x]==0 for x in ['invalid_feature_spans','invalid_chunk_spans','orphan_segments','orphan_features'])
assert checks['sqlite_quick_check']=='ok'
assert checks['source_sha256_unchanged']
report={'status':'passed','checks':checks,'limitations':['Structural integrity and lexical search only. Not a clinical accuracy or patient matching evaluation.','No medical correctness review, image reading, embedding search, or online clinical source retrieval performed.']}
(OUT/'validation_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(report,ensure_ascii=False,indent=2))
