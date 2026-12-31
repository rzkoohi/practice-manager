"""SQLite database: schema, seed data and all data-access logic.

All dates are stored as Gregorian ISO strings (YYYY-MM-DD) and times as
HH:MM. Jalali conversion happens only at display time (see jalali.py).
"""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from .security import hash_password

DEFAULT_ADMIN_USER = 'admin'
DEFAULT_ADMIN_PASSWORD = 'abcd/1234'

FIELD_TYPES = ('short_text', 'long_text', 'number', 'date',
               'dropdown', 'checkbox', 'multiselect')
SESSION_STATUSES = ('scheduled', 'completed', 'cancelled', 'no_show',
                    'rescheduled')
PAYMENT_STATUSES = ('unpaid', 'partial', 'paid')
PAYMENT_METHODS = ('cash', 'card', 'transfer', 'other')
PERSONAL_CATEGORIES = ('personal_meeting', 'doctor_appointment', 'holiday',
                       'administrative', 'other')

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chat_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#8a8a8a'
);

CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    phone TEXT DEFAULT '',
    birth_date TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    weekly_day INTEGER,             -- Iranian week: 0=Saturday .. 6=Friday, NULL = none
    weekly_time TEXT DEFAULT '',    -- HH:MM
    session_duration INTEGER DEFAULT 50,   -- minutes
    session_price INTEGER DEFAULT 0,       -- smallest currency unit
    payment_preference TEXT DEFAULT '',
    registration_date TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS patient_tags (
    patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (patient_id, tag_id)
);

CREATE TABLE IF NOT EXISTS custom_field_definitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL CHECK (entity IN ('patient', 'session')),
    label TEXT NOT NULL,
    field_type TEXT NOT NULL,
    options TEXT NOT NULL DEFAULT '[]',   -- JSON list for dropdown/multiselect
    position INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    removed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS patient_custom_values (
    field_id INTEGER NOT NULL REFERENCES custom_field_definitions(id),
    patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    value TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (field_id, patient_id)
);

CREATE TABLE IF NOT EXISTS session_custom_values (
    field_id INTEGER NOT NULL REFERENCES custom_field_definitions(id),
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    value TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (field_id, session_id)
);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
    start_time TEXT NOT NULL,        -- HH:MM
    duration INTEGER NOT NULL DEFAULT 50,
    active_from TEXT NOT NULL,       -- ISO date, inclusive
    active_until TEXT DEFAULT '',    -- ISO date, inclusive ('' = open)
    description TEXT DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS appointment_exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    exception_date TEXT NOT NULL,    -- ISO date
    action TEXT NOT NULL CHECK (action IN ('cancelled', 'rescheduled')),
    new_date TEXT DEFAULT '',
    new_time TEXT DEFAULT '',
    note TEXT DEFAULT '',
    UNIQUE (appointment_id, exception_date)
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    appointment_id INTEGER REFERENCES appointments(id) ON DELETE SET NULL,
    session_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    duration INTEGER NOT NULL DEFAULT 50,
    status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (status IN ('scheduled','completed','cancelled','no_show','rescheduled')),
    notes TEXT DEFAULT '',
    partner_notes TEXT DEFAULT '',
    amount_charged INTEGER NOT NULL DEFAULT 0,   -- smallest currency unit
    is_paid INTEGER NOT NULL DEFAULT 0,
    payment_method TEXT NOT NULL DEFAULT '',
    payment_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL,          -- smallest currency unit, > 0
    payment_date TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'other',
    description TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS personal_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    duration INTEGER NOT NULL DEFAULT 60,
    description TEXT DEFAULT '',
    category TEXT NOT NULL DEFAULT 'other',
    repeat_weekly INTEGER NOT NULL DEFAULT 0,
    repeat_until TEXT DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_sessions_patient ON sessions(patient_id);
