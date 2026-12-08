'use strict';

const patientState = {records: [], selected: null, detail: null, bound: null, filter: 'active', loading: false, request: 0};
let editingPatientId = null;
let patientFormSession = null;
let patientLink = null;

function patientAgeSex(patient) {
  return [patient.sex, patient.age != null ? `${patient.age} 岁` : ''].filter(Boolean).join(' · ');
}

function patientDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat('zh-CN', {dateStyle: 'medium'}).format(date);
}

function renderPatientList() {
  const keyword = $('patient-search').value.trim().toLowerCase();
  const activeCount = patientState.records.filter(patient => !patient.archived).length;
  $('active-patient-count').textContent = activeCount;
  $('archived-patient-count').textContent = patientState.records.length - activeCount;
  for (const button of document.querySelectorAll('[data-patient-filter]')) {
    button.setAttribute('aria-pressed', String(button.dataset.patientFilter === patientState.filter));
  }
  const patients = patientState.records.filter(patient => Boolean(patient.archived) === (patientState.filter === 'archived')
    && (!keyword || `${patient.name} ${patient.complaint}`.toLowerCase().includes(keyword)));
  $('patient-directory-list').innerHTML = patients.length ? patients.map(patient => `<button type="button" class="patient-list-item" aria-pressed="${patient.id === patientState.selected}" data-patient-id="${esc(patient.id)}">
    <span class="patient-list-icon">${icon('patient')}</span><span class="patient-list-copy"><strong>${esc(patient.name)}</strong><small>${esc(patient.complaint || patientAgeSex(patient) || '主诉待补充')}</small></span>${icon('chevron')}</button>`).join('')
    : `<p class="patient-list-empty">${patientState.loading ? '正在读取档案…' : keyword ? '没有匹配的患者' : patientState.filter === 'archived' ? '暂无归档患者' : '暂无在管患者'}</p>`;
}

function renderPatientDetail() {
  const pane = $('patient-detail');
  const detail = patientState.detail;
  if (!detail) {
    pane.innerHTML = `<div class="patient-placeholder">${icon('patient')}<p>${patientState.selected ? '正在读取患者档案…' : '选择患者查看档案与问答记录'}</p></div>`;
    return;
  }
  const {patient, sessions} = detail;
  const sessionList = sessions.length ? `<ul class="patient-session-list">${sessions.map(session => `<li><button type="button" data-patient-session="${esc(session.id)}">
    ${icon('chat')}<span><strong>${esc(session.title)}</strong><small>${esc(patientDate(session.updated_at))} · ${fmt(session.turn_count)} 轮</small></span>
    <span class="patient-session-open">${patient.archived ? '查看' : '继续'} ${icon('chevron')}</span></button></li>`).join('')}</ul>`
    : '<p class="patient-list-empty">暂无关联问答</p>';
  pane.innerHTML = `<div class="patient-detail-heading"><div><h2>${esc(patient.name)}</h2><p>${esc(patientAgeSex(patient) || '年龄和性别待补充')}</p></div><span class="patient-status ${patient.archived ? 'is-archived' : ''}">${patient.archived ? '已归档' : '在管'}</span></div>
    <dl class="patient-fields-list"><div><dt>主诉</dt><dd>${esc(patient.complaint || '待补充')}</dd></div><div><dt>临床备注</dt><dd>${esc(patient.notes || '待补充')}</dd></div></dl>
    <div class="patient-detail-actions">${patient.archived ? '' : '<button class="primary-button" type="button" data-patient-action="ask">开始临床问答</button>'}
    <button class="patient-secondary" type="button" data-patient-action="edit">编辑档案</button>
    <button class="text-button" type="button" data-patient-action="archive">${patient.archived ? '恢复在管' : '归档患者'}</button></div>
    <div class="patient-session-area"><h3>关联问答 <span class="count-badge">${sessions.length}</span></h3>${sessionList}</div>`;
}

async function selectPatient(id) {
  const request = ++patientState.request;
  patientState.selected = id;
  patientState.detail = null;
  renderPatientList();
  renderPatientDetail();
  if (!id) return;
  error('', 'patients-error');
  try {
    const detail = await api('/api/patients/detail?id=' + encodeURIComponent(id));
    if (request !== patientState.request) return;
    patientState.detail = detail;
    if (patientState.bound?.id === id) patientState.bound = detail.patient;
  } catch (e) {
    if (request !== patientState.request) return;
    patientState.selected = null;
    error(e.message, 'patients-error');
  }
  renderPatientList();
  renderPatientDetail();
}

