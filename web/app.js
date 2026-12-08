/* Clinical Workbench: all source content is rendered as text. API keys stay in page memory. */
'use strict';
const $=id=>document.getElementById(id);
const icon=name=>`<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>Number(n||0).toLocaleString('en-US');
const OPENAI_BASE = 'https://api.openai.com/v1';
const QWEN_BASE = 'https://dashscope.aliyuncs.com/compatible-mode/v1';
const QWEN_ENDPOINT = QWEN_BASE + '/chat/completions';
const MODEL_PRESETS = {
  qwen: {base_url: QWEN_ENDPOINT, model: 'qwen-max'},
  responses: {base_url: OPENAI_BASE, model: ''},
  chat: {base_url: '', model: ''},
};
const defaultModelConfig = () => ({...MODEL_PRESETS.qwen, protocol: 'qwen', api_key: ''});
const state = {
  health: null, connected: false, config: defaultModelConfig(), backend: '', token: '',
  result: null, resultTab: 'answer', answer: null, answerPending: false,
  view: 'chat', conversations: [], activeConversation: null, searchTurn: null, controller: null, run: 0,
  detail: null, drawerTab: 'body', lastFocus: null,
};
const examples={rash:{query:'患者发热6天，伴全身皮疹。请检索症状组合相似的病例，比较需要关注的鉴别诊断和补充检查。',age:'',sex:'',duration:'6天'},abdomen:{query:'女性，33岁，胃肠镜检查后出现腹痛、呕吐。有没有类似病例？需要特别核对哪些病史和检查结果？',age:'33',sex:'女',duration:''},conscious:{query:'男性，21岁，被家人发现意识不清3小时，伴口吐白沫、大汗。请寻找相似病例，梳理诊断线索和关键差异。',age:'21',sex:'男',duration:'3小时'}};

function toast(text){$('toast').textContent=text;$('toast').classList.remove('hidden');clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('toast').classList.add('hidden'),3000);}
function error(text,id='inline-error'){const box=$(id);box.textContent=text;box.classList.toggle('hidden',!text);}
function modelReady(){return Boolean((state.config.api_key&&state.config.model)||state.health?.model_configured);}
function apiUrl(path){return state.backend?state.backend.replace(/\/+$/,'')+path:new URL('.'+path,document.baseURI).href;}
async function api(path,payload,signal){
  const headers={};if(state.token)headers.Authorization='Bearer '+state.token;
  if(payload)headers['Content-Type']='application/json';
  const response=await fetch(apiUrl(path),{method:payload?'POST':'GET',headers,body:payload?JSON.stringify(payload):undefined,signal});
  let data;try{data=await response.json();}catch{throw new Error('未连接到病例服务。请运行本地服务，或在设置中连接已部署的知识库后端。');}
  if(!response.ok)throw new Error(data.error||'服务暂时不可用，请重试。');return data;
}
async function connectHealth(){
  try{state.health=await api('/api/health');state.connected=true;$('sidebar-status').textContent=fmt(state.health.counts.posts)+' 篇病例已连接';$('connection-badge').innerHTML='<span class="status-dot"></span>知识库已连接';$('connection-badge').classList.remove('disconnected');$('stat-posts').textContent=fmt(state.health.counts.posts);$('stat-replies').textContent=fmt(state.health.counts.replies);
    if (state.health.model_configured && !state.config.api_key) {
      state.config = {
        protocol: state.health.default_protocol || 'responses',
        base_url: (state.health.default_base_url || OPENAI_BASE).replace(/\/+$/, ''),
        model: state.health.default_model,
        api_key: '',
      };
    }
  }catch(e){state.health=null;state.connected=false;$('sidebar-status').textContent='等待连接知识库服务';$('connection-badge').innerHTML='<span class="status-dot"></span>待连接知识库';$('connection-badge').classList.add('disconnected');}
  if(state.view==='knowledge')renderKnowledge();
}
function getPayload(){return{query:$('question').value.trim(),age:$('patient-age').value,sex:$('patient-sex').value,duration:$('patient-duration').value,include_replies:$('include-replies').checked,online:$('online-search').checked};}
function setBusy(busy, answer = false, online = false) {
  $('submit-button').disabled = busy;
  $('submit-button').classList.toggle('hidden', busy);
  $('stop-button').classList.toggle('hidden', !busy);
  $('progress').classList.toggle('hidden', !busy);
  $('progress-title').textContent = answer ? '正在整理有来源的临床回答' : online ? '正在检索病例与外部指南' : '正在检索与当前患者相关的病例';
  $('progress-description').textContent = answer ? '正在梳理当前问题和本次检索到的证据'
    : online ? '从本地知识库召回病例，并搜索公开指南和药品说明书' : '从本地知识库召回病例，并比较症状和病程线索';
}
function renderHistory() {
  const patientId = patientState.bound?.id || null;
  const sessions = state.conversations.filter(session => (session.patientId || null) === patientId);
  $('history-count').textContent = sessions.length;
  $('history-list').innerHTML = sessions.length ? sessions.map(session => {
    const title = session.turns[0].payload.query;
    return `<button class="history-item ${session === state.activeConversation ? 'active' : ''}" data-history="${session.id}" title="${esc(title)}">${icon('chat')}<span>${esc(title)}</span></button>`;
  }).join('') : '<p class="history-empty">你的临床问答会话将显示在这里</p>';
}

function conversationContext(turns) {
  const selected = turns.length > 5 ? [turns[0], ...turns.slice(-4)] : turns;
  return selected.map(({payload, result, answer}) => ({
    question: payload.query.slice(0, 1800), age: payload.age, sex: payload.sex, duration: payload.duration,
    answer: (answer?.text || '').slice(0, 1400),
    citations: citedCases(answer, result).map(({citation, post_key}) => ({citation, post_key})),
  }));
}

function conversationCaseNumbers(turns) {
  const byPost = new Map();
  for (const turn of turns) {
    for (const {post_key, citation} of turn.result.cases) {
      if (!byPost.has(post_key)) byPost.set(post_key, {post_key, citation});
    }
  }
  return [...byPost.values()];
}

function stabilizeSavedCaseNumbers(session) {
  const byPost = new Map();
  const used = new Set();
  let highest = 0;
  for (const turn of session.turns) {
    const labels = new Map();
    for (const item of turn.result.cases) {
      const old = item.citation;
      if (!byPost.has(item.post_key)) {
        const label = !/^病例[1-9]\d*$/.test(old) || used.has(old) ? `病例${highest + 1}` : old;
        byPost.set(item.post_key, label);
        used.add(label);
        highest = Math.max(highest, Number(label.slice(2)));
      }
      item.citation = byPost.get(item.post_key);
      labels.set(old, item.citation);
    }
    if (!turn.answer) continue;
    turn.answer.text = turn.answer.text.replace(/病例\s*([1-9]\d*)/g, (text, number) => labels.get(`病例${number}`) || text);
    for (const cite of turn.answer.case_citations || []) {
      cite.citation = byPost.get(cite.post_key) || cite.citation;
    }
  }
}

function canAnswer(result, online = true) {
  return Boolean(result.cases.length || (online && result.external_evidence?.sources.length));
}

function showTurn(turn) {
  state.result = turn?.result || null;
  state.answer = turn?.answer || null;
  state.resultTab = state.view === 'chat' && turn?.result.external_evidence
    && !turn.answer && (!modelReady() || !canAnswer(turn.result)) ? 'sources' : 'answer';
  $('query-view').classList.toggle('has-results', Boolean(turn));
  $('results').classList.toggle('hidden', !turn);
  if (turn) renderResults();
  else renderConversation();
  renderActivePatient();
  renderPatientSaveStatus();
}

async function submitQuery(event){
  event?.preventDefault();
  const payload = getPayload();
  if (!payload.query) { $('question').focus(); return; }
  const isClinicalQuestion = state.view === 'chat';
  if (!isClinicalQuestion) payload.online = false;
  const patient = isClinicalQuestion ? patientState.bound : null;
  if (patient?.archived) return;
  const conversation = isClinicalQuestion ? state.activeConversation : null;
  const previousTurns = conversation?.turns || [];
  const request = {...payload, conversation_history: conversationContext(previousTurns),
    case_numbering: conversationCaseNumbers(previousTurns)};
  if (patient) request.patient_id = patient.id;
  state.controller?.abort();
  const controller = new AbortController();
  state.controller = controller;
  const run = ++state.run;
  error('');
  state.answerPending = false;
  $('query-view').classList.add('has-results');
  setBusy(true, false, payload.online);
  try {
    const result = await api('/api/search', request, controller.signal);
    if (run !== state.run || controller.signal.aborted) return;
    const turn = {id: crypto.randomUUID(), payload, result, answer: null};
    let session = null;
    if (isClinicalQuestion) {
      session = conversation || {id: crypto.randomUUID(), patientId: patient?.id || null, turns: []};
      session.turns.push(turn);
      if (!conversation) state.conversations.unshift(session);
      state.activeConversation = session;
      renderHistory();
      const draft = getPayload();
      if (['query', 'age', 'sex', 'duration'].every(field => draft[field] === payload[field])) fillQuestion();
    } else {
      state.searchTurn = turn;
    }
    state.answerPending = isClinicalQuestion && modelReady() && canAnswer(result);
    showTurn(turn);
    if (isClinicalQuestion) $('current-turn').scrollIntoView({block: 'start'});
    if (session?.patientId) await persistPatientTurn(session, turn);
    if (run !== state.run || controller.signal.aborted) return;
    if (state.answerPending) {
      await requestAnswer(request, run, controller, turn, session);
    }
  } catch (e) {
    if (run !== state.run) return;
    if (e.name === 'AbortError') toast('已停止等待。');
    else error(e.message);
    if (!state.result) $('query-view').classList.remove('has-results');
  } finally {
    if (run === state.run) setBusy(false);
  }
}
function highlight(text,terms){
  if(!terms?.length)return esc(text);
  const safe=terms.filter(Boolean).sort((a,b)=>b.length-a.length).map(t=>t.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));
  if(!safe.length)return esc(text);
  const regex=new RegExp('('+safe.join('|')+')','gi');let last=0;let html='';
  for(const m of text.matchAll(regex)){html+=esc(text.slice(last,m.index))+'<mark>'+esc(m[0])+'</mark>';last=m.index+m[0].length;}
  return html+esc(text.slice(last));
}
function profileHTML(p){const chips=[];if(p.sex)chips.push(p.sex);if(p.age!==null)chips.push(p.age+'岁');if(p.duration)chips.push('病程 '+p.duration);for(const s of p.symptoms)chips.push({text:(s.status==='negative'?'无':'')+s.term,negative:s.status==='negative'});return `<div class="patient-summary"><div class="summary-title">${icon('file')}本次患者线索</div><div class="patient-chips">${chips.length?chips.map(c=>`<span class="patient-chip ${c.negative?'negative':''}">${esc(c.text||c)}</span>`).join(''):'<span class="patient-chip">根据问题文字检索</span>'}</div><p>优先比较症状组合，再核对年龄、性别与病程。原帖线索仍需结合上下文确认。</p></div>`;}
function caseHTML(c) {
  const differences = [...c.differences, ...c.unknown];
  return `<article class="case-card"><div class="case-topline"><span class="case-number">${icon('file')}${esc(c.citation)}</span><span class="date">${esc((c.post_time || '').slice(0, 10))}</span></div>
    <h3><button class="case-title-button" data-case="${esc(c.post_key)}">${esc(c.title)}</button></h3>
    <div class="case-evidence">${c.evidence.start ? '…' : ''}${highlight(c.evidence.quote, c.matched_terms)}…</div>
    <div class="match-row">${c.matches.map(m => `<span class="match-chip">${esc(m.label)}：${esc(m.value)}</span>`).join('')}</div>
    ${differences.length ? `<p class="case-differences">需核对：${esc(differences.join('；'))}</p>` : ''}
    <div class="case-footer"><div class="case-meta"><span>${icon('chat')}${fmt(c.reply_count)} 条导出回帖</span>${c.image_count ? `<span>${icon('file')}含图片，未解析</span>` : ''}<span>帖子 ${esc(c.post_id)}</span></div><button class="view-source" data-case="${esc(c.post_key)}">查看原文${icon('arrow')}</button></div></article>`;
}
function citedCases(answer = state.answer, result = state.result) {
  if (!answer || !result) return [];
  const apiCitations = answer.case_citations;
  if (Array.isArray(apiCitations)) {
    const casesByKey = new Map(result.cases.map(item => [item.post_key, item]));
    return apiCitations.map(cite => casesByKey.get(cite.post_key)).filter(Boolean);
  }
  // Older knowledge services send the citation labels only in the answer text.
  const labels = new Set(Array.from(answer.text.matchAll(/\[病例\s*(\d+)\]|【病例\s*(\d+)】/g), match => '病例' + Number(match[1] || match[2])));
  return result.cases.filter(item => labels.has(item.citation));
}

function renderConversation() {
  const turns = state.view === 'chat' ? state.activeConversation?.turns || [] : [];
  const latest = turns.at(-1);
  const thread = $('conversation-thread');
  if (latest && thread.nextElementSibling !== $('query-form')) $('query-form').before(thread);
  if (!latest && thread.previousElementSibling !== $('progress')) $('progress').after(thread);
  thread.classList.toggle('has-conversation', Boolean(latest));
  $('query-label').textContent = state.view === 'search' ? '检索病例关键词或患者情况' : latest ? '继续追问' : '描述当前患者';
  $('submit-label').textContent = state.view === 'search' ? '检索病例' : latest ? '发送追问' : '提交问题';
  $('composer-note').textContent = latest ? '沿用本会话的患者信息' : '可填写患者信息和临床问题';
  const question = $('question');
  question.placeholder = latest ? '补充检查结果、修正患者信息，或继续追问同一病例。'
    : state.view === 'chat' && patientState.bound ? '针对这位患者提问，可补充本次就诊信息。' : question.dataset.initialPlaceholder;
  const transcript = $('previous-turns');
  transcript.innerHTML = turns.slice(0, -1).map((turn, index) => `<article class="conversation-turn">
    <div class="turn-question"><span>第 ${index + 1} 轮提问</span><p>${esc(turn.payload.query)}</p></div>
    ${turn.answer ? `<div class="answer-card answer-prose">${markdown(turn.answer.text, citedCases(turn.answer, turn.result), turn.answer.sources)}</div>`
      : '<p class="turn-without-answer">该轮保存了提问和检索结果。</p>'}</article>`).join('');
  $('latest-question').innerHTML = latest ? `<div class="turn-question"><span>第 ${turns.length} 轮提问</span><p>${esc(latest.payload.query)}</p></div>` : '';
  $('patient-link-actions').classList.toggle('hidden', !latest || Boolean(state.activeConversation?.patientId));
}

function candidateCases(cases, cited = []) {
  const citedKeys = new Set(cited.map(item => item.post_key));
  const candidates = cases.filter(item => !citedKeys.has(item.post_key));
  if (!candidates.length) return '';
  return `<details class="answer-candidates"><summary>${cited.length ? '其他检索候选' : '查看检索候选'}<span>${candidates.length} 篇</span></summary>
    <div class="case-list">${candidates.map(caseHTML).join('')}</div></details>`;
}

function answerContent(result) {
  if (state.answerPending) {
    return `<div class="progress-card answer-progress"><span class="spinner"></span><strong>正在结合检索资料回答你的问题</strong></div>`;
  }
  if (!state.answer) {
    if (patientState.bound?.archived) return candidateCases(result.cases);
    if (!canAnswer(result)) return emptyCases(result);
    const ready = modelReady();
    return `<div class="connect-card"><span class="connect-icon">${icon('spark')}</span>
      <h3>${ready ? '根据检索结果生成回答' : '连接模型以生成回答'}</h3>
      <p>系统会回答你提出的问题，并在有病例支持的判断旁标注来源。</p>
      <button class="primary-button" data-action="${ready ? 'generate' : 'settings'}">${ready ? '生成回答' : '连接模型'}${icon('arrow')}</button></div>
      ${candidateCases(result.cases)}`;
  }

  const answer = state.answer;
  const cited = citedCases();
  const referenceList = cited.length ? `<section class="answer-references" aria-labelledby="answer-references-title">
    <h3 id="answer-references-title">回答引用的病例帖 <span class="count-badge">${cited.length}</span></h3>
    <ul>${cited.map(item => `<li><button class="answer-reference" data-case="${esc(item.post_key)}">
      <span class="case-number">${esc(item.citation)}</span><span class="answer-reference-title">${esc(item.title)}</span>
      <span class="answer-reference-open">查看原文 ${icon('chevron')}</span></button></li>`).join('')}</ul></section>` : '';
  return `<div class="answer-card"><div class="answer-status">${icon('spark')}${esc(answer.model)} · 引用 ${cited.length} 篇病例 · ${searchStatus(answer)}
    <button class="icon-button" data-action="copy" aria-label="复制回答和引用">${icon('copy')}</button></div>
    ${answer.incomplete ? '<div class="drawer-notice">回答未完整返回，可重新生成。</div>' : ''}
    <div class="answer-prose">${markdown(answer.text)}</div></div>
    ${referenceList}${candidateCases(result.cases, cited)}`;
}

function emptyCases(result) {
  return profileHTML(result.profile)+`<div class="empty-state">${icon('search')}<h3>暂未找到足够相关的病例</h3><p>可以补充主诉、症状组合或关键检查，也可以减少不必要的限定。</p></div>`;
}

function externalSources(result) {
  const evidence = state.answer?.external_evidence || result.external_evidence;
  return (evidence?.sources || state.answer?.sources || []).filter(source => /^https?:\/\//i.test(source.url));
}

function externalContent(result) {
  const evidence = state.answer?.external_evidence || result.external_evidence;
  const sources = externalSources(result);
  const description = {
    no_terms: '本次未识别到可用于检索的疾病、症状或药品名。可在提问中补充标准医学名称。',
    unavailable: '公开检索服务暂时无法访问。可以稍后重新提交问题。',
    empty: '公开检索未返回相关指南或说明书。',
    partial: '部分公开检索服务暂时无法访问，以下是已返回的结果。',
    found: '以下资料来自本次公开检索。可打开原文核对适用范围和版本。',
  }[evidence?.status] || (sources.length ? '可打开原文核对适用范围和版本。' : '开启「联网查指南」后提交问题，即可搜索公开指南和说明书。');
  const groups = [
    ['指南', sources.filter(source => source.kind !== 'label')],
    ['药品说明书', sources.filter(source => source.kind === 'label')],
  ];
  return `<section class="external-sources"><p>${esc(description)}</p>
    ${evidence?.terms?.length ? `<p>检索词　${esc(evidence.terms.join(' · '))}</p>` : ''}
    ${groups.filter(([, items]) => items.length).map(([title, items]) => `<h3>${title}</h3>${items.map(source =>
      `<a class="source-link" href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">
        <strong>${esc(source.title)}</strong><span>${esc([source.publisher, source.date].filter(Boolean).join(' · ') || source.url)}</span></a>`
    ).join('')}`).join('')}</section>`;
}

function renderResults(tab = state.resultTab){
  renderConversation();
  const r=state.result;if(!r)return;$('results').classList.remove('hidden');
  state.resultTab = tab;
  const isSearch = state.view === 'search';
  if (isSearch && !r.cases.length) {
    $('results').innerHTML = emptyCases(r);
    return;
  }
  const tabs = `<div class="result-tabs" role="tablist" aria-label="临床问答结果">
    <button class="result-tab ${tab === 'answer' ? 'active' : ''}" role="tab" aria-selected="${tab === 'answer'}" data-result-tab="answer">回答与病例依据</button>
    <button class="result-tab ${tab === 'sources' ? 'active' : ''}" role="tab" aria-selected="${tab === 'sources'}" data-result-tab="sources">指南与说明书</button></div>`;
  $('results').innerHTML=`<div class="result-heading"><h2>${isSearch ? '相关病例' : '临床回答'}</h2><div class="result-toolbar"><span class="meta">${r.cases.length} 篇候选 · ${(r.elapsed_ms/1000).toFixed(1)}s</span><button class="icon-button" data-action="export" aria-label="导出结果">${icon('download')}</button></div></div>${isSearch ? profileHTML(r.profile) : tabs}<div id="result-panel"></div>`;
  const panel=$('result-panel');
  if (isSearch) panel.innerHTML = `<div class="case-list">${r.cases.map(caseHTML).join('')}</div>`;
  else if (tab === 'answer') {
    panel.innerHTML = answerContent(r);
  }else{
    panel.innerHTML = externalContent(r);
  }
}
function searchStatus(answer) {
  if (answer.external_evidence?.status === 'partial') return '已检索部分公开来源';
  if (answer.online_searched) return '已检索公开来源';
  if (answer.external_evidence?.status === 'no_terms') return '未识别到外部检索词';
  if (answer.external_evidence?.status === 'unavailable') return '公开来源暂不可访问';
  if (answer.provider_reports_search) return '百炼返回搜索计数，未提供可核验来源';
  if (answer.online_requested) return '已请求联网，未确认检索结果';
  return '本次未联网核验';
}
function inlineMD(text, cases, sources) {
  const pattern = /\[病例\s*(\d+)\]|【病例\s*(\d+)】|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*([^*]+)\*\*/g;
  let html = '', last = 0;
  for (const match of text.matchAll(pattern)) {
    html += esc(text.slice(last, match.index));
    const number = match[1] || match[2];
    if (number) {
      const label = '病例' + Number(number);
      const item = cases.find(item => item.citation === label);
      html += item ? `<button class="cite-button" data-case="${esc(item.post_key)}" title="${esc(item.title)}" aria-label="查看${esc(label)}：${esc(item.title)}">${esc(label)}</button>` : esc(match[0]);
    } else if (match[3]) {
      const sourced = sources?.some(source => source.url === match[4]);
      html += sourced ? `<a href="${esc(match[4])}" target="_blank" rel="noopener noreferrer">${esc(match[3])}</a>` : esc(match[3]);
    } else {
      html += '<strong>' + inlineMD(match[5], cases, sources) + '</strong>';
    }
    last = match.index + match[0].length;
  }
  return html + esc(text.slice(last));
}
function markdown(text, cases = citedCases(), sources = state.answer?.sources) {
  const heading = /^#{1,6}\s+/;
  const bullet = /^\s*[-*]\s+/;
  const numbered = /^\s*\d+[.)]\s+/;
  let html = '', list = '', paragraph = [];
  function flush() {
    if (list) { html += `</${list}>`; list = ''; }
    if (paragraph.length) { html += `<p>${paragraph.join('<br>')}</p>`; paragraph = []; }
  }
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) { flush(); continue; }
    if (heading.test(line)) {
      flush();
      html += `<h3>${inlineMD(line.replace(heading, ''), cases, sources)}</h3>`;
      continue;
    }
    const marker = bullet.test(line) ? bullet : numbered.test(line) ? numbered : null;
    if (marker) {
      const tag = marker === bullet ? 'ul' : 'ol';
      if (list !== tag) { flush(); list = tag; html += `<${tag}>`; }
      html += `<li>${inlineMD(line.replace(marker, ''), cases, sources)}</li>`;
      continue;
    }
    if (list) flush();
    paragraph.push(inlineMD(line, cases, sources));
  }
  flush();
  return html;
}
async function requestAnswer(payload, run, controller, turn, session) {
  state.answerPending = true;
  setBusy(true, true);
  $('progress').classList.add('hidden');
  renderResults();
  try {
    const answer = await api('/api/answer', {
      ...payload,
      case_keys: turn.result.cases.map(item => item.post_key),
      case_numbering: [...payload.case_numbering, ...conversationCaseNumbers([turn])],
      model_config: state.config,
    }, controller.signal);
    if (run !== state.run || controller.signal.aborted) return;
    state.answer = answer;
    turn.answer = answer;
    turn.payload.online = payload.online;
    turn.payload.include_replies = payload.include_replies;
    if (session?.patientId) await persistPatientTurn(session, turn);
  } catch (e) {
    if (run !== state.run) return;
    if (e.name === 'AbortError') toast('已停止生成回答。');
    else error(e.message);
  } finally {
    if (run === state.run) {
      state.answerPending = false;
      setBusy(false);
      renderResults();
    }
  }
}

async function generateCurrent() {
  const session = state.activeConversation;
  const turns = session?.turns || [];
  const turn = turns.at(-1);
  const {online, include_replies} = getPayload();
  if (!turn || !canAnswer(turn.result, online) || state.answerPending || patientState.bound?.archived) return;
  state.controller?.abort();
  const controller = new AbortController();
  state.controller = controller;
  error('');
  const previousTurns = turns.slice(0, -1);
  const payload = {...turn.payload, online, include_replies, conversation_history: conversationContext(previousTurns),
    case_numbering: conversationCaseNumbers(previousTurns)};
  if (session.patientId) payload.patient_id = session.patientId;
  await requestAnswer(payload, ++state.run, controller, turn, session);
}
async function openCase(key) {
  state.lastFocus = document.activeElement;
  state.drawerTab = 'body';
  state.detailKey = key;
  $('drawer-backdrop').classList.remove('hidden');
  $('case-drawer').classList.remove('hidden');
  $('case-drawer').scrollTop = 0;
  $('drawer-content').innerHTML = `<div class="drawer-header"><div class="drawer-header-top">正在读取原文<button class="icon-button" data-close-drawer aria-label="关闭病例原文">${icon('close')}</button></div></div><div class="drawer-body"><span class="spinner"></span></div>`;
  $('case-drawer').focus();
  document.body.style.overflow = 'hidden';
  try {
    const detail = await api('/api/case?key=' + encodeURIComponent(key));
    if (state.detailKey !== key) return;
    state.detail = detail;
    renderDrawer();
  } catch (e) {
    if (state.detailKey !== key) return;
    $('drawer-content').innerHTML = `<div class="drawer-header"><button class="icon-button" data-close-drawer aria-label="关闭病例原文">${icon('close')}</button></div><div class="drawer-body"><p>${esc(e.message)}</p></div>`;
  }
}
function renderDrawer(){const d=state.detail;if(!d)return;const terms=state.result?.profile.positive_terms||[];$('drawer-content').innerHTML=`<div class="drawer-header"><div class="drawer-header-top"><span>${icon('book')} 病例原文</span><button class="icon-button" data-close-drawer aria-label="关闭病例原文">${icon('close')}</button></div><h2>${esc(d.title)}</h2><div class="drawer-meta"><span>帖子 ${esc(d.post_id)}</span><span>${esc((d.post_time||'').slice(0,16))}</span><span>原表第 ${d.source_row} 行</span></div><div class="drawer-tabs"><button class="${state.drawerTab==='body'?'active':''}" data-drawer-tab="body">病例正文</button><button class="${state.drawerTab==='replies'?'active':''}" data-drawer-tab="replies">医生回帖 <span class="count-badge">${d.replies.length}</span></button></div></div><div class="drawer-body">${state.drawerTab==='body'?`${d.image_count?`<div class="drawer-notice">原帖及回帖包含 ${d.image_count} 个图片标记，图像尚未读取。以下仅展示已入库文字。</div>`:''}<div class="source-original">${highlight(d.body||'原帖正文缺失，请查看导出回帖。',terms)}</div>`:`<div class="drawer-notice">仅保留导出的前10条回帖。回帖作者与时间未知，不代表楼主补充、最终诊断或完整病程。</div>${d.replies.length?d.replies.map((r,i)=>`<article class="reply-card"><div class="reply-label">回帖 ${i+1} · ID ${esc(r.reply_id||'未提供')} · 讨论观点</div><div class="source-original">${highlight(r.text,terms)}</div></article>`).join(''):'<p class="external-empty">附件未提供此帖回帖内容。</p>'}`}<div class="drawer-source">来源：${esc(d.source_file)} / Sheet1 / 第 ${d.source_row} 行<br>附件未提供当前原帖网址，未生成未经验证的外部链接。</div></div>`;}
function closeDrawer(){state.detailKey=null;$('case-drawer').classList.add('hidden');$('drawer-backdrop').classList.add('hidden');document.body.style.overflow='';state.lastFocus?.focus();}
function updateModelHint() {
  const isQwen = $('model-protocol').value === 'qwen';
  $('model-settings-hint').textContent = isQwen
    ? '默认使用 qwen-max 生成临床回答。'
    : '生成回答时使用你配置的模型。检索病例、指南和说明书可直接使用。';
  $('model-key').placeholder = isQwen ? '填写阿里云百炼 API Key' : '填写模型服务的 API Key';
}
function openSettings(){error('','settings-error');$('backend-url').value=state.backend;$('backend-token').value=state.token;$('model-protocol').value=state.config.protocol;$('model-base').value=state.config.base_url;$('model-name').value=state.config.model;$('model-key').value=state.config.api_key;updateModelHint();$('settings-dialog').showModal();}
async function saveSettings(){
  let backend=$('backend-url').value.trim().replace(/\/+$/,'');const base=$('model-base').value.trim().replace(/\/+$/,'');
  const protocol = $('model-protocol').value;
  const model = $('model-name').value.trim();
  const key = $('model-key').value.trim();
  try {
    if (backend) {
      const url = new URL(backend);
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) throw new Error('知识库服务地址格式无效。');
      if (url.protocol !== 'https:' && (location.protocol === 'https:' || !['localhost', '127.0.0.1'].includes(url.hostname))) throw new Error('远程知识库服务必须使用 HTTPS 地址。');
    }
    if (base || key) {
      let url;
      try { url = new URL(base); } catch { throw new Error('请填写有效的 HTTPS 模型 API 地址。'); }
      if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) throw new Error('请填写有效的 HTTPS 模型 API 地址。');
      if (protocol === 'qwen' && ![QWEN_BASE, QWEN_ENDPOINT].includes(base)) throw new Error('请选择通义千问的阿里云百炼 API 地址，或切换为自定义兼容接口。');
    }
    if (key && !model) throw new Error('请填写模型名称。');
  } catch (e) { error(e.message,'settings-error');return; }
  const token = $('backend-token').value.trim();
  if (state.backend !== backend || state.token !== token) resetPatientConnection();
  state.backend=backend;state.token=token;state.config={base_url:base,model,api_key:key,protocol};
  $('save-settings').disabled=true;await connectHealth();$('save-settings').disabled=false;
  if(!state.connected){error('未能连接知识库服务，请检查地址、令牌、服务状态和跨域设置。配置已保留在当前页面。','settings-error');return;}
  $('settings-dialog').close();toast(key?'模型配置已保存，提交问题时验证 API Key。':'知识库连接成功。');
  if (state.view === 'patients') loadPatients();
  if (state.result && state.view === 'chat' && !state.answer && !state.answerPending) renderResults('answer');
}
function changeView(view) {
  const changed = state.view !== view;
  if (changed) cancelRequest();
  state.view = view;
  $('sidebar').classList.remove('open');
  for (const item of document.querySelectorAll('[data-view]')) {
    item.classList.toggle('active', item.dataset.view === view);
    item.querySelector('.nav-dot')?.remove();
    if (item.dataset.view === view) item.insertAdjacentHTML('beforeend', '<span class="nav-dot"></span>');
  }
  $('page-label').textContent = {chat:'临床问答',patients:'患者管理',search:'病例检索',knowledge:'知识库概览'}[view];
  $('query-view').classList.toggle('hidden', view === 'knowledge' || view === 'patients');
  $('patients-view').classList.toggle('hidden', view !== 'patients');
  $('knowledge-view').classList.toggle('hidden', view !== 'knowledge');
  $('query-options').classList.toggle('hidden', view === 'search');
  if (view === 'knowledge') renderKnowledge();
  else if (view === 'patients') loadPatients();
  else if (changed) {
    const turn = view === 'search' ? state.searchTurn : state.activeConversation?.turns.at(-1);
    fillQuestion(view === 'search' ? turn?.payload : undefined);
    showTurn(turn);
  }
}
function renderKnowledge(){const h=state.health;if(!h||!state.connected){$('knowledge-view').innerHTML=`<div class="view-eyebrow">KNOWLEDGE BASE</div><h1>你的临床病例知识库</h1><div class="connect-card"><h3>连接知识库服务</h3><p>病例数据保存在独立服务中。连接后，可查看实时入库数量、时间范围和数据覆盖情况。</p><button class="primary-button" data-action="settings">连接知识库${icon('arrow')}</button></div>`;return;}
  $('knowledge-view').innerHTML=`<div class="view-eyebrow">KNOWLEDGE BASE</div><h1>真实病例，保留完整语境。</h1><p class="view-description">来自已入库的丁香园病例帖正文与导出回帖，支持原文追溯。</p><div class="stat-grid"><div class="stat-card"><span>入库帖子</span><strong>${fmt(h.counts.posts)}</strong><p>每帖一个独立索引</p></div><div class="stat-card"><span>导出回帖</span><strong>${fmt(h.counts.replies)}</strong><p>与病例正文分开保存</p></div><div class="stat-card"><span>可引用文本分块</span><strong>${fmt(h.counts.chunks)}</strong><p>保留段落及字符位置</p></div></div><div class="knowledge-panel"><h2>知识库信息</h2><div class="knowledge-row"><span>病例发帖时间范围</span><strong>${esc(h.time_range[0]?.slice(0,10))} 至 ${esc(h.time_range[1]?.slice(0,10))}</strong></div><div class="knowledge-row"><span>索引版本</span><strong>${esc(h.index_version)}</strong></div><div class="knowledge-row"><span>正文与回帖</span><strong>独立关联，回帖作者及时间未知</strong></div><div class="knowledge-row"><span>原文证据条目</span><strong>${fmt(h.counts.features)}</strong></div><div class="knowledge-row"><span>仅图片正文</span><strong>${fmt(h.flags.image_only_body)} 篇，图中内容尚未读取</strong></div><div class="knowledge-row"><span>正文缺失</span><strong>${fmt(h.flags.missing_body)} 篇，已保留帖子关联</strong></div><div class="knowledge-row"><span>外部指南与说明书</span><strong>回答时另行联网搜索</strong></div></div><div class="knowledge-note">当前版本采用原文摘录与规则索引，尚未完成临床语义核定。发帖时间不等于最后更新时间；导出的前10条回帖不等于完整讨论或最终结局。含图片标记的帖子不能据此判断图像内容。</div>`;}
function cancelRequest() {
  state.controller?.abort();
  state.run++;
  state.answerPending = false;
  setBusy(false);
  error('');
}

function newChat(patient = null) {
  if ($('patient-link-dialog').open || $('patient-dialog').open) return;
  cancelRequest();
  state.activeConversation = null;
  patientState.bound = patient;
  fillQuestion();
  changeView('chat');
  showTurn(null);
  renderHistory();
  $('question').focus();
}
function resultText() {
  const result = state.result;
  if (!result) return '';
  if (!state.answer || state.view === 'search') {
    const candidates = result.cases.map(c => `## ${c.title}\n帖子 ID ${c.post_id} · 原表第 ${c.source_row} 行\n\n${c.evidence.quote}`);
    const sources = state.view === 'chat' ? externalSources(result) : [];
    const references = sources.length ? ['## 指南与说明书\n' + sources.map(s => `- ${s.title} ${s.url}`).join('\n')] : [];
    return ['# 病例检索', result.query, ...candidates, ...references].join('\n\n');
  }
  const sections = ['# 临床回答', result.query, state.answer.text];
  const references = citedCases().map(c => `- [${c.citation}] ${c.title} · 帖子 ID ${c.post_id} · 原表第 ${c.source_row} 行`);
  if (references.length) sections.push('## 回答引用的病例帖\n' + references.join('\n'));
  if (state.answer.sources?.length) sections.push('## 指南与说明书\n' + state.answer.sources.map(s => `- ${s.title} ${s.url}`).join('\n'));
  return sections.join('\n\n');
}
async function handleAction(action) {
  if (action === 'settings') openSettings();
  if (action === 'generate') generateCurrent();
  if (action === 'copy') {
    try { await navigator.clipboard.writeText(resultText()); toast('已复制回答与病例引用'); }
    catch { toast('当前浏览器未允许复制，可使用导出功能。'); }
  }
  if (action === 'export') {
    const blob = new Blob([resultText()], {type:'text/markdown;charset=utf-8'});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = state.answer && state.view === 'chat' ? '临床回答与病例依据.md' : '临床病例检索.md';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    toast('已导出结果');
  }
}
$('query-form').addEventListener('submit',submitQuery);$('new-chat').addEventListener('click',()=>newChat());$('settings-button').addEventListener('click',openSettings);$('save-settings').addEventListener('click',saveSettings);$('help-button').addEventListener('click',()=>$('help-dialog').showModal());$('menu-button').addEventListener('click',()=>$('sidebar').classList.toggle('open'));$('drawer-backdrop').addEventListener('click',closeDrawer);
$('stop-button').addEventListener('click',()=>{state.controller?.abort();state.answerPending=false;setBusy(false);if(state.result)renderResults();});
$('model-protocol').addEventListener('change', event => {
  const preset = MODEL_PRESETS[event.target.value];
  $('model-base').value = preset.base_url;
  $('model-name').value = preset.model;
  $('model-key').value = '';
  updateModelHint();
});
$('clear-settings').addEventListener('click',async()=>{if(state.backend||state.token)resetPatientConnection();state.config=defaultModelConfig();state.backend='';state.token='';$('settings-dialog').close();await connectHealth();if(state.view==='patients')loadPatients();toast('已清除当前页面连接配置');});
function fillQuestion(payload = {}) {
  $('question').value = payload.query || '';
  $('patient-age').value = payload.age || '';
  $('patient-sex').value = payload.sex || '';
  $('patient-duration').value = payload.duration || '';
}