CREATE INDEX IF NOT EXISTS idx_sessions_date ON sessions(session_date);
CREATE INDEX IF NOT EXISTS idx_appointments_day ON appointments(day_of_week);
CREATE INDEX IF NOT EXISTS idx_personal_date ON personal_events(event_date);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self):
        """Add columns introduced after the first release (idempotent)."""
        cols = {r['name'] for r in self._conn.execute('PRAGMA table_info(sessions)')}
        if 'payment_method' not in cols:
            self._conn.execute(
                "ALTER TABLE sessions ADD COLUMN payment_method TEXT NOT NULL DEFAULT ''")
        if 'payment_date' not in cols:
            self._conn.execute(
                "ALTER TABLE sessions ADD COLUMN payment_date TEXT NOT NULL DEFAULT ''")
        # Chat conversations: older databases predate the conversation table.
        msg_cols = {r['name'] for r in self._conn.execute('PRAGMA table_info(chat_messages)')}
        if msg_cols and 'conversation_id' not in msg_cols:
            self._conn.execute(
                'ALTER TABLE chat_messages ADD COLUMN conversation_id INTEGER')
            # Fold any legacy messages into a single "history" conversation.
            self._conn.execute(
                "INSERT INTO chat_conversations (id, title) VALUES (1, 'Chat history')")
            self._conn.execute(
                'UPDATE chat_messages SET conversation_id = 1 '
                'WHERE conversation_id IS NULL')

    @contextmanager
    def tx(self):
        """Transaction context: commit on success, rollback on error."""
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def query(self, sql, args=()):
        return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def query_one(self, sql, args=()):
        r = self._conn.execute(sql, args).fetchone()
        return dict(r) if r else None

    def execute(self, sql, args=()):
        with self.tx() as conn:
            cur = conn.execute(sql, args)
            return cur.lastrowid

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_setting(self, key, default=''):
        row = self.query_one('SELECT value FROM settings WHERE key = ?', (key,))
        return row['value'] if row else default

    def set_setting(self, key, value):
        self.execute(
            'INSERT INTO settings(key, value) VALUES(?, ?) '
            'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
            (key, str(value)))

    # ------------------------------------------------------------------
    # Seed / bootstrap
    # ------------------------------------------------------------------
    def seed_if_empty(self):
        if self.query_one('SELECT id FROM users LIMIT 1'):
            return
        with self.tx() as conn:
            conn.execute('INSERT INTO users(username, password_hash) VALUES(?, ?)',
                         (DEFAULT_ADMIN_USER, hash_password(DEFAULT_ADMIN_PASSWORD)))
            defaults = {
                'language': 'en',
                'default_session_duration': '50',
                'default_payment_method': 'transfer',
                'currency': 'IRT',
                'currency_unit': 'toman',
            }
            for k, v in defaults.items():
                conn.execute('INSERT INTO settings(key, value) VALUES(?, ?)', (k, v))

    def change_password(self, user_id: int, new_password: str):
        self.execute('UPDATE users SET password_hash = ? WHERE id = ?',
                     (hash_password(new_password), user_id))

    def verify_login(self, username: str, password: str):
        row = self.query_one('SELECT * FROM users WHERE username = ?', (username,))
        if row and _verify_password_safe(password, row['password_hash']):
            return row['id']
        return None

    # ------------------------------------------------------------------
    # Tags
    # ------------------------------------------------------------------
    # -- AI credentials (ai_cred file next to the database) --------------
    @property
    def ai_cred_path(self):
        return os.path.join(os.path.dirname(os.path.abspath(self.path)),
                            'ai_cred')

    def load_ai_cred(self) -> dict:
        """Read server_url / api_key / model from the ai_cred file."""
        try:
            with open(self.ai_cred_path, encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_ai_cred(self, server_url: str, api_key: str, model: str):
        # Preserve any extra sections (e.g. 'asr') already in the file.
        data = {}
        try:
            with open(self.ai_cred_path, encoding='utf-8') as f:
                old = json.load(f)
            if isinstance(old, dict):
                data = old
        except (OSError, ValueError):
            pass
        data.update({'server_url': server_url, 'api_key': api_key,
                     'model': model})
        with open(self.ai_cred_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        try:
            os.chmod(self.ai_cred_path, 0o600)
        except OSError:
            pass

    # -- ASR (voice-to-text) credentials, stored in the 'asr' section of
    # the same ai_cred file -------------------------------------------------
    def load_asr_cred(self) -> dict:
        """Read the asr section (server_url / api_key / model)."""
        cred = self.load_ai_cred()
        asr = cred.get('asr')
        return asr if isinstance(asr, dict) else {}

    def save_asr_cred(self, server_url: str, api_key: str, model: str):
        """Write the asr section, preserving the top-level LLM credentials."""
        data = {}
        try:
            with open(self.ai_cred_path, encoding='utf-8') as f:
                old = json.load(f)
            if isinstance(old, dict):
                data = old
        except (OSError, ValueError):
            pass
        data['asr'] = {'server_url': server_url, 'api_key': api_key,
                       'model': model}
        with open(self.ai_cred_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        try:
            os.chmod(self.ai_cred_path, 0o600)
        except OSError:
            pass

    # -- AI chat ---------------------------------------------------------
    def list_chat_messages(self, conversation_id=None, limit: int = 200):
        if conversation_id is None:
            rows = self.query(
                'SELECT id, role, content, created_at FROM chat_messages '
                'ORDER BY id DESC LIMIT ?', (limit,))
            return list(reversed(rows))
        rows = self.query(
            'SELECT id, role, content, created_at FROM chat_messages '
            'WHERE conversation_id = ? ORDER BY id LIMIT ?',
            (conversation_id, limit))
        return rows

    def add_chat_message(self, role: str, content: str, conversation_id=None):
        self.execute(
            'INSERT INTO chat_messages (role, content, conversation_id) '
            'VALUES (?, ?, ?)', (role, content, conversation_id))

    def clear_chat_history(self):
        self.execute('DELETE FROM chat_messages')
        self.execute('DELETE FROM chat_conversations')

    # -- Chat conversations ----------------------------------------------
    def create_conversation(self, title: str = '') -> int:
        return self.execute(
            'INSERT INTO chat_conversations (title) VALUES (?)', (title,))

    def list_conversations(self):
        """Conversations newest-first, each with a short preview."""
        return self.query(
            'SELECT c.id, c.title, c.created_at, c.updated_at, '
            '(SELECT COUNT(*) FROM chat_messages m '
            '  WHERE m.conversation_id = c.id) AS message_count, '
            '(SELECT m2.content FROM chat_messages m2 '
            '  WHERE m2.conversation_id = c.id ORDER BY m2.id DESC LIMIT 1) '
            '  AS last_message '
            'FROM chat_conversations c ORDER BY c.updated_at DESC')

    def get_conversation(self, cid):
        return self.query_one(
            'SELECT id, title, created_at, updated_at '
            'FROM chat_conversations WHERE id = ?', (cid,))

    def rename_conversation(self, cid, title):
        self.execute('UPDATE chat_conversations SET title = ? WHERE id = ?',
                     (title, cid))

    def delete_conversation(self, cid):
        self.execute('DELETE FROM chat_messages WHERE conversation_id = ?',
                     (cid,))
        self.execute('DELETE FROM chat_conversations WHERE id = ?', (cid,))

    def touch_conversation(self, cid):
        self.execute(
            "UPDATE chat_conversations SET updated_at = datetime('now') "
            'WHERE id = ?', (cid,))

    def list_tags(self):
        return self.query('SELECT * FROM tags ORDER BY name')

    def create_tag(self, name, color):
        if not _is_safe_color(color):
            raise ValueError('invalid tag color')
        return self.execute('INSERT INTO tags(name, color) VALUES(?, ?)',
                            (name.strip(), color))

    def update_tag(self, tag_id, name=None, color=None):
        tag = self.query_one('SELECT * FROM tags WHERE id = ?', (tag_id,))
        if not tag:
            return False
        if color is not None and not _is_safe_color(color):
            raise ValueError('invalid tag color')
        self.execute('UPDATE tags SET name = ?, color = ? WHERE id = ?',
                     (name if name is not None else tag['name'],
                      color if color is not None else tag['color'], tag_id))
        return True

    def delete_tag(self, tag_id):
        # Only removes the tag association; patients/sessions keep their data.
        self.execute('DELETE FROM tags WHERE id = ?', (tag_id,))

    # ------------------------------------------------------------------
    # Patients
    # ------------------------------------------------------------------
    PATIENT_FIELDS = ('full_name', 'phone', 'birth_date', 'notes', 'weekly_day',
                      'weekly_time', 'session_duration', 'session_price',
                      'payment_preference')

    def create_patient(self, data: dict) -> int:
        if not (data.get('full_name') or '').strip():
            raise ValueError('full_name is required')
        if int(data.get('session_price') or 0) < 0:
            raise ValueError('session_price must not be negative')
        if int(data.get('session_duration') or 0) < 0:
            raise ValueError('session_duration must not be negative')
        cols = ['full_name', 'registration_date']
        vals = [data['full_name'].strip(), date.today().isoformat()]
        for f in self.PATIENT_FIELDS:
            if f == 'full_name':
                continue
            if f in data:
                cols.append(f)
                vals.append(data[f])
        placeholders = ', '.join('?' * len(cols))
        pid = self.execute(
            'INSERT INTO patients({}) VALUES({})'.format(', '.join(cols), placeholders),
            vals)
        self._set_patient_tags(pid, data.get('tags'))
        self._set_custom_values('patient', pid, data.get('custom_fields'))
        return pid

    def update_patient(self, pid: int, data: dict):
        patient = self.query_one('SELECT * FROM patients WHERE id = ?', (pid,))
        if not patient:
            return False
        sets, vals = [], []
        for f in ('full_name', 'phone', 'birth_date', 'notes', 'weekly_day',
                  'weekly_time', 'session_duration', 'session_price',
                  'payment_preference'):
            if f in data:
                if f in ('session_price', 'session_duration') and int(data[f] or 0) < 0:
                    raise ValueError('{} must not be negative'.format(f))
                sets.append('{} = ?'.format(f))
                vals.append(data[f])
        if sets:
            vals.append(pid)
            self.execute('UPDATE patients SET {} WHERE id = ?'.format(', '.join(sets)), vals)
        if 'tags' in data:
            self._set_patient_tags(pid, data['tags'])
        if 'custom_fields' in data:
            self._set_custom_values('patient', pid, data['custom_fields'])
        return True

    def archive_patient(self, pid, archived=True):
        self.execute('UPDATE patients SET archived = ? WHERE id = ?',
                     (1 if archived else 0, pid))

    def list_patients(self, search=None, tag_id=None, include_archived=False):
        sql = ('SELECT p.*, '
               ' (SELECT COUNT(*) FROM sessions s WHERE s.patient_id = p.id) AS session_count '
               'FROM patients p WHERE 1=1')
        args = []
        if not include_archived:
            sql += ' AND p.archived = 0'
        if search:
            sql += ' AND p.full_name LIKE ?'
            args.append('%' + search + '%')
        if tag_id:
            sql += ' AND p.id IN (SELECT patient_id FROM patient_tags WHERE tag_id = ?)'
            args.append(tag_id)
        sql += ' ORDER BY p.full_name'
        patients = self.query(sql, args)
        for p in patients:
            p['tags'] = self._patient_tags(p['id'])
            p['custom_values'] = self._custom_values('patient', p['id'])
            p['outstanding'] = self.patient_outstanding(p['id'])
            p['last_session_date'] = self.query_one(
                "SELECT MAX(session_date) AS d FROM sessions "
                "WHERE patient_id = ? AND status = 'completed'", (p['id'],))['d']
            p['next_appointment'] = self.next_appointment_for(p['id'])
        return patients

    def get_patient(self, pid):
        p = self.query_one('SELECT * FROM patients WHERE id = ?', (pid,))
        if not p:
            return None
        p['tags'] = self._patient_tags(pid)
        p['custom_values'] = self._custom_values('patient', pid)
        p['outstanding'] = self.patient_outstanding(pid)
        p['last_session_date'] = self.query_one(
            "SELECT MAX(session_date) AS d FROM sessions "
            "WHERE patient_id = ? AND status = 'completed'", (pid,))['d']
        p['next_appointment'] = self.next_appointment_for(pid)
        return p

    def _patient_tags(self, pid):
        return self.query(
            'SELECT t.* FROM tags t JOIN patient_tags pt ON pt.tag_id = t.id '
            'WHERE pt.patient_id = ? ORDER BY t.name', (pid,))

    def _set_patient_tags(self, pid, tags):
        if tags is None:
            return
        with self.tx() as conn:
            conn.execute('DELETE FROM patient_tags WHERE patient_id = ?', (pid,))
            for tag in tags:
                conn.execute(
                    'INSERT OR IGNORE INTO patient_tags(patient_id, tag_id) '
                    'VALUES(?, ?)', (pid, tag if isinstance(tag, int) else tag['id']))

    # ------------------------------------------------------------------
    # Custom fields
    # ------------------------------------------------------------------
    def list_field_definitions(self, entity=None, include_removed=False):
        sql = 'SELECT * FROM custom_field_definitions WHERE 1=1'
        args = []
        if entity:
            sql += ' AND entity = ?'
            args.append(entity)
        if not include_removed:
            sql += ' AND removed = 0'
        sql += ' ORDER BY position, id'
        return self.query(sql, args)

    def create_field_definition(self, entity, label, field_type,
                                options=None, position=None):
        if field_type not in FIELD_TYPES:
            raise ValueError('invalid field type')
        if position is None:
            row = self.query_one(
                'SELECT COALESCE(MAX(position), 0) + 1 AS p FROM custom_field_definitions '
                'WHERE entity = ? AND removed = 0', (entity,))
            position = row['p']
        return self.execute(
            'INSERT INTO custom_field_definitions(entity, label, field_type, options, position) '
            'VALUES(?, ?, ?, ?, ?)',
            (entity, label.strip(), field_type, json.dumps(options or []), position))

    def update_field_definition(self, fid, data: dict):
        f = self.query_one('SELECT * FROM custom_field_definitions WHERE id = ?', (fid,))
        if not f:
            return False
        new_type = data.get('field_type', f['field_type'])
        if new_type not in FIELD_TYPES:
            raise ValueError('invalid field type')
        if new_type != f['field_type'] and f['field_type'] not in ('short_text', 'long_text') \
                and new_type not in ('short_text', 'long_text'):
            # Changing type between structured types could corrupt stored values.
            raise ValueError('field type change not safe; values already stored')
        sets, vals = ['label = ?', 'field_type = ?', 'hidden = ?', 'position = ?'], [
            data.get('label', f['label']), new_type,
            1 if data.get('hidden') else 0,
            data.get('position', f['position'])]
        if 'options' in data:
            sets.append('options = ?')
            vals.append(json.dumps(data['options'] or []))
        vals.append(fid)
        self.execute('UPDATE custom_field_definitions SET {} WHERE id = ?'.format(
            ', '.join(sets)), vals)
        return True

    def delete_field_definition(self, fid, mode='archive'):
        """mode='archive' keeps historical values (field marked removed);
        mode='purge' deletes the field and its stored values (explicit decision)."""
        f = self.query_one('SELECT * FROM custom_field_definitions WHERE id = ?', (fid,))
        if not f:
            return False
        if mode == 'purge':
            table = ('patient_custom_values' if f['entity'] == 'patient'
                     else 'session_custom_values')
            with self.tx() as conn:
                conn.execute('DELETE FROM {} WHERE field_id = ?'.format(table), (fid,))
                conn.execute('DELETE FROM custom_field_definitions WHERE id = ?', (fid,))
        else:
            self.execute('UPDATE custom_field_definitions SET removed = 1 WHERE id = ?', (fid,))
        return True

    def reorder_field_definitions(self, entity, ordered_ids):
        with self.tx() as conn:
            for i, fid in enumerate(ordered_ids):
                conn.execute(
                    'UPDATE custom_field_definitions SET position = ? '
                    'WHERE id = ? AND entity = ?', (i, fid, entity))

    def _custom_values(self, entity, owner_id):
        table = ('patient_custom_values' if entity == 'patient'
                 else 'session_custom_values')
        col = 'patient_id' if entity == 'patient' else 'session_id'
        return {str(r['field_id']): r['value'] for r in self.query(
            'SELECT field_id, value FROM {} WHERE {} = ?'.format(table, col), (owner_id,))}

    def _set_custom_values(self, entity, owner_id, values):
        if values is None:
            return
        table = ('patient_custom_values' if entity == 'patient'
                 else 'session_custom_values')
        col = 'patient_id' if entity == 'patient' else 'session_id'
        with self.tx() as conn:
            for fid, value in values.items():
                conn.execute(
                    'INSERT INTO {}(field_id, {}, value) VALUES(?, ?, ?) '
                    'ON CONFLICT(field_id, {}) DO UPDATE SET value = excluded.value'.format(
                        table, col, col),
                    (int(fid), owner_id, str(value)))

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    def create_session(self, data: dict) -> int:
        for f in ('patient_id', 'session_date', 'start_time'):
            if not data.get(f):
                raise ValueError('{} is required'.format(f))
        if data.get('status', 'scheduled') not in SESSION_STATUSES:
            raise ValueError('invalid session status')
        data = {**{'status': 'scheduled'}, **data}
        if int(data.get('duration') or 0) < 0:
            raise ValueError('duration must not be negative')
        try:
            date.fromisoformat(data['session_date'])
        except (ValueError, TypeError):
            raise ValueError('invalid session_date')
        # Snapshot the price at session creation unless explicitly charged.
        amount = data.get('amount_charged')
        if amount is None:
            p = self.query_one('SELECT session_price FROM patients WHERE id = ?',
                               (data['patient_id'],))
            if not p:
                raise ValueError('patient not found')
            amount = p['session_price'] or 0
        sid = self.execute(
            'INSERT INTO sessions(patient_id, appointment_id, session_date, start_time, '
            'duration, status, notes, partner_notes, amount_charged, is_paid, '
            'payment_method, payment_date, created_at) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (data['patient_id'], data.get('appointment_id'), data['session_date'],
             data['start_time'],
             data.get('duration') or int(self.get_setting('default_session_duration', 50)),
             data['status'], data.get('notes', ''), data.get('partner_notes', ''),
             int(amount), 1 if data.get('is_paid') else 0,
             data.get('payment_method', ''), data.get('payment_date', ''),
             datetime.now().isoformat(timespec='seconds')))
        if 'custom_fields' in data:
            self._set_custom_values('session', sid, data['custom_fields'])
        return sid

    def update_session(self, sid, data: dict):
        s = self.query_one('SELECT * FROM sessions WHERE id = ?', (sid,))
        if not s:
            return False
        if data.get('status') and data['status'] not in SESSION_STATUSES:
            raise ValueError('invalid session status')
        if 'duration' in data and int(data['duration']) < 0:
            raise ValueError('duration must not be negative')
        if 'session_date' in data:
            try:
                date.fromisoformat(data['session_date'])
            except (ValueError, TypeError):
                raise ValueError('invalid session_date')
        allowed = ('session_date', 'start_time', 'duration', 'status', 'notes',
                   'partner_notes', 'amount_charged', 'is_paid', 'payment_method',
                   'payment_date', 'appointment_id')
        sets, vals = [], []
        for f in allowed:
            if f in data:
                sets.append('{} = ?'.format(f))
                vals.append(data[f])
        if sets:
            vals.append(sid)
            self.execute('UPDATE sessions SET {} WHERE id = ?'.format(', '.join(sets)), vals)
        if 'custom_fields' in data:
            self._set_custom_values('session', sid, data['custom_fields'])
        return True

    def get_session(self, sid):
        s = self.query_one(
            'SELECT s.*, p.full_name AS patient_name FROM sessions s '
            'JOIN patients p ON p.id = s.patient_id WHERE s.id = ?', (sid,))
        if not s:
            return None
        s['custom_values'] = self._custom_values('session', sid)
        return s

    def list_sessions(self, patient_id=None, from_date=None, to_date=None):
        sql = ('SELECT s.*, p.full_name AS patient_name FROM sessions s '
               'JOIN patients p ON p.id = s.patient_id WHERE 1=1')
        args = []
        if patient_id:
            sql += ' AND s.patient_id = ?'
            args.append(patient_id)
        if from_date:
            sql += ' AND s.session_date >= ?'
            args.append(from_date)
        if to_date:
            sql += ' AND s.session_date <= ?'
            args.append(to_date)
        sql += ' ORDER BY s.session_date DESC, s.start_time DESC'
        return self.query(sql, args)

    # ------------------------------------------------------------------
    # Payments
    # ------------------------------------------------------------------
    def add_payment(self, session_id, amount, payment_date=None, method='other',
                    description=''):
        s = self.query_one('SELECT * FROM sessions WHERE id = ?', (session_id,))
        if not s:
            raise ValueError('session not found')
        amount = int(amount)
        if amount <= 0:
            raise ValueError('payment amount must be positive')
        pid = self.execute(
            'INSERT INTO payments(session_id, amount, payment_date, method, description) '
            'VALUES(?, ?, ?, ?, ?)',
            (session_id, amount, payment_date or date.today().isoformat(),
             method, description))
        return pid

    def delete_payment(self, payment_id):
        self.execute('DELETE FROM payments WHERE id = ?', (payment_id,))

    def patient_outstanding(self, patient_id):
        """Totals based on the simple is_paid model (not the legacy payments table)."""
        row = self.query_one(
            "SELECT COALESCE(SUM(s.amount_charged), 0) AS charged, "
            "COALESCE(SUM(CASE WHEN s.is_paid = 1 THEN s.amount_charged ELSE 0 END), 0) AS paid "
            'FROM sessions s WHERE s.patient_id = ? AND s.status != \'cancelled\'',
            (patient_id,))
        charged, paid = row['charged'], row['paid']
        return {'charged': charged, 'paid': paid, 'outstanding': charged - paid}

    def patient_payment_history(self, patient_id):
        """Paid/unpaid history derived from sessions (simple model)."""
        return self.query(
            'SELECT s.id AS session_id, s.session_date, s.start_time, '
            's.amount_charged, s.is_paid, s.payment_method, s.payment_date '
            'FROM sessions s WHERE s.patient_id = ? AND s.status != \'cancelled\' '
            'ORDER BY s.session_date DESC, s.start_time DESC LIMIT 200',
            (patient_id,))

    def unpaid_sessions(self):
        return self.query(
            'SELECT s.*, p.full_name AS patient_name FROM sessions s '
            'JOIN patients p ON p.id = s.patient_id '
            "WHERE s.status != 'cancelled' AND s.is_paid = 0 "
            'ORDER BY s.session_date DESC')

    # ------------------------------------------------------------------
    # Recurring appointments
    # ------------------------------------------------------------------
    def create_appointment(self, data: dict) -> int:
        if not data.get('patient_id'):
            raise ValueError('patient_id is required')
        if data.get('day_of_week') is None:
            raise ValueError('day_of_week is required')
        if not 0 <= int(data['day_of_week']) <= 6:
            raise ValueError('day_of_week must be 0-6')
        if int(data.get('duration') or 0) < 0:
            raise ValueError('duration must not be negative')
        try:
            date.fromisoformat(data['active_from'])
        except (ValueError, TypeError):
            raise ValueError('invalid active_from')
        return self.execute(
            'INSERT INTO appointments(patient_id, day_of_week, start_time, duration, '
            'active_from, active_until, description) VALUES(?,?,?,?,?,?,?)',
            (data['patient_id'], int(data['day_of_week']), data['start_time'],
             int(data.get('duration') or 50), data['active_from'],
             data.get('active_until', ''), data.get('description', '')))

    def update_appointment(self, aid, data: dict):
        a = self.query_one('SELECT * FROM appointments WHERE id = ?', (aid,))
        if not a:
            return False
        sets, vals = [], []
        for f in ('day_of_week', 'start_time', 'duration', 'active_from',
                  'active_until', 'description', 'active'):
            if f in data:
                sets.append('{} = ?'.format(f))
                vals.append(data[f])
        if sets:
            vals.append(aid)
            self.execute('UPDATE appointments SET {} WHERE id = ?'.format(', '.join(sets)), vals)
        return True

    def delete_appointment(self, aid):
        self.execute('DELETE FROM appointments WHERE id = ?', (aid,))

    def list_appointments(self, include_inactive=False):
        rows = self.query(
            'SELECT a.*, p.full_name AS patient_name FROM appointments a '
            'JOIN patients p ON p.id = a.patient_id '
            + ('' if include_inactive else 'WHERE a.active = 1')
            + ' ORDER BY a.day_of_week, a.start_time')
        for a in rows:
            a['exceptions'] = self.query(
                'SELECT * FROM appointment_exceptions WHERE appointment_id = ? '
                'ORDER BY exception_date', (a['id'],))
        return rows

    def add_appointment_exception(self, appointment_id, exception_date, action,
                                  new_date='', new_time='', note=''):
        if action not in ('cancelled', 'rescheduled'):
            raise ValueError('invalid exception action')
        try:
            date.fromisoformat(exception_date)
        except (ValueError, TypeError):
            raise ValueError('invalid exception_date')
        if action == 'rescheduled':
            try:
                date.fromisoformat(new_date)
            except (ValueError, TypeError):
                raise ValueError('rescheduled exceptions need a valid new_date')
        return self.execute(
            'INSERT INTO appointment_exceptions(appointment_id, exception_date, action, '
            'new_date, new_time, note) VALUES(?,?,?,?,?,?) '
            'ON CONFLICT(appointment_id, exception_date) DO UPDATE SET '
            'action = excluded.action, new_date = excluded.new_date, '
            'new_time = excluded.new_time, note = excluded.note',
            (appointment_id, exception_date, action, new_date, new_time, note))

    def remove_appointment_exception(self, exception_id):
        self.execute('DELETE FROM appointment_exceptions WHERE id = ?', (exception_id,))

    def next_appointment_for(self, patient_id):
        """Next occurrence of the patient's recurring appointment (ISO date)."""
        occ = self.appointment_occurrences(
            date.today().isoformat(),
            (date.today() + timedelta(days=30)).isoformat())
        for o in occ:
            if o['patient_id'] == patient_id:
                return {'date': o['date'], 'time': o['start_time']}
        return None

    def appointment_occurrences(self, from_iso, to_iso):
        """Expand recurring appointments into concrete occurrences in [from, to].

        Returns a list of dicts: {appointment_id, patient_id, patient_name,
        date, start_time, duration, description, cancelled}.
        """
        result = []
        start = date.fromisoformat(from_iso)
        end = date.fromisoformat(to_iso)
        for a in self.list_appointments():
            if a['active_until'] and a['active_until'] < from_iso:
                continue
            exc = {e['exception_date']: e for e in a['exceptions']}
            d = start
            while d <= end:
                iso = d.isoformat()
                if ((d.weekday() + 2) % 7 == a['day_of_week']
                        and iso >= a['active_from']
                        and (not a['active_until'] or iso <= a['active_until'])):
                    e = exc.get(iso)
                    if e and e['action'] == 'rescheduled':
                        if e['new_date'] and from_iso <= e['new_date'] <= to_iso:
                            result.append({
                                'appointment_id': a['id'], 'patient_id': a['patient_id'],
                                'patient_name': a['patient_name'],
                                'date': e['new_date'],
                                'start_time': e['new_time'] or a['start_time'],
                                'duration': a['duration'],
                                'description': a['description'],
                                'rescheduled': True, 'cancelled': False})
                    elif e and e['action'] == 'cancelled':
                        pass  # occurrence suppressed
                    else:
                        result.append({
                            'appointment_id': a['id'], 'patient_id': a['patient_id'],
                            'patient_name': a['patient_name'],
                            'date': iso, 'start_time': a['start_time'],
                            'duration': a['duration'],
                            'description': a['description'],
                            'rescheduled': False, 'cancelled': False})
                d += timedelta(days=1)
        result.sort(key=lambda o: (o['date'], o['start_time']))
        return result

    def check_duplicate(self, patient_id, iso_date, start_time, exclude_session_id=None):
        """Return a conflicting session id if the patient already has a session
        at that date/time (scheduled/completed/rescheduled)."""
        sql = ("SELECT id FROM sessions WHERE patient_id = ? AND session_date = ? "
               "AND start_time = ? AND status IN ('scheduled','completed','rescheduled')")
        args = [patient_id, iso_date, start_time]
        if exclude_session_id:
            sql += ' AND id != ?'
            args.append(exclude_session_id)
        row = self.query_one(sql, args)
        return row['id'] if row else None

    # ------------------------------------------------------------------
    # Personal events
    # ------------------------------------------------------------------
    def create_personal_event(self, data: dict) -> int:
        for f in ('title', 'event_date', 'start_time'):
            if not data.get(f):
                raise ValueError('{} is required'.format(f))
        if data.get('category', 'other') not in PERSONAL_CATEGORIES:
            raise ValueError('invalid category')
        if int(data.get('duration') or 0) < 0:
            raise ValueError('duration must not be negative')
        try:
            date.fromisoformat(data['event_date'])
        except (ValueError, TypeError):
            raise ValueError('invalid event_date')
        return self.execute(
            'INSERT INTO personal_events(title, event_date, start_time, duration, '
            'description, category, repeat_weekly, repeat_until) VALUES(?,?,?,?,?,?,?,?)',
            (data['title'], data['event_date'], data['start_time'],
             int(data.get('duration') or 60), data.get('description', ''),
             data.get('category', 'other'),
             1 if data.get('repeat_weekly') else 0,
             data.get('repeat_until', '')))

    def update_personal_event(self, eid, data: dict):
        e = self.query_one('SELECT * FROM personal_events WHERE id = ?', (eid,))
        if not e:
            return False
        sets, vals = [], []
        for f in ('title', 'event_date', 'start_time', 'duration', 'description',
                  'category', 'repeat_weekly', 'repeat_until', 'active'):
            if f in data:
                sets.append('{} = ?'.format(f))
                vals.append(data[f])
        if sets:
            vals.append(eid)
            self.execute('UPDATE personal_events SET {} WHERE id = ?'.format(', '.join(sets)), vals)
        return True

    def delete_personal_event(self, eid):
        self.execute('DELETE FROM personal_events WHERE id = ?', (eid,))

    def personal_event_occurrences(self, from_iso, to_iso):
        result = []
        start = date.fromisoformat(from_iso)
        end = date.fromisoformat(to_iso)
        for e in self.query('SELECT * FROM personal_events WHERE active = 1'):
            if e['repeat_weekly']:
                d = max(start, date.fromisoformat(e['event_date']))
                until = e['repeat_until'] or to_iso
                while d <= min(end, date.fromisoformat(until)):
                    if (d.weekday() + 2) % 7 == (date.fromisoformat(e['event_date']).weekday() + 2) % 7:
                        result.append(dict(e, date=d.isoformat(), recurring=True))
                    d += timedelta(days=1)
            elif from_iso <= e['event_date'] <= to_iso:
                result.append(dict(e, date=e['event_date'], recurring=False))
        result.sort(key=lambda o: (o['date'], o['start_time']))
        return result

    # ------------------------------------------------------------------
    # Dashboard / calendar aggregates
    # ------------------------------------------------------------------
    def dashboard_summary(self):
        today = date.today().isoformat()
        week_end = (date.today() + timedelta(days=7)).isoformat()
        active = self.query_one('SELECT COUNT(*) AS n FROM patients WHERE archived = 0')['n']
        today_appts = self.appointment_occurrences(today, today)
        today_sessions = self.list_sessions(from_date=today, to_date=today)
        upcoming = self.appointment_occurrences(
            (date.today() + timedelta(days=1)).isoformat(), week_end)
        unpaid = self.query_one(
            "SELECT COALESCE(SUM(s.amount_charged), 0) AS total FROM sessions s "
            "WHERE s.status != 'cancelled' AND s.is_paid = 0")['total']
        return {'active_patients': active,
                'today_appointments': len(today_appts),
                'today_sessions': today_sessions,
                'today_occurrences': today_appts,
                'upcoming_count': len(upcoming),
                'pending_payments': unpaid}

    def calendar_events(self, from_iso, to_iso):
        return {
            'appointments': self.appointment_occurrences(from_iso, to_iso),
            'sessions': self.list_sessions(from_date=from_iso, to_date=to_iso),
            'personal': self.personal_event_occurrences(from_iso, to_iso),
        }


import re

_COLOR_RE = re.compile(r'^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')


def _is_safe_color(color):
    """Only allow simple hex colors; blocks CSS/attribute injection via style."""
    return bool(color) and bool(_COLOR_RE.match(str(color)))


def payment_status(charged, paid):
    if paid >= charged:
        return 'paid'
    if paid <= 0:
        return 'unpaid'
    return 'partial'


def _verify_password_safe(password, stored):
    from .security import verify_password
    return verify_password(password, stored)