async function loadPatients(selected = patientState.selected) {
  const request = ++patientState.request;
  patientState.loading = true;
  error('', 'patients-error');
  renderPatientList();
  try {
    const data = await api('/api/patients');
    if (request !== patientState.request) return;
    patientState.records = data.patients;
    if (patientState.bound) {
      patientState.bound = patientState.records.find(patient => patient.id === patientState.bound.id) || null;
    }
    const inFilter = patientState.records.filter(patient => Boolean(patient.archived) === (patientState.filter === 'archived'));
    patientState.loading = false;
    await selectPatient(inFilter.find(patient => patient.id === selected)?.id || inFilter[0]?.id || null);
  } catch (e) {
    if (request !== patientState.request) return;
    patientState.loading = false;
    patientState.records = [];
    patientState.detail = null;
    patientState.selected = null;
    error(e.message, 'patients-error');
    renderPatientList();
    renderPatientDetail();
  }
}

function editPatient(patient = {}, session = null) {
  editingPatientId = patient.id || null;
  patientFormSession = session;
  $('patient-dialog-title').textContent = session ? '新建患者并保存问答' : editingPatientId ? '编辑患者档案' : '新建患者';
  $('save-patient').textContent = session ? '建档并保存问答' : '保存档案';
  $('patient-new-link-note').classList.toggle('hidden', !session);
  $('patient-new-link-note').textContent = session ? `本会话的 ${session.turns.length} 轮提问及已有回答将保存至新档案。请核对预填的年龄和性别。` : '';
  $('patient-name').value = patient.name || '';
  $('patient-record-age').value = patient.age ?? '';
  $('patient-record-sex').value = patient.sex || '';
  $('patient-complaint').value = patient.complaint || '';
  $('patient-notes').value = patient.notes || '';
  error('', 'patient-form-error');
  $('patient-dialog').showModal();
}

async function savePatient(event) {
  event.preventDefault();
  const age = $('patient-record-age').value;
  const payload = {id: editingPatientId, name: $('patient-name').value, age: age === '' ? null : Number(age),
    sex: $('patient-record-sex').value, complaint: $('patient-complaint').value, notes: $('patient-notes').value};
  $('save-patient').disabled = true;
  error('', 'patient-form-error');
  try {
    if (patientFormSession) {
      await linkPatientSession(patientFormSession, {patient: payload});
      $('patient-dialog').close();
      return;
    }
    const patient = await api('/api/patients', payload);
    $('patient-dialog').close();
    patientState.filter = patient.archived ? 'archived' : 'active';
    await loadPatients(patient.id);
  } catch (e) {
    error(e.message, 'patient-form-error');
  } finally {
    $('save-patient').disabled = false;
  }
}

function renderPatientLinkList() {
  const {records, selected, saving} = patientLink;
  const keyword = $('patient-link-search').value.trim().toLowerCase();
  const matches = records?.filter(patient => `${patient.name} ${patient.complaint}`.toLowerCase().includes(keyword));
  $('patient-link-list').innerHTML = matches?.length ? matches.map(patient => {
    const active = patient.id === selected;
    const summary = [patientAgeSex(patient), patient.complaint].filter(Boolean).join(' · ');
    return `<button type="button" class="patient-list-item" data-link-patient="${esc(patient.id)}" aria-pressed="${active}" ${saving ? 'disabled' : ''}>
      <span class="patient-list-icon">${icon('patient')}</span><span class="patient-list-copy"><strong>${esc(patient.name)}</strong><small>${esc(summary || '档案 ' + patient.id.slice(-6))}</small></span>
      ${icon('check')}</button>`;
  }).join('') : `<p class="patient-list-empty">${!matches ? '正在读取档案…' : !records.length ? '暂无在管患者' : '没有匹配的患者'}</p>`;
  $('save-patient-link').disabled = saving || !selected;
}

