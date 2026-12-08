"""Patient profiles and their conversations, kept apart from the case index."""
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5


def record_id(value):
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise ValueError('记录编号无效。') from None


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


SCHEMA = '''
CREATE TABLE IF NOT EXISTS patients (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, age INTEGER, sex TEXT NOT NULL,
    complaint TEXT NOT NULL, notes TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS patient_sessions (
    id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
    title TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS patient_sessions_by_patient ON patient_sessions(patient_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS patient_turns (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES patient_sessions(id),
    position INTEGER NOT NULL, snapshot TEXT NOT NULL, UNIQUE(session_id, position)
);
'''


class PatientStore:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            db.executescript(SCHEMA)
            with db:
                yield db

    def all(self):
        with self.connection() as db:
            rows = db.execute('''SELECT p.*, (SELECT count(*) FROM patient_sessions s
                                WHERE s.patient_id = p.id) AS session_count
                                FROM patients p ORDER BY archived, updated_at DESC''')
            return [dict(row) for row in rows]

    def get(self, patient_id):
        with self.connection() as db:
            return self.find(db, record_id(patient_id))

    @staticmethod
    def find(db, patient_id):
        row = db.execute('SELECT * FROM patients WHERE id = ?', (patient_id,)).fetchone()
        if row is None:
            raise KeyError('未找到患者档案。')
        return dict(row)

    def detail(self, patient_id):
        with self.connection() as db:
            patient = self.find(db, record_id(patient_id))
            rows = db.execute('''SELECT s.id, s.title, s.updated_at,
                                (SELECT count(*) FROM patient_turns t WHERE t.session_id = s.id) AS turn_count
                                FROM patient_sessions s WHERE s.patient_id = ? ORDER BY s.updated_at DESC''',
                              (patient['id'],))
            return {'patient': patient, 'sessions': [dict(row) for row in rows]}

    @staticmethod
    def profile_values(payload):
        fields = {}
        for field, limit in [('name', 40), ('complaint', 160), ('notes', 1200)]:
            value = payload.get(field, '')
            if not isinstance(value, str) or len(value.strip()) > limit:
                raise ValueError('档案字段格式无效或超过长度限制。')
            fields[field] = value.strip()
        if not fields['name']:
            raise ValueError('请填写患者代称。')
        age = payload.get('age')
        if age is not None and (type(age) is not int or not 0 <= age <= 120):
            raise ValueError('年龄需为 0 到 120 的整数。')
        sex = payload.get('sex', '')
        if sex not in ('', '男', '女'):
            raise ValueError('性别字段无效。')
        return fields['name'], age, sex, fields['complaint'], fields['notes']

    @staticmethod
    def insert_patient(db, patient_id, values, now):
        db.execute('''INSERT INTO patients(id, name, age, sex, complaint, notes, created_at, updated_at)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', (patient_id, *values, now, now))

    def save(self, payload):
        values = self.profile_values(payload)
        now = timestamp()
        patient_id = record_id(payload['id']) if payload.get('id') else str(uuid4())
        with self.connection() as db:
            if payload.get('id'):
                changed = db.execute('''UPDATE patients SET name=?, age=?, sex=?, complaint=?, notes=?, updated_at=?
                                      WHERE id=?''', (*values, now, patient_id))
                if not changed.rowcount:
                    raise KeyError('未找到患者档案。')
            else:
                self.insert_patient(db, patient_id, values, now)
            return self.find(db, patient_id)

    def archive(self, patient_id, archived):
        if type(archived) is not bool:
            raise ValueError('归档状态无效。')
        patient_id = record_id(patient_id)
        with self.connection() as db:
            db.execute('UPDATE patients SET archived=?, updated_at=? WHERE id=?', (archived, timestamp(), patient_id))
            return self.find(db, patient_id)

    def session(self, patient_id, session_id):
        patient_id, session_id = record_id(patient_id), record_id(session_id)
        with self.connection() as db:
            if not db.execute('SELECT 1 FROM patient_sessions WHERE id=? AND patient_id=?',
                              (session_id, patient_id)).fetchone():
                raise KeyError('未找到该患者的会话。')
            rows = db.execute('SELECT id, snapshot FROM patient_turns WHERE session_id=? ORDER BY position',
                              (session_id,))
            return {'id': session_id, 'patientId': patient_id,
                    'turns': [{'id': row['id'], **json.loads(row['snapshot'])} for row in rows]}

    @staticmethod
    def turn_snapshot(turn):
        if not isinstance(turn, dict) or not isinstance(turn.get('payload'), dict):
            raise ValueError('会话记录无效。')
        question = turn['payload'].get('query')
        result = turn.get('result')
        answer = turn.get('answer')
        if not isinstance(question, str) or not question.strip() or len(question) > 5000:
            raise ValueError('会话问题无效。')
        if not isinstance(result, dict) or not isinstance(result.get('cases'), list):
            raise ValueError('会话检索结果无效。')
        if answer is not None and (not isinstance(answer, dict) or not isinstance(answer.get('text'), str)):
            raise ValueError('会话回答无效。')
        return {'payload': {key: turn['payload'].get(key) for key in
                            ('query', 'age', 'sex', 'duration', 'include_replies', 'online')},
                'result': result, 'answer': answer}

    def attach_session(self, payload):
        session_id = record_id(payload.get('session_id'))
        patient_id, new_patient = payload.get('patient_id'), payload.get('patient')
        if (patient_id is None) == (new_patient is None):
            raise ValueError('请选择已有患者或新建患者。')
        if new_patient is not None:
            if not isinstance(new_patient, dict):
                raise ValueError('档案字段格式无效。')
            values = self.profile_values(new_patient)
            # The same session and new-patient request can be retried after a lost response.
            patient_id = str(uuid5(NAMESPACE_URL, f'clinical-case-agent/patient/{session_id}'))
        else:
            patient_id = record_id(patient_id)
        turns = payload.get('turns')
        if not isinstance(turns, list) or not turns:
            raise ValueError('请先提交临床问题。')
        snapshots = []
        seen = set()
        for turn in turns:
            snapshot = self.turn_snapshot(turn)
            turn_id = record_id(turn.get('id'))
            if turn_id in seen:
                raise ValueError('会话包含重复的问答记录。')
            seen.add(turn_id)
            snapshots.append((turn_id, snapshot))

        now = timestamp()
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT patient_id FROM patient_sessions WHERE id=?', (session_id,)).fetchone()
            if existing and existing['patient_id'] != patient_id:
                raise ValueError('该会话已关联其他患者。')
            if not existing and new_patient is not None:
                self.insert_patient(db, patient_id, values, now)
            patient = self.find(db, patient_id)
            if patient['archived']:
                raise ValueError('患者已归档，恢复后可保存问答。')
            if not existing:
                title = snapshots[0][1]['payload']['query'][:80]
                db.execute('INSERT INTO patient_sessions VALUES (?, ?, ?, ?)', (session_id, patient_id, title, now))
            for turn_id, snapshot in snapshots:
                self.write_turn(db, session_id, turn_id, snapshot, preserve_answer=bool(existing))
            self.touch_session(db, patient_id, session_id, now)
            patient['updated_at'] = now
            return patient

    def save_turn(self, payload):
        patient_id = record_id(payload.get('patient_id'))
        session_id = record_id(payload.get('session_id'))
        turn_id = record_id(payload.get('turn_id'))
        snapshot = self.turn_snapshot(payload.get('turn'))
        question = snapshot['payload']['query']
        now = timestamp()
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if self.find(db, patient_id)['archived']:
                raise ValueError('患者已归档，恢复后可继续问答。')
            db.execute('INSERT INTO patient_sessions VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING',
                       (session_id, patient_id, question[:80], now))
            if not db.execute('SELECT 1 FROM patient_sessions WHERE id=? AND patient_id=?',
                              (session_id, patient_id)).fetchone():
                raise KeyError('未找到该患者的会话。')
            if self.write_turn(db, session_id, turn_id, snapshot):
                self.touch_session(db, patient_id, session_id, now)
            return {'saved': True}

    @staticmethod
    def write_turn(db, session_id, turn_id, snapshot, preserve_answer=False):
        existing = db.execute('SELECT session_id, snapshot FROM patient_turns WHERE id=?', (turn_id,)).fetchone()
        if existing:
            if existing['session_id'] != session_id:
                raise KeyError('问答记录不属于该会话。')
            if (preserve_answer or not snapshot['answer']) and json.loads(existing['snapshot']).get('answer'):
                return False
            db.execute('UPDATE patient_turns SET snapshot=? WHERE id=?',
                       (json.dumps(snapshot, ensure_ascii=False), turn_id))
        else:
            db.execute('''INSERT INTO patient_turns SELECT ?, ?, coalesce(max(position), 0)+1, ?
                          FROM patient_turns WHERE session_id=?''',
                       (turn_id, session_id, json.dumps(snapshot, ensure_ascii=False), session_id))
        return True

    @staticmethod
    def touch_session(db, patient_id, session_id, now):
        db.execute('UPDATE patient_sessions SET updated_at=? WHERE id=?', (now, session_id))
        db.execute('UPDATE patients SET updated_at=? WHERE id=?', (now, patient_id))
