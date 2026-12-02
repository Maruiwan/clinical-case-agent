import json, zipfile
from pathlib import Path

out=Path(__file__).resolve().parents[1]/'outputs/case_index_20261202'
names=['posts.jsonl','segments.jsonl','evidence.jsonl','chunks.jsonl','manifest.json','validation_report.json','使用说明.md']
target=out/'索引数据包_v1.zip'
with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as z:
    for name in names:
        z.write(out/name,name)
        print(json.dumps({'packed':name},ensure_ascii=False),flush=True)
with zipfile.ZipFile(target) as z:
    assert z.testzip() is None
    assert z.namelist()==names
print(json.dumps({'zip_bytes':target.stat().st_size,'status':'verified'},ensure_ascii=False))