async function openPatientLink() {
  const session = state.activeConversation;
  if (state.view !== 'chat' || !session?.turns.length || session.patientId) return;
  const link = {session, records: null, selected: null, saving: false, controller: new AbortController()};
  patientLink = link;
  $('patient-link-summary').textContent = `将本会话的 ${session.turns.length} 轮提问、已有回答和病例依据保存到档案。`;
  $('patient-link-search').value = '';
  error('', 'patient-link-error');
  renderPatientLinkList();
  $('patient-link-dialog').showModal();
  try {
    const {patients} = await api('/api/patients', null, link.controller.signal);
    link.records = patients.filter(patient => !patient.archived);
  } catch (e) {
    link.records = [];
    if (patientLink === link) error(e.message, 'patient-link-error');
  }
  if (patientLink === link) renderPatientLinkList();
}

function closePatientLink() {
  if (!patientLink || patientLink.saving) return;
  patientLink.controller.abort();
  patientLink = null;
  $('patient-link-dialog').close();
}

async function savePatientLink(event) {
  event.preventDefault();
  if (!patientLink?.selected || patientLink.saving) return;
  const link = patientLink;
  link.saving = true;
  $('patient-link-search').disabled = true;
  $('new-patient-link').disabled = true;
  error('', 'patient-link-error');
  renderPatientLinkList();
  let saved = false;
  try {
    await linkPatientSession(link.session, {patient_id: link.selected});
    saved = true;
  } catch (e) {
    error(e.message, 'patient-link-error');
  } finally {
    link.saving = false;
    $('patient-link-search').disabled = false;
    $('new-patient-link').disabled = false;
    if (saved) closePatientLink();
    else renderPatientLinkList();
  }
}

async function linkPatientSession(session, target) {
  const turns = session.turns.map(({id, payload, result, answer}) => ({id, payload, result, answer}));
  const pendingAnswers = new Map(turns.map(({id, answer}) => [id, answer]));
  const patient = await api('/api/patients/attach', {session_id: session.id, turns, ...target});
  session.patientId = patient.id;
  patientState.records = [patient, ...patientState.records.filter(item => item.id !== patient.id)];
  if (session === state.activeConversation) {
    patientState.bound = patient;
    renderActivePatient();
    renderConversation();
    renderHistory();
  }
  // A search or answer may have finished after the request took its snapshot.
  for (const turn of session.turns) {
    if (turn.answer !== pendingAnswers.get(turn.id)) await persistPatientTurn(session, turn);
  }
  toast(`已将问答保存到「${patient.name}」`);
}

async function togglePatientArchive(patient, button) {
  button.disabled = true;
  error('', 'patients-error');
  try {
    const updated = await api('/api/patients/status', {id: patient.id, archived: !patient.archived});
    patientState.filter = updated.archived ? 'archived' : 'active';
    await loadPatients(updated.id);
  } catch (e) {
    error(e.message, 'patients-error');
    button.disabled = false;
  }
}

async function openPatientSession(sessionId, button) {
  const patient = patientState.detail?.patient;
  if (!patient) return;
  const request = patientState.request;
  button.disabled = true;
  error('', 'patients-error');
  try {
    const query = new URLSearchParams({patient_id: patient.id, session_id: sessionId});
    let session = await api('/api/patients/session?' + query);
    if (state.view !== 'patients' || request !== patientState.request) return;
    const cached = state.conversations.find(item => item.id === session.id);
    if (cached?.turns.some(turn => turn.saveError || turn.saving)) session = cached;
    else state.conversations = [session, ...state.conversations.filter(item => item.id !== session.id)];
    restoreHistory(session.id);
  } catch (e) {
    if (request === patientState.request) error(e.message, 'patients-error');
  } finally {
    button.disabled = false;
  }
}

function renderActivePatient() {
  const patient = state.view === 'chat' ? patientState.bound : null;
  const bar = $('active-patient');
  bar.classList.toggle('hidden', !patient);
  const archived = Boolean(patient?.archived);
  $('query-form').classList.toggle('hidden', archived);
  $('query-view').classList.toggle('patient-linked', Boolean(patient));
  if (!patient) return;
  bar.innerHTML = `${icon('patient')}<div><strong>${esc(patient.name)}</strong><span>${esc(patientAgeSex(patient))}</span>
    <p>${archived ? '患者已归档，恢复后可继续问答。' : '当前问答保存至此患者档案。'}</p></div>
    <button class="patient-secondary" type="button" data-patient-action="back">查看档案</button>`;
}