function restoreHistory(id) {
  const session = state.conversations.find(item => item.id === id);
  if (!session) return;
  const patient = session.patientId && (patientState.detail?.patient.id === session.patientId
    ? patientState.detail.patient : patientState.records.find(item => item.id === session.patientId));
  if (session.patientId && !patient) return;
  cancelRequest();
  stabilizeSavedCaseNumbers(session);
  patientState.bound = patient || null;
  state.activeConversation = session;
  const turn = session.turns.at(-1);
  fillQuestion();
  $('include-replies').checked = turn.payload.include_replies;
  $('online-search').checked = turn.payload.online;
  changeView('chat');
  showTurn(turn);
  renderHistory();
}

document.addEventListener('click', event => {
  const view = event.target.closest('[data-view]');
  const example = event.target.closest('[data-example]');
  const source = event.target.closest('[data-case]');
  const resultTab = event.target.closest('[data-result-tab]');
  const drawerTab = event.target.closest('[data-drawer-tab]');
  const action = event.target.closest('[data-action]');
  const history = event.target.closest('[data-history]');
  if (view) changeView(view.dataset.view);
  if (example) {
    fillQuestion(examples[example.dataset.example]);
    $('question').focus();
    toast('已填入示例问题，可修改后提交。');
  }
  if (source) openCase(source.dataset.case);
  if (event.target.closest('[data-close-drawer]')) closeDrawer();
  if (resultTab) renderResults(resultTab.dataset.resultTab);
  if (drawerTab) { state.drawerTab = drawerTab.dataset.drawerTab; renderDrawer(); }
  if (action) handleAction(action.dataset.action);
  if (history) restoreHistory(history.dataset.history);
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){$('sidebar').classList.remove('open');if(!$('case-drawer').classList.contains('hidden'))closeDrawer();}if((e.metaKey||e.ctrlKey)&&e.key==='Enter'&&document.activeElement===$('question')){e.preventDefault();if(!$('submit-button').disabled)$('query-form').requestSubmit();}if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();newChat();}if(e.key==='Tab'&&!$('case-drawer').classList.contains('hidden')){const focusable=$('case-drawer').querySelectorAll('button,a,[tabindex="0"]');if(!focusable.length)return;const first=focusable[0],last=focusable[focusable.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}}});
connectHealth();
