"""Search public guideline and drug-label indexes using only known medical terms."""
import json
import re
import time
from functools import lru_cache
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID
from xml.etree import ElementTree


PUBMED_API = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils'
LABEL_API = 'https://dailymed.nlm.nih.gov/dailymed/services/v2/spls.json'

CONDITIONS = {
    'atrial fibrillation': '房颤 心房颤动',
    'hypertension': '高血压 高血压病',
    'pulmonary hypertension': '肺动脉高压 肺动脉高血压',
    'diabetes': '糖尿病 高血糖',
    'diabetic ketoacidosis': '糖尿病酮症酸中毒 酮症酸中毒 DKA',
    'heart failure': '心衰 心力衰竭',
    'coronary artery disease': '冠心病 冠状动脉疾病',
    'acute coronary syndrome': '急性冠脉综合征 急性冠状动脉综合征 ACS',
    'myocardial infarction': '心梗 心肌梗死',
    'stroke': '卒中 脑梗 脑卒中',
    'intracerebral hemorrhage': '脑出血',
    'venous thromboembolism': '静脉血栓栓塞 下肢深静脉血栓 深静脉血栓 DVT',
    'pulmonary embolism': '肺栓塞 肺血栓栓塞',
    'community-acquired pneumonia': '社区获得性肺炎 CAP',
    'pneumonia': '肺炎',
    'asthma': '哮喘',
    'chronic obstructive pulmonary disease': '慢阻肺 慢性阻塞性肺疾病 COPD',
    'sepsis': '脓毒症 败血症 感染性休克',
    'tuberculosis': '结核 肺结核',
    'COVID-19': '新冠',
    'gastrointestinal endoscopy': '胃镜 肠镜 胃肠镜 消化内镜',
    'gastrointestinal bleeding': '消化道出血 呕血 黑便 便血',
    'acute pancreatitis': '胰腺炎',
    'appendicitis': '阑尾炎',
    'inflammatory bowel disease': '炎症性肠病 克罗恩病 溃疡性结肠炎 IBD',
    'liver cirrhosis': '肝硬化',
    'hepatitis B': '乙肝 乙型肝炎',
    'acute kidney injury': '急性肾损伤 急性肾衰 AKI',
    'chronic kidney disease': '慢性肾脏病 慢性肾病 慢性肾衰 CKD',
    'urinary tract infection': '尿路感染 泌尿系感染',
    'epilepsy': '癫痫',
    'migraine': '偏头痛',
    'anaphylaxis': '过敏性休克 严重过敏反应',
    'rheumatoid arthritis': '类风湿关节炎',
    'systemic lupus erythematosus': '系统性红斑狼疮 红斑狼疮 SLE',
    'gout': '痛风',
    'thyroid dysfunction': '甲亢 甲减 甲状腺功能亢进 甲状腺功能减退',
    'osteoporosis': '骨质疏松',
    'preeclampsia': '子痫前期',
    'iron deficiency anemia': '缺铁性贫血',
    'depression': '抑郁症',
    'lung cancer': '肺癌',
    'colorectal cancer': '结直肠癌 结肠癌 直肠癌',
    'breast cancer': '乳腺癌',
}
SYMPTOMS = {
    'abdominal pain': '腹痛',
    'chest pain': '胸痛',
    'fever': '发热 发烧 低热 高热',
    'rash': '皮疹',
    'dyspnea': '气短 气促 呼吸困难',
    'cough': '咳嗽',
    'hemoptysis': '咯血',
    'vomiting': '呕吐',
    'diarrhea': '腹泻',
    'dizziness': '头晕 眩晕',
    'syncope': '晕厥',
    'seizures': '抽搐 惊厥',
    'altered mental status': '意识障碍 意识不清',
    'headache': '头痛',
    'hematuria': '血尿',
    'proteinuria': '蛋白尿',
    'jaundice': '黄疸',
    'palpitations': '心悸 心慌',
}
DRUGS = {
    'apixaban': '阿哌沙班',
    'rivaroxaban': '利伐沙班',
    'dabigatran': '达比加群 达比加群酯',
    'warfarin': '华法林',
    'aspirin': '阿司匹林',
    'clopidogrel': '氯吡格雷',
    'metformin': '二甲双胍',
    'semaglutide': '司美格鲁肽',
    'empagliflozin': '恩格列净',
    'dapagliflozin': '达格列净',
    'amlodipine': '氨氯地平',
    'losartan': '氯沙坦',
    'metoprolol': '美托洛尔',
    'atorvastatin': '阿托伐他汀',
    'amoxicillin': '阿莫西林',
    'ceftriaxone': '头孢曲松',
    'azithromycin': '阿奇霉素',
    'meropenem': '美罗培南',
    'vancomycin': '万古霉素',
    'ibuprofen': '布洛芬',
    'acetaminophen': '对乙酰氨基酚 扑热息痛 paracetamol',
    'omeprazole': '奥美拉唑',
    'dexamethasone': '地塞米松',
    'epinephrine': '肾上腺素 adrenaline',
}