async function persistPatientTurn(session, turn) {
  if (!session?.patientId || turn.saving) return;
  const earlierTurns = session.turns.slice(0, session.turns.indexOf(turn));
  if (earlierTurns.some(item => item.saveError || item.saving)) {
    turn.saveError = '此前还有问答等待保存。';
    if (session === state.activeConversation) renderPatientSaveStatus();
    return;
  }
  turn.saving = true;
  try {
    const {payload, result, answer} = turn;
    await api('/api/patients/turn', {patient_id: session.patientId, session_id: session.id, turn_id: turn.id,
      turn: {payload, result, answer}});
    turn.saveError = '';
  } catch (e) {
    turn.saveError = e.message;
  } finally {
    turn.saving = false;
  }
  if (session === state.activeConversation) renderPatientSaveStatus();
}

function renderPatientSaveStatus() {
  const status = $('patient-save-status');
  const failed = state.view === 'chat' && state.activeConversation?.turns.some(turn => turn.saveError);
  status.classList.toggle('hidden', !failed);
  if (failed) status.innerHTML = '部分问答尚未保存到患者档案。 <button type="button" class="patient-secondary" data-patient-action="retry">重试保存</button>';
}

function resetPatientConnection() {
  patientState.request++;
  Object.assign(patientState, {records: [], selected: null, detail: null, bound: null, loading: false, filter: 'active'});
  state.conversations = state.conversations.filter(session => !session.patientId);
  if (state.activeConversation?.patientId || state.view === 'chat') {
    cancelRequest();
    state.activeConversation = null;
    fillQuestion();
    showTurn(null);
  }
  renderHistory();
}

$('patient-search').addEventListener('input', renderPatientList);
$('patient-record-form').addEventListener('submit', savePatient);
$('patient-link-form').addEventListener('submit', savePatientLink);
$('patient-link-search').addEventListener('input', () => {
  if (!patientLink) return;
  patientLink.selected = null;
  renderPatientLinkList();
});
$('patient-link-dialog').addEventListener('cancel', event => {
  event.preventDefault();
  closePatientLink();
});
$('patient-dialog').addEventListener('cancel', event => {
  if ($('save-patient').disabled) event.preventDefault();
});
document.addEventListener('click', async event => {
  const choice = event.target.closest('[data-link-patient]');
  if (choice && patientLink && !patientLink.saving) {
    patientLink.selected = choice.dataset.linkPatient;
    for (const option of $('patient-link-list').querySelectorAll('[data-link-patient]')) {
      const selected = option === choice;
      option.setAttribute('aria-pressed', String(selected));
    }
    $('save-patient-link').disabled = false;
  }
  const row = event.target.closest('[data-patient-id]');
  if (row) selectPatient(row.dataset.patientId);
  const filter = event.target.closest('[data-patient-filter]');
  if (filter) {
    patientState.filter = filter.dataset.patientFilter;
    loadPatients(null);
  }
  const session = event.target.closest('[data-patient-session]');
  if (session) openPatientSession(session.dataset.patientSession, session);
  const button = event.target.closest('[data-patient-action]');
  if (!button) return;
  const patient = patientState.detail?.patient;
  switch (button.dataset.patientAction) {
    case 'add': editPatient(); break;
    case 'link': openPatientLink(); break;
    case 'close-link': closePatientLink(); break;
    case 'link-new': {
      if (!patientLink || patientLink.saving) break;
      const {session} = patientLink;
      const {age, sex} = session.turns.at(-1).result.profile;
      closePatientLink();
      editPatient({age: Number.isInteger(age) && age >= 0 && age <= 120 ? age : null, sex}, session);
      break;
    }
    case 'edit': if (patient) editPatient(patient); break;
    case 'close': if (!$('save-patient').disabled) $('patient-dialog').close(); break;
    case 'ask': if (patient && !patient.archived) newChat(patient); break;
    case 'archive': if (patient) togglePatientArchive(patient, button); break;
    case 'back':
      patientState.selected = patientState.bound?.id || null;
      patientState.filter = patientState.bound?.archived ? 'archived' : 'active';
      changeView('patients');
      break;
    case 'retry': {
      const activeSession = state.activeConversation;
      if (!activeSession) break;
      button.disabled = true;
      for (const turn of activeSession.turns.filter(turn => turn.saveError)) await persistPatientTurn(activeSession, turn);
      button.disabled = false;
      break;
    }
  }
});
