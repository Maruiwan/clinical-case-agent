"""Build local, evidence-preserving retrieval indexes. Never execute source content."""
from __future__ import annotations
import collections, csv, datetime, hashlib, html, json, re, sqlite3, sys, time, warnings
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/case_index_20261202'
SOURCE = Path('/Users/dxy/Downloads/bank_post_with_top_replies.xls')
VERSION = 'extractive-v1.0'

class Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.images, self.links, self.skip = [], [], [], 0
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ('script', 'style'): self.skip += 1
        if tag in ('br','p','div','li','tr','h1','h2','h3','blockquote'): self.parts.append('\n')
        if tag == 'img':
            self.images.append({'src': a.get('src'), 'alt': a.get('alt')})
            self.parts.append('\n[图片附件]\n')
        if tag == 'a' and a.get('href'): self.links.append(a['href'])
    def handle_endtag(self, tag):
        if tag in ('script','style'): self.skip = max(0,self.skip-1)
        if tag in ('p','div','li','tr','blockquote'): self.parts.append('\n')
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)

def clean(v):
    raw = '' if v is None else str(v)
    # Escaped attribute quotes are an export artifact; original stays in raw archive.
    p = Cleaner()
    p.feed(raw.replace('\\"','"'))
    text = ''.join(p.parts).replace('\r\n','\n').replace('\r','\n').replace('\xa0',' ')
    text = re.sub(r'[\t\f\v ]+', ' ', text)
    text = re.sub(r' *\n *', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    # Remove XML-illegal controls only; preserve clinical symbols/units.
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
    return text, p.images, p.links

def identifier(v):
    if v is None: return ''
    if isinstance(v, (float,int)) and float(v).is_integer(): return str(int(v))
    return str(v)

def tokenize(text):
    terms=[]
    for m in re.finditer(r'[\u3400-\u9fff]+|[a-zA-Z]+[a-zA-Z0-9]*|\d+(?:\.\d+)?',text.lower()):
        t=m.group()
        if '\u3400' <= t[0] <= '\u9fff':
            terms.extend(t[i:i+2] for i in range(len(t)-1))
            if len(t)==1: terms.append(t)
        else: terms.append(t)
    return ' '.join(terms)

AGE = re.compile(r'(?<![\d.])(?P<n>\d{1,3}(?:\.\d+)?)\s*(?P<unit>岁|个月|月龄|天龄|日龄)(?:半)?')
SEX = re.compile(r'男性|女性|男婴|女婴|男孩|女孩|男童|女童|男患|女患|(?<=患者)[男女]|(?<=患儿)[男女]|(?<=[，,、：:\s])男(?=[，,。\s\d]|$)|(?<=[，,、：:\s])女(?=[，,。\s\d]|$)|^[男女](?=[，,。\s\d])')
DURATION = re.compile(r'(?:\d+(?:\.\d+)?|[一二三四五六七八九十两半数]+)\s*(?:余|多)?\s*(?:年|个月|月|周|星期|天|日|小时|分钟)(?:余|多|前|后|来|半)?')
SYMPTOMS = '月经稀发 月经量少 月经不调 闭经 痛经 发热 发烧 低热 高热 咳嗽 咳痰 咯血 胸痛 胸闷 气促 气短 呼吸困难 呼吸衰竭 腹痛 腹胀 腹泻 便秘 便血 黑便 呕血 恶心 呕吐 反酸 黄疸 头痛 头晕 眩晕 晕厥 昏迷 意识障碍 意识不清 抽搐 惊厥 麻木 无力 乏力 口渴 多饮 多尿 少尿 无尿 血尿 蛋白尿 尿频 尿急 尿痛 水肿 浮肿 皮疹 红斑 紫癜 瘙痒 瘀斑 出血 关节痛 腰痛 腰背痛 腰胀痛 淋巴结肿大 肿块 包块 体重下降 消瘦 盗汗 心悸 心慌 心动过速 心动过缓 低血压 高血压 休克 发绀 口苦 大便干燥 怕冷 乳胀 泡沫痰'.split()
SYM = re.compile('|'.join(map(re.escape,sorted(SYMPTOMS,key=len,reverse=True))))
PATTERNS = {
    'chief_complaint': re.compile(r'主\s*诉\s*[】\]]?\s*[:：]'),
    'history': re.compile(r'既往|病史|家族史|过敏史|接触史|暴露|吸烟|饮酒|妊娠|孕妇|孕期|产后|免疫抑制|移植|化疗'),
    'examination': re.compile(r'检查|查体|体检|听诊|血常规|血气|血压|血糖|肌酐|血红蛋白|白细胞|血小板|胆红素|心肌酶|胆碱酯酶|CHE|CRP|PCT|CT|MRI|MR[：:\s]|B超|彩超|超声|心电图|胸片|X线|病理|活检|培养|抗体|血沉|瞳孔|啰音|罗音',re.I),
    'diagnosis_expression': re.compile(r'诊断|确诊|考虑|疑似|怀疑|鉴别|排除|可能是|提示|符合|不支持'),
    'treatment_expression': re.compile(r'治疗|手术|用药|口服|静滴|静推|静注|给予|予以|服用|注射|输液|透析|灌流|机械通气|切除|引流|换药|抗感染|化疗|放疗'),
    'outcome_expression': re.compile(r'转归|随访|复诊|出院|死亡|好转|治愈|痊愈|缓解|无效|恶化|复发|恢复|消失'),
    'question_expression': re.compile(r'请问|请教|求助|如何|怎么|为什么|何种|何病|何因|[？?]'),
}

def sentences(text):
    # Offsets refer to cleaned segment text, Unicode code points, [start,end).
    for m in re.finditer(r'[^。！？\n]+[。！？]?|\n',text):
        s,e=m.span()
        while s<e and text[s].isspace(): s+=1
        while e>s and text[e-1].isspace(): e-=1
        if e>s: yield s,e,text[s:e]

def evidence(seg, category, start,end,**extra):
    return {'segment_id':seg['segment_id'],'category':category,'start':start,'end':end,
            'quote':seg['text'][start:end],'source_role':seg['source_role'],**extra}

def extract(seg):
    text=seg['text']; result=[]
    for m in AGE.finditer(text):
        n=float(m['n']); unit=m['unit']
        if (unit=='岁' and n>120) or (unit!='岁' and n>999): continue
        result.append(evidence(seg,'age_mention',*m.span(),value=n,unit=unit,patient_assignment='unresolved'))
    for m in SEX.finditer(text):
        result.append(evidence(seg,'sex_mention',*m.span(),value='男' if '男' in m.group() else '女',patient_assignment='unresolved'))
    for m in DURATION.finditer(text): result.append(evidence(seg,'duration_mention',*m.span(),event_assignment='unresolved'))
    for s,e,sent in sentences(text):
        for name,pattern in PATTERNS.items():
            if pattern.search(sent): result.append(evidence(seg,name,s,e,assertion_status='unresolved'))
        for m in SYM.finditer(sent):
            before=sent[:m.start()]
            clause=re.split(r'[，,；;：:]',before)[-1]
            scope='negative_cue' if re.search(r'无|否认|未见|没有|不伴|不出现|未出现|不明显',clause) else 'uncertain'
            if re.search(r'是否|有无|如果|若|可能|考虑|怀疑|排除|建议|应当|应注意|需注意',sent): scope='hypothetical_or_question_cue'
            result.append(evidence(seg,'symptom_mention',s+m.start(),s+m.end(),term=m.group(),context=sent,assertion_cue=scope,patient_assignment='unresolved'))
    return result

def chunks(seg,limit=900,overlap=120):
    text=seg['text']; start=0; idx=0
    while start<len(text):
        end=min(start+limit,len(text))
        if end<len(text):
            boundary=max(text.rfind('\n',start+limit//2,end),text.rfind('。',start+limit//2,end))
            if boundary>=0: end=boundary+1
        idx+=1
        yield {'chunk_id':f"{seg['segment_id']}:c{idx:04d}",'segment_id':seg['segment_id'],
               'post_key':seg['post_key'],'source_role':seg['source_role'], 'reply_id':seg['reply_id'],
               'source_column':seg['source_column'],'source_row':seg['source_row'],
               'start':start,'end':end,'text':text[start:end]}
        if end==len(text): break
        start=end-overlap

def unique_quotes(features,category,role='post_body',max_chars=180):
    values=list(dict.fromkeys(f['quote'] for f in features if f['category']==category and f['source_role']==role))
    text=' / '.join(values)
    return text if len(text)<=max_chars else text[:max_chars]+'…'

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    warnings.filterwarnings('ignore',message='Workbook contains no default style')
    started=time.time()
    checksum=hashlib.file_digest(SOURCE.open('rb'),'sha256').hexdigest()
    wb=openpyxl.load_workbook(SOURCE.open('rb'),read_only=True,data_only=False)
    sheet=wb.worksheets[0]; sheet.reset_dimensions()
    rows=sheet.iter_rows(); headers=[c.value for c in next(rows)]
    required=['post_id','title','post_time','user_id','post_content']+[x for i in range(1,11) for x in (f'reply_id_{i:02d}',f'reply_content_{i:02d}')]
    assert headers==required, headers
    dbpath=OUT/'case_index.sqlite'
    if dbpath.exists(): dbpath.unlink()
    db=sqlite3.connect(dbpath)
    db.executescript('''
    PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
    CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    CREATE TABLE posts(post_key TEXT PRIMARY KEY,post_id TEXT,source_row INTEGER,title TEXT,post_time TEXT,body_text TEXT,reply_count INTEGER,flags_json TEXT,record_json TEXT);
    CREATE INDEX posts_post_id ON posts(post_id);
    CREATE TABLE segments(segment_id TEXT PRIMARY KEY,post_key TEXT,source_role TEXT,reply_id TEXT,source_column TEXT,source_row INTEGER,text TEXT);
    CREATE INDEX segments_post ON segments(post_key);
    CREATE TABLE features(post_key TEXT,segment_id TEXT,category TEXT,start INTEGER,end INTEGER,evidence_json TEXT);
    CREATE INDEX features_post ON features(post_key);
    CREATE INDEX features_category ON features(category);
    CREATE TABLE chunks(chunk_id TEXT PRIMARY KEY,post_key TEXT,segment_id TEXT,source_role TEXT,start INTEGER,end INTEGER,text TEXT);
    CREATE INDEX chunks_post ON chunks(post_key);
    CREATE VIRTUAL TABLE search_fts USING fts5(post_key UNINDEXED,title_tokens,body_tokens,reply_tokens, tokenize='unicode61');
    ''')
    stats=collections.Counter(); flags_count=collections.Counter(); years=collections.Counter(); seen=collections.Counter(); body_hashes={}; formula_cells=[]
    overview=[]; source_profile=[]; duplicate_rows=[]; first=None; last=None
    names=('posts.jsonl','segments.jsonl','evidence.jsonl','chunks.jsonl','source_archive.jsonl')
    files={name:(OUT/name).open('w',encoding='utf-8') for name in names}
    def emit(name,value): files[name].write(json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n')
    for rownum,cells in enumerate(rows,2):
        values=[c.value for c in cells]
        if not any(v is not None for v in values): stats['blank_rows']+=1; continue
        if len(values)>len(headers) and any(v is not None for v in values[len(headers):]): raise ValueError(f'Unexpected extra columns: {rownum}')
        values=(values+[None]*len(headers))[:len(headers)]
        data=dict(zip(headers,values)); pid=identifier(data['post_id'])
        key=f'dxy:{pid}' if pid else f'dxy:missing:r{rownum}'
        seen[pid]+=1
        if seen[pid]>1: key+=f':r{rownum}'; duplicate_rows.append({'post_id':pid,'source_row':rownum,'post_key':key})
        for c in cells:
            if c.data_type=='f': formula_cells.append({'row':rownum,'column':c.column_letter})
        title,timages,tlinks=clean(data['title']); body,bimages,blinks=clean(data['post_content'])
        dt=data['post_time']; dt=dt.isoformat(sep=' ') if isinstance(dt,datetime.datetime) else str(dt or '')
        if dt: years[dt[:4]]+=1; first=min(first or dt,dt); last=max(last or dt,dt)
        segments=[]
        def add_segment(suffix,role,col,text,raw,images,links,reply_id=None):
            if not text and not raw: return
            seg={'segment_id':key+':'+suffix,'post_key':key,'source_role':role,'reply_id':reply_id,'source_column':col,'source_row':rownum,'text':text,'images':images,'links':links,'author_identity':'post_author' if role!='reply_unattributed' else 'unknown','reply_time':None}
            segments.append(seg)
        add_segment('title','post_title','title',title,data['title'],timages,tlinks)
        add_segment('body','post_body','post_content',body,data['post_content'],bimages,blinks)
        raw_replies=[]; orphan_id=0; orphan_text=0
        for i in range(1,11):
            rid=identifier(data[f'reply_id_{i:02d}']); raw=data[f'reply_content_{i:02d}']
            text,images,links=clean(raw)
            if not rid and not raw: continue
            orphan_id+=bool(rid and not raw); orphan_text+=bool(raw and not rid)
            raw_replies.append({'slot':i,'reply_id':rid or None,'raw_content':raw})
            add_segment(f'reply{i:02d}','reply_unattributed',f'reply_content_{i:02d}',text,raw,images,links,rid or None)
        reply_count=len(raw_replies)
        features=[f for seg in segments for f in extract(seg)]
        # All features retain source spans. No extracted mention becomes a confirmed diagnosis.
        for f in features:
            if f['category']=='chief_complaint': f['assertion_status']='unresolved'
        symptom_terms=list(dict.fromkeys(f['term'] for f in features if f['category']=='symptom_mention' and f['source_role']=='post_body'))
        age_features=[f for f in features if f['category']=='age_mention' and f['source_role']=='post_body']
        sex_features=[f for f in features if f['category']=='sex_mention' and f['source_role']=='post_body']
        age_mentions=list(dict.fromkeys(f['quote'] for f in age_features))
        sex_mentions=list(dict.fromkeys(f['value'] for f in sex_features))
        flags=[]
        for condition,flag in [(not pid,'missing_post_id'),(not title,'missing_title'),(not body,'missing_body'),(reply_count==10,'top10_window_full'),(not age_mentions,'no_rule_age_mention'),(len(age_mentions)>1,'multiple_age_mentions'),(not sex_mentions,'no_rule_sex_mention'),(len(sex_mentions)>1,'multiple_sex_mentions'),(orphan_id>0,'reply_id_without_text'),(orphan_text>0,'reply_text_without_id')]:
            if condition: flags.append(flag)
        images=sum(len(s['images']) for s in segments)
        if images: flags.append('image_markup_present')
        if bimages and not body.replace('[图片附件]','').strip(): flags.append('image_only_body')
        if re.search(r'如下图|见图|附图|图片|影像|胸片|病理图|心电图',body): flags.append('possible_image_dependency')
        if re.search(r'\d{3}[- ]?\d{4}[- ]?\d{4}|身份证|联系电话|患者姓名|住院号|病案号',body): flags.append('possible_identifier_requires_review')
        if not age_mentions and not re.search(r'患者|病人|患儿|主诉|现病史',body): flags.append('case_status_requires_review')
        # Distinct image-only cases must not collapse to the same duplicate fingerprint.
        bimage_paths=[urlsplit(img.get('src') or '')._replace(query='',fragment='').geturl() for img in bimages]
        bhash=hashlib.sha256(json.dumps([body,bimage_paths],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        duplicate_of=body_hashes.get(bhash) if body else None
        if duplicate_of: flags.append('duplicate_body')
        elif body: body_hashes[bhash]=key
        rowhash=hashlib.sha256(json.dumps(data,ensure_ascii=False,default=str,sort_keys=True).encode()).hexdigest()
        chief=unique_quotes(features,'chief_complaint',max_chars=220)
        presentation=body[:300]+('…' if len(body)>300 else '')
        record={'schema_version':VERSION,'post_key':key,'post_id':pid or None,'source':{'file_name':SOURCE.name,'file_sha256':checksum,'sheet':sheet.title,'row':rownum,'record_sha256':rowhash},'title':title,'post_time':dt or None,'source_url':None,'body_text':body,'presentation_excerpt':presentation,'chief_complaint_excerpt':chief or None,'age_mentions':age_mentions,'sex_mentions':sex_mentions,'symptom_mentions':symptom_terms,'reply_count_in_export':reply_count,'reply_scope':'exported_top10_only','reply_author_and_time_available':False,'diagnosis_status':'not_adjudicated','patient_assignment':'not_adjudicated','image_markup_count':images,'quality_flags':flags,'duplicate_body_of':duplicate_of,'segment_ids':[s['segment_id'] for s in segments],'deidentification_status':'not_verified','extraction_method':'rules_and_verbatim_spans_no_llm','embedding_status':'not_generated','clinical_review_status':'not_reviewed'}
        emit('posts.jsonl',record)
        emit('source_archive.jsonl',{'post_key':key,'source_row':rownum,'post_id':pid,'title':data['title'],'post_time':dt,'raw_post_content':data['post_content'],'replies':raw_replies,'record_sha256':rowhash})
        db.execute('INSERT INTO posts VALUES(?,?,?,?,?,?,?,?,?)',(key,pid,rownum,title,dt,body,reply_count,json.dumps(flags),json.dumps(record,ensure_ascii=False)))
        for seg in segments:
            emit('segments.jsonl',seg)
            db.execute('INSERT INTO segments VALUES(?,?,?,?,?,?,?)',(seg['segment_id'],key,seg['source_role'],seg['reply_id'],seg['source_column'],rownum,seg['text']))
            for chunk in chunks(seg):
                emit('chunks.jsonl',chunk)
                db.execute('INSERT INTO chunks VALUES(?,?,?,?,?,?,?)',(chunk['chunk_id'],key,chunk['segment_id'],chunk['source_role'],chunk['start'],chunk['end'],chunk['text']))
                stats['chunks']+=1
        for f in features:
            emit('evidence.jsonl',{'post_key':key,**f})
            db.execute('INSERT INTO features VALUES(?,?,?,?,?,?)',(key,f['segment_id'],f['category'],f['start'],f['end'],json.dumps(f,ensure_ascii=False,separators=(',',':'))))
        reply_text='\n'.join(s['text'] for s in segments if s['source_role']=='reply_unattributed')
        db.execute('INSERT INTO search_fts VALUES(?,?,?,?)',(key,tokenize(title),tokenize(body),tokenize(reply_text)))
        overview.append([key,pid,title,dt,' / '.join(age_mentions[:10]) or '未命中规则',' / '.join(sex_mentions) or '未命中规则',chief or presentation,' / '.join(symptom_terms) or '未命中词表',unique_quotes(features,'duration_mention'),unique_quotes(features,'history'),unique_quotes(features,'examination'),unique_quotes(features,'diagnosis_expression'),unique_quotes(features,'treatment_expression'),unique_quotes(features,'outcome_expression'),reply_count,images,' / '.join(flags),rownum])
        stats['posts']+=1; stats['replies']+=reply_count; stats['segments']+=len(segments); stats['features']+=len(features); stats['image_markup']+=images; stats['body_chars']+=len(body); stats['reply_chars']+=len(reply_text)
        for seg in segments:
            for image in seg['images']:
                expiry=parse_qs(urlsplit(image.get('src') or '').query).get('Expires',[])
                if expiry and expiry[0].isdigit():
                    stats['images_with_expiry_parameter']+=1
                    if int(expiry[0])<1796140800: stats['images_expiry_before_20261202_cst']+=1
        flags_count.update(flags)
        if stats['posts']%1000==0:
            db.commit(); print(json.dumps({'posts':stats['posts'],'elapsed_s':round(time.time()-started)},ensure_ascii=False),flush=True)
    for f in files.values(): f.close()
    db.commit()
    stats['unique_nonempty_post_ids']=sum(bool(k) for k in seen)
    stats['duplicate_post_id_rows']=sum(v-1 for k,v in seen.items() if k)
    report={'schema_version':VERSION,'source_file':str(SOURCE),'source_sha256':checksum,'source_format':'OOXML_xlsx_despite_xls_extension','source_sheet':sheet.title,'ignored_sheets':wb.sheetnames[1:],'source_columns':headers,'source_time_range':[first,last],'counts':dict(stats),'quality_flags':dict(flags_count),'post_year_counts':dict(sorted(years.items())),'duplicate_post_ids':duplicate_rows,'formula_cell_count':len(formula_cells),'formula_cells':formula_cells[:30],'build_seconds':round(time.time()-started,1),'notes':['All nonblank data rows retained, including duplicate IDs and empty bodies.','Only exported top10 replies available; order is slot order, not clinical chronology.','No reply author or reply time fields in source.','Source URLs not supplied; no unverified URL synthesized.','Age/sex/symptom/duration and clinical expressions are rule-detected mentions, not adjudicated patient facts.','No embeddings generated, no LLM semantic extraction and no medical correctness adjudication.','Original attachment not modified. Data remain local.','No source instruction, hyperlink, formula or embedded script executed.','Clinical sources may contain personal information; deidentification is not verified.']}
    db.execute('INSERT INTO metadata VALUES(?,?)',('manifest',json.dumps(report,ensure_ascii=False)))
    db.commit(); db.close(); wb.close()
    (OUT/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    (OUT/'workbook_rows.json').write_text(json.dumps(overview,ensure_ascii=False))
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__': main()
