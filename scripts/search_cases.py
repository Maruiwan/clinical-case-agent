"""Local lexical recall demo. Scores are not clinical similarity probabilities."""
import argparse, json, re, sqlite3
from pathlib import Path
from build_case_index import tokenize

def search(db, query, limit=5, include_replies=False, must=()):
    tokens=list(dict.fromkeys(tokenize(query).split()))
    if not tokens: return []
    # Bind all user input; source text is always data.
    scope='{title_tokens body_tokens reply_tokens}' if include_replies else '{title_tokens body_tokens}'
    match=scope+' : ('+' OR '.join('"'+t.replace('"','""')+'"' for t in tokens)+')'
    clauses=['search_fts MATCH ?']; params=[match]
    for term in must:
        clauses.append('(instr(p.title,?)>0 OR instr(p.body_text,?)>0)'); params += [term,term]
    params.append(limit)
    rows=db.execute('''SELECT p.record_json, bm25(search_fts,0,5,2,0.3) AS rank
      FROM search_fts JOIN posts p ON p.post_key=search_fts.post_key
      WHERE '''+' AND '.join(clauses)+' ORDER BY rank LIMIT ?',params).fetchall()
    out=[]
    for raw,rank in rows:
        r=json.loads(raw); evidence=[]
        segs=db.execute('SELECT segment_id,source_role,text FROM segments WHERE post_key=?',(r['post_key'],)).fetchall()
        for sid,role,text in segs:
            if role=='reply_unattributed' and not include_replies: continue
            hits=[(text.lower().find(t),t) for t in tokens if t in text.lower()]
            if not hits: continue
            pos,term=min(hits); start=max(0,pos-70); end=min(len(text),pos+180)
            evidence.append({'segment_id':sid,'source_role':role,'start':start,'end':end,'quote':text[start:end],'matched_terms':list(dict.fromkeys(t for _,t in hits))})
        out.append({'post_key':r['post_key'],'post_id':r['post_id'],'title':r['title'],'post_time':r['post_time'],'source_row':r['source']['row'],'lexical_bm25':round(rank,6),'presentation_excerpt':r['presentation_excerpt'],'age_mentions_unresolved':r['age_mentions'],'sex_mentions_unresolved':r['sex_mentions'],'quality_flags':r['quality_flags'],'evidence':evidence[:4]})
    return out

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('query'); ap.add_argument('--limit',type=int,default=5)
    ap.add_argument('--must',action='append',default=[]); ap.add_argument('--include-replies',action='store_true')
    ap.add_argument('--db',default=str(Path(__file__).resolve().parents[1]/'outputs/case_index_20261202/case_index.sqlite'))
    args=ap.parse_args()
    uri=Path(args.db).resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(uri,uri=True) as db:
        print(json.dumps(search(db,args.query,args.limit,args.include_replies,args.must),ensure_ascii=False,indent=2))