def term_matcher(terms):
    aliases = {alias.lower(): term for term, names in terms.items() for alias in (term, *names.split())}
    patterns = []
    for alias in sorted(aliases, key=len, reverse=True):
        pattern = re.escape(alias)
        if alias.isascii():
            pattern = rf'(?<![a-z0-9]){pattern}(?![a-z0-9])'
        patterns.append(pattern)
    return re.compile('|'.join(patterns), re.I), aliases


CONDITION_MATCHER = term_matcher(CONDITIONS)
SYMPTOM_MATCHER = term_matcher(SYMPTOMS)
DRUG_MATCHER = term_matcher(DRUGS)


def matched_terms(texts, matcher, limit):
    pattern, aliases = matcher
    for text in texts:
        found = dict.fromkeys(aliases[match.group().lower()] for match in pattern.finditer(text)
                              if not re.search(r'(?:无|否认|未见)\s*$', text[max(0, match.start() - 5):match.start()]))
        if found:
            return tuple(found)[:limit]
    return ()


def plain_text(text, limit):
    return ' '.join(str(text or '').split())[:limit]


def read_public_response(url, params):
    request = Request(url + '?' + urlencode(params))
    with urlopen(request, timeout=6) as response:
        return response.read(2 * 1024 * 1024)


def read_json(url, params):
    return json.loads(read_public_response(url, params))


@lru_cache(maxsize=96)
def search_guidelines(topics, time_window):
    terms = ' OR '.join(f'"{term}"[Title/Abstract]' for term in topics)
    query = f'({terms}) AND (practice guideline[pt] OR guideline[pt]) NOT (retracted publication[pt] OR retraction of publication[pt])'
    result = read_json(f'{PUBMED_API}/esearch.fcgi', {'db': 'pubmed', 'term': query, 'sort': 'relevance',
                                                     'retmode': 'json', 'retmax': 5})
    ids = [item for item in result['esearchresult']['idlist'][:5] if item.isascii() and item.isdigit()]
    if not ids:
        return []
    data = read_public_response(f'{PUBMED_API}/efetch.fcgi',
                                {'db': 'pubmed', 'id': ','.join(ids), 'retmode': 'xml'})
    root = ElementTree.fromstring(data)
    sources = []
    for item in root.findall('PubmedArticle/MedlineCitation'):
        pmid = item.findtext('PMID')
        title_node = item.find('Article/ArticleTitle')
        if pmid not in ids or title_node is None:
            continue
        title = plain_text(''.join(title_node.itertext()), 400)
        if not title:
            continue
        abstract = ' '.join(''.join(node.itertext()) for node in item.findall('Article/Abstract/AbstractText'))
        date_path = 'Article/Journal/JournalIssue/PubDate'
        sources.append({'kind': 'guideline', 'title': title, 'url': f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/',
                        'publisher': plain_text(item.findtext('Article/Journal/Title'), 160),
                        'date': plain_text(item.findtext(f'{date_path}/Year') or item.findtext(f'{date_path}/MedlineDate'), 30),
                        'summary': plain_text(abstract, 1800)})
    return sources


@lru_cache(maxsize=96)
def search_labels(drug, time_window):
    data = read_json(LABEL_API, {'drug_name': drug, 'name_type': 'generic', 'pagesize': 2})
    sources = []
    for item in data['data']:
        try:
            setid = UUID(item['setid'])
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        title = plain_text(item.get('title'), 400)
        if title:
            sources.append({'kind': 'label', 'title': title, 'publisher': 'DailyMed（美国）',
                            'date': plain_text(item.get('published_date'), 30),
                            'url': f'https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={setid}'})
    return sources


def search_external(question, previous_questions=(), complaint=''):
    texts = (question, *previous_questions, complaint)
    topics = matched_terms(texts, CONDITION_MATCHER, 2) or matched_terms(texts, SYMPTOM_MATCHER, 2)
    drugs = matched_terms(texts, DRUG_MATCHER, 1)
    lookups = []
    if topics:
        lookups.append((search_guidelines, topics))
    if drugs:
        lookups.append((search_labels, drugs[0]))
    if not lookups:
        return {'status': 'no_terms', 'sources': [], 'terms': []}

    sources = []
    failures = 0
    # Use the same lookup for retrieval and answer generation within each cache window.
    time_window = int(time.monotonic() // 600)
    for lookup, term in lookups:
        try:
            sources.extend(lookup(term, time_window))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ElementTree.ParseError):
            failures += 1
    if failures:
        status = 'partial' if sources else 'unavailable'
    else:
        status = 'found' if sources else 'empty'
    return {'status': status, 'sources': list({source['url']: source for source in sources}.values()),
            'terms': [*topics, *drugs]}
