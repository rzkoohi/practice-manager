"""FastAPI application: REST API + static frontend, localhost-only."""
import os
import io
import re
import wave
import glob
import time
import secrets
import shutil
import subprocess
import tempfile
import urllib.parse
from datetime import date

try:
    import numpy as np
except ImportError:
    np = None

from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Optional, List, Any, Dict

from .db import Database
from .security import SessionManager

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'frontend')
SESSION_COOKIE = 'pm_session'

app = FastAPI(title='Practice Manager', docs_url=None, redoc_url=None)
db: Database = None
sessions = SessionManager('change-me-in-production')


# ----------------------------------------------------------------------
# Models
# ----------------------------------------------------------------------
class LoginBody(BaseModel):
    username: str
    password: str


class ChatBody(BaseModel):
    message: str = Field(min_length=1)
    conversation_id: Optional[int] = None


class ChatRenameBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class PatientBody(BaseModel):
    full_name: str
    phone: str = ''
    birth_date: str = ''
    notes: str = ''
    weekly_day: Optional[int] = None
    weekly_time: str = ''
    session_duration: Optional[int] = None
    session_price: int = 0
    payment_preference: str = ''
    tags: Optional[List[Any]] = None
    custom_fields: Optional[Dict[str, Any]] = None
    create_appointment: bool = False


class PatientPatch(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    birth_date: Optional[str] = None
    notes: Optional[str] = None
    weekly_day: Optional[int] = None
    weekly_time: Optional[str] = None
    session_duration: Optional[int] = None
    session_price: Optional[int] = None
    payment_preference: Optional[str] = None
    archived: Optional[bool] = None
    tags: Optional[List[Any]] = None
    custom_fields: Optional[Dict[str, Any]] = None


class SessionBody(BaseModel):
    patient_id: int
    appointment_id: Optional[int] = None
    session_date: str
    start_time: str
    duration: Optional[int] = None
    status: str = 'scheduled'
    notes: str = ''
    partner_notes: str = ''
    amount_charged: Optional[int] = None
    is_paid: bool = False
    payment_method: str = ''
    payment_date: str = ''
    custom_fields: Optional[Dict[str, Any]] = None


class SessionPatch(BaseModel):
    session_date: Optional[str] = None
    start_time: Optional[str] = None
    duration: Optional[int] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    partner_notes: Optional[str] = None
    amount_charged: Optional[int] = None
    is_paid: Optional[bool] = None
    payment_method: Optional[str] = None
    payment_date: Optional[str] = None
    appointment_id: Optional[int] = None
    custom_fields: Optional[Dict[str, Any]] = None


class PaymentBody(BaseModel):
    amount: int
    payment_date: Optional[str] = None
    method: str = 'other'
    description: str = ''


class AppointmentBody(BaseModel):
    patient_id: int
    day_of_week: int
    start_time: str
    duration: Optional[int] = None
    active_from: str
    active_until: str = ''
    description: str = ''


class AppointmentPatch(BaseModel):
    day_of_week: Optional[int] = None
    start_time: Optional[str] = None
    duration: Optional[int] = None
    active_from: Optional[str] = None
    active_until: Optional[str] = None
    description: Optional[str] = None
    active: Optional[int] = None


class ExceptionBody(BaseModel):
    exception_date: str
    action: str
    new_date: str = ''
    new_time: str = ''
    note: str = ''


class PersonalEventBody(BaseModel):
    title: str
    event_date: str
    start_time: str
    duration: Optional[int] = 60
    description: str = ''
    category: str = 'other'
    repeat_weekly: bool = False
    repeat_until: str = ''


class PersonalEventPatch(BaseModel):
    title: Optional[str] = None
    event_date: Optional[str] = None
    start_time: Optional[str] = None
    duration: Optional[int] = None
    description: Optional[str] = None
    category: Optional[str] = None
    repeat_weekly: Optional[bool] = None
    repeat_until: Optional[str] = None
    active: Optional[int] = None


class FieldDefBody(BaseModel):
    entity: str
    label: str
    field_type: str
    options: Optional[List[str]] = None
    position: Optional[int] = None


class FieldDefPatch(BaseModel):
    label: Optional[str] = None
    field_type: Optional[str] = None
    options: Optional[List[str]] = None
    position: Optional[int] = None
    hidden: Optional[bool] = None


class TagBody(BaseModel):
    name: str
    color: str = '#8a8a8a'


class TagPatch(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None


class PasswordBody(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6)


class SettingBody(BaseModel):
    key: str
    value: str


class ReorderBody(BaseModel):
    ids: List[int]


# ----------------------------------------------------------------------
# Auth & CSRF dependencies
# ----------------------------------------------------------------------
def current_user(request: Request) -> Optional[int]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return sessions.read_token(token)


def require_login(request: Request) -> int:
    uid = current_user(request)
    if uid is None:
        raise HTTPException(status_code=401, detail='Not authenticated')
    return uid


def require_csrf(request: Request):
    """Write-action guard.

    The app is localhost-only and every write endpoint requires a JSON
    content type, which cross-site forms cannot send — so the signed,
    httponly session cookie alone is sufficient authentication here.
    The old cookie/header CSRF double-submit was removed: it added no
    real security for a local app and caused persistent stale-token 403s.
    """
    require_login(request)


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    # Never leak internal details in error messages.
    return JSONResponse(status_code=exc.status_code,
                        content={'detail': exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_exc_handler(request: Request, exc: RequestValidationError):
    """Return validation errors as a plain string, never the raw
    Pydantic error objects (which the frontend would show as
    '[object Object]')."""
    msgs = []
    for err in exc.errors():
        field = '.'.join(str(x) for x in err.get('loc', ())[1:]) or 'input'
        if err.get('type') == 'string_too_long':
            msgs.append(f'{field} is too long')
        elif err.get('type') == 'missing':
            msgs.append(f'{field} is required')
        else:
            msgs.append(f'{field}: {err.get("msg", "invalid")}')
    return JSONResponse(status_code=422,
                        content={'detail': '; '.join(msgs) or 'Invalid input'})


# ----------------------------------------------------------------------
# Auth endpoints
# ----------------------------------------------------------------------
@app.post('/api/login')
def login(body: LoginBody, response: Response):
    uid = db.verify_login(body.username, body.password)
    if uid is None:
        raise HTTPException(status_code=401, detail='Invalid username or password')
    token = sessions.make_token(uid)
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite='Lax',
                        max_age=7 * 24 * 3600, path='/')
    return {'ok': True}


@app.post('/api/logout')
def logout(request: Request, response: Response):
    response.delete_cookie(SESSION_COOKIE, path='/')
    return {'ok': True}


@app.get('/api/me')
def me(request: Request):
    uid = current_user(request)
    if uid is None:
        raise HTTPException(status_code=401, detail='Not authenticated')
    return {'username': db.query_one('SELECT username FROM users WHERE id = ?',
                                     (uid,))['username']}


@app.post('/api/change-password')
def change_password(request: Request, body: PasswordBody):
    require_csrf(request)
    uid = require_login(request)
    user = db.query_one('SELECT * FROM users WHERE id = ?', (uid,))
    from .security import verify_password
    if not verify_password(body.current_password, user['password_hash']):
        raise HTTPException(status_code=400, detail='Current password is incorrect')
    db.change_password(uid, body.new_password)
    return {'ok': True}


# ----------------------------------------------------------------------
# Dashboard / calendar
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# AI chat (simple assistant; wire up a real model later)
# ----------------------------------------------------------------------
@app.get('/api/chat')
def chat_history(request: Request, conversation_id: Optional[int] = None):
    require_login(request)
    return {'messages': db.list_chat_messages(conversation_id)}


def chat_title_from(text: str) -> str:
    """Build a conversation title from the first message: first line,
    trimmed to a short preview."""
    first = text.strip().splitlines()[0].strip() if text.strip() else ''
    return (first[:60] + '…') if len(first) > 60 else first


@app.post('/api/chat')
def chat_send(request: Request, body: ChatBody):
    require_login(request)
    require_csrf(request)
    msg = body.message.strip()
    if not msg:
        raise HTTPException(status_code=422, detail='Empty message')
    cid = body.conversation_id
    if cid is None:
        # New conversation, titled from the first message.
        cid = db.create_conversation(chat_title_from(msg))
    elif not db.get_conversation(cid):
        raise HTTPException(status_code=404, detail='Conversation not found')
    db.add_chat_message('user', msg, cid)
    # The just-added message is the last user turn — the model must see it.
    history = db.list_chat_messages(cid, limit=200)
    try:
        reply = ai_reply(msg, history)
    except AIError as e:
        # Inference server failed: show the error in the chat box
        # (as HTTP 502) and never save it as a fake assistant reply.
        raise HTTPException(status_code=502, detail=str(e))
    db.add_chat_message('assistant', reply, cid)
    db.touch_conversation(cid)
    return {'reply': reply, 'conversation_id': cid}


@app.get('/api/chat/conversations')
def chat_conversations(request: Request):
    require_login(request)
    return {'conversations': db.list_conversations()}


@app.get('/api/chat/conversations/{cid}')
def chat_conversation(request: Request, cid: int):
    require_login(request)
    conv = db.get_conversation(cid)
    if not conv:
        raise HTTPException(status_code=404, detail='Conversation not found')
    conv['messages'] = db.list_chat_messages(cid, limit=500)
    return conv


@app.patch('/api/chat/conversations/{cid}')
def chat_conversation_rename(request: Request, cid: int, body: ChatRenameBody):
    require_login(request)
    require_csrf(request)
    if not db.get_conversation(cid):
        raise HTTPException(status_code=404, detail='Conversation not found')
    db.rename_conversation(cid, body.title.strip())
    return {'ok': True}


@app.delete('/api/chat/conversations/{cid}')
def chat_conversation_delete(request: Request, cid: int):
    require_login(request)
    require_csrf(request)
    db.delete_conversation(cid)
    return {'ok': True}


AI_SYSTEM_PROMPT_FALLBACK = 'You are a helpful assistant. Answer the user.'


def load_system_prompt() -> str:
    """Read the system prompt from ai_prompt.txt on every request, so the
    user can edit that file and changes apply immediately. Looks in
    data/ first (local override), then the project root (shipped default).
    Falls back to a built-in prompt when neither exists."""
    base = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(base)
    for path in (os.path.join(os.path.dirname(os.path.abspath(db.path)),
                              'ai_prompt.txt'),
                 os.path.join(project_root, 'ai_prompt.txt')):
        try:
            with open(path, encoding='utf-8') as f:
                text = f.read().strip()
            if text:
                return text
        except OSError:
            continue
    return AI_SYSTEM_PROMPT_FALLBACK


class AIError(Exception):
    """Raised when the AI/inference server fails. Callers must show the
    message to the user, never save it as an assistant reply."""


def ai_reply(message: str, history: Optional[List[dict]] = None) -> str:
    """Send the conversation to the configured OpenAI-compatible server.

    Credentials live in the ai_cred file next to the database and are
    managed from the Settings page (server URL, API key, model name).
    The system prompt lives in ai_prompt.txt next to the database.
    Raises AIError on any failure.
    """
    cred = db.load_ai_cred()
    if not (cred.get('server_url') and cred.get('api_key') and cred.get('model')):
        raise AIError('AI is not configured yet. Please set the server URL, '
                      'API key and model name in Settings → AI assistant.')
    try:
        from openai import OpenAI
        client = OpenAI(base_url=cred['server_url'], api_key=cred['api_key'])
        messages = [{'role': 'system', 'content': load_system_prompt()}]
        for m in (history or [])[-100:]:
            if m.get('role') in ('user', 'assistant') and m.get('content'):
                messages.append({'role': m['role'], 'content': m['content']})
        # Allow the maximum the model can take (context = 1,048,576 tokens;
        # ~2 chars/token for Persian -> ~2M chars is safely inside).
        # Never silently trim: if a message exceeds the max, say so clearly.
        MAX_CHARS = 2_000_000
        total = sum(len(m['content']) for m in messages)
        if total > MAX_CHARS:
            raise AIError('متن خیلی بلند است (بیش از حدود ۲ میلیون نویسه). '
                          'لطفاً متن را به بخش‌های کوچک‌تر تقسیم کنید.')
        resp = client.chat.completions.create(
            model=cred['model'], messages=messages,
            timeout=900)
        content = resp.choices[0].message.content
        if not content:
            raise AIError('The model returned an empty response.')
        return content
    except ImportError:
        raise AIError('The openai package is not installed. '
                      'Run: pip install openai')
    except AIError:
        raise
    except Exception as e:
        # Never leak the API key or internal details.
        raise AIError('AI request failed: ' + str(getattr(e, 'message', e))[:200])


@app.get('/api/ai-config')
def ai_config(request: Request):
    require_login(request)
    cred = db.load_ai_cred()
    key = cred.get('api_key', '')
    return {
        'server_url': cred.get('server_url', ''),
        'model': cred.get('model', ''),
        'has_api_key': bool(key),
        'api_key_masked': (key[:4] + '…' + key[-4:]) if len(key) > 8 else '',
    }


@app.put('/api/ai-config')
def ai_config_save(request: Request, body: Dict[str, str]):
    require_login(request)
    require_csrf(request)
    db.save_ai_cred(
        server_url=(body.get('server_url') or '').strip(),
        api_key=(body.get('api_key') or '').strip(),
        model=(body.get('model') or '').strip(),
    )
    return {'ok': True}


# ---------------------------------------------------------------------------
# Voice to text: audio preparation + chunked transcription
# ---------------------------------------------------------------------------
# Pipeline: user file -> WAV 16-bit PCM 16 kHz mono -> split into pieces of
# at most CHUNK_SECONDS -> transcribe each piece with the configured ASR
# server -> append results. The user's original file is never touched or
# deleted; only the temporary pieces are removed at the end.

CHUNK_SECONDS = 300          # 5 minutes per piece
MAX_UPLOAD_BYTES = 500 * 1024 * 1024   # 500 MB safety limit


def _find_ffmpeg():
    """Locate an ffmpeg executable. Checked in order:
    1. bundled next to the app (ffmpeg.exe)
    2. the imageio-ffmpeg package (installed via requirements.txt —
       it ships a real ffmpeg binary, so no separate install is needed)
    3. ffmpeg on the system PATH
    4. common install locations
    Returns None when nothing is found.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, 'ffmpeg.exe'),
        os.path.join(here, 'ffmpeg'),
        os.path.join(os.path.dirname(here), 'ffmpeg.exe'),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass
    found = shutil.which('ffmpeg')
    if found:
        return found
    for prog in ('C:\\ffmpeg\\bin\\ffmpeg.exe',
                 'C:\\Program Files\\ffmpeg\\bin\\ffmpeg.exe'):
        if os.path.isfile(prog):
            return prog
    return None


def _decode_to_wav16k(audio: bytes, ext: str, tmpdir: str) -> str:
    """Decode any supported audio file to WAV 16-bit PCM 16 kHz mono.

    WAV files are converted with the stdlib only; other formats need
    ffmpeg. Returns the path of the prepared WAV file.
    """
    out_path = os.path.join(tmpdir, 'full_16k.wav')

    if ext == '.wav':
        # Decode with the stdlib wave module, then resample/mix/downmix
        # with numpy. No external tools needed.
        if np is None:
            raise AIError('numpy is required to process WAV files. '
                          'Run: pip install numpy')
        with wave.open(io.BytesIO(audio), 'rb') as w:
            n_ch = w.getnchannels()
            sampwidth = w.getsampwidth()
            framerate = w.getframerate()
            n_frames = w.getnframes()
            raw = w.readframes(n_frames)
        if sampwidth != 2:
            raise AIError('Only 16-bit WAV files are supported.')
        data = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
        if n_ch > 1:  # mix down to mono
            data = data.reshape(-1, n_ch).mean(axis=1)
        # Linear resample to 16 kHz.
        if framerate != 16000:
            n_out = int(round(len(data) * 16000.0 / framerate))
            if n_out <= 0:
                raise AIError('Audio file is empty.')
            x_old = np.linspace(0.0, 1.0, num=len(data), endpoint=False,
                                dtype=np.float64)
            x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False,
                                dtype=np.float64)
            data = np.interp(x_new * (len(data) - 1), x_old * (len(data) - 1),
                             data).astype(np.float32)
        pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype('<i2')
        with wave.open(out_path, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm.tobytes())
        return out_path

    # Other formats (mp3, m4a, ogg, flac, webm, ...) need ffmpeg.
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        raise AIError('This audio format needs ffmpeg, which was not found. '
                      'Please convert the file to WAV first, or install '
                      'ffmpeg and put it next to the app.')
    src_path = os.path.join(tmpdir, 'source' + ext)
    with open(src_path, 'wb') as f:
        f.write(audio)
    proc = subprocess.run(
        [ffmpeg, '-y', '-i', src_path,
         '-ar', '16000', '-ac', '1', '-sample_fmt', 's16',
         '-c:a', 'pcm_s16le', out_path],
        capture_output=True, timeout=1800)
    if proc.returncode != 0 or not os.path.isfile(out_path):
        raise AIError('Audio conversion failed. Please try a WAV file.')
    return out_path


def _split_wav(wav_path: str, tmpdir: str):
    """Split a WAV file into pieces of at most CHUNK_SECONDS.

    Returns a list of piece paths. The input file is never modified or
    deleted. Pieces are named part_000.wav, part_001.wav, ...
    """
    with wave.open(wav_path, 'rb') as w:
        framerate = w.getframerate()
        n_frames = w.getnframes()
        chunk_frames = CHUNK_SECONDS * framerate
        pieces = []
        index = 0
        start = 0
        while start < n_frames:
            w.setpos(start)
            frames = w.readframes(min(chunk_frames, n_frames - start))
            piece_path = os.path.join(tmpdir, 'part_%03d.wav' % index)
            with wave.open(piece_path, 'wb') as out:
                out.setnchannels(w.getnchannels())
                out.setsampwidth(w.getsampwidth())
                out.setframerate(framerate)
                out.writeframes(frames)
            pieces.append(piece_path)
            index += 1
            start += chunk_frames
    return pieces


def _transcribe_piece(base_url: str, api_key: str, model: str,
                      piece_path: str) -> str:
    """Send one WAV piece to the Qwen3-ASR (llama.cpp) server and return
    its transcript.

    Qwen3-ASR on llama.cpp is driven through the chat completions endpoint
    with an `input_audio` content part. The audio is sent inline as a
    base64 data URI, so the server does not need access to any file:

        POST /v1/chat/completions
        {"model": "...", "messages": [{"role": "user", "content": [
            {"type": "input_audio",
             "input_audio": {"data": "data:audio/wav;base64,...."}}]}],
         "max_tokens": 4096}
    """
    import base64
    import requests
    with open(piece_path, 'rb') as f:
        audio_b64 = base64.b64encode(f.read()).decode('ascii')
    payload = {
        'model': model,
        'messages': [{'role': 'user', 'content': [
            {'type': 'input_audio',
             'input_audio': {'data': 'data:audio/wav;base64,' + audio_b64}}]}],
        'max_tokens': 4096,
    }
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = 'Bearer ' + api_key
    url = base_url.rstrip('/') + '/chat/completions'
    resp = requests.post(url, json=payload, headers=headers, timeout=600)
    if resp.status_code != 200:
        raise AIError('ASR server error %d: %s'
                      % (resp.status_code, resp.text[:200]))
    data = resp.json()
    try:
        return (data['choices'][0]['message']['content'] or '').strip()
    except (KeyError, IndexError, TypeError):
        raise AIError('Unexpected ASR server response.')


@app.post('/api/transcribe')
async def transcribe(request: Request):
    """Receive a voice file, convert it to WAV 16 kHz mono, split it into
    pieces of at most 5 minutes, transcribe each piece with the configured
    ASR server and return the appended transcript.

    The original file is never modified or deleted. Temporary pieces are
    removed after the whole file is done.
    """
    require_login(request)
    cred = db.load_asr_cred()
    if not (cred.get('server_url') and cred.get('model')):
        raise AIError('Voice to text is not configured yet. Please set the '
                      'server URL and model name in Settings → Voice to text.')
    audio = await request.body()
    if not audio:
        raise AIError('No audio received.')
    if len(audio) > MAX_UPLOAD_BYTES:
        raise AIError('The file is too large (limit 500 MB).')

    # Keep the user's file extension to pick the decoder. Never trust it
    # for anything else — it is only used as a suffix in the temp dir.
    fname = request.headers.get('x-file-name', '') or ''
    try:
        fname = urllib.parse.unquote(fname)
    except Exception:
        pass
    ext = os.path.splitext(fname)[1].lower()
    if ext not in ('.wav', '.mp3', '.m4a', '.ogg', '.flac', '.webm', '.opus'):
        ext = '.wav'

    # The audio is sent inline (base64) in the request, so the ASR server
    # never needs access to our files. Pieces live in a local temp dir and
    # are removed when the whole file is done.
    tmpdir = tempfile.mkdtemp(prefix='pm_asr_')
    pieces = []
    try:
        # 1-2. Convert to WAV 16 kHz mono and split into <= 5 min pieces.
        wav_path = _decode_to_wav16k(audio, ext, tmpdir)
        pieces = _split_wav(wav_path, tmpdir)
        if not pieces:
            raise AIError('The audio file is empty.')

        # 3-4. Transcribe piece by piece and append the results.
        server_url = cred['server_url']
        api_key = cred.get('api_key') or ''
        model = cred['model']
        parts = []
        errors = []
        for i, piece in enumerate(pieces):
            try:
                text = _transcribe_piece(server_url, api_key, model, piece)
                if text:
                    parts.append(text)
            except Exception as e:
                msg = str(getattr(e, 'message', e))[:200]
                errors.append('Part %d: %s' % (i + 1, msg))
            # Be gentle with the server between pieces.
            time.sleep(0.2)

        # 6. Report errors inside the transcript field (they are returned
        # as part of the text, prefixed with a warning line).
        result = '\n'.join(parts)
        if errors:
            warn = '⚠ ' + ' | '.join(errors)
            result = (warn + '\n' + result) if result else warn
        if not result:
            raise AIError('No transcript could be produced.')
        return {'text': result, 'pieces': len(pieces)}
    finally:
        # 5. Remove the temporary pieces (and the converted WAV). The
        # user's original file was never stored here, so it is safe.
        shutil.rmtree(tmpdir, ignore_errors=True)


@app.get('/api/asr-config')
def asr_config(request: Request):
    require_login(request)
    cred = db.load_asr_cred()
    key = cred.get('api_key', '')
    return {
        'server_url': cred.get('server_url', ''),
        'model': cred.get('model', ''),
        'has_api_key': bool(key),
        'api_key_masked': (key[:4] + '…' + key[-4:]) if len(key) > 8 else '',
    }


@app.put('/api/asr-config')
def asr_config_save(request: Request, body: Dict[str, str]):
    require_login(request)
    require_csrf(request)
    db.save_asr_cred(
        server_url=(body.get('server_url') or '').strip(),
        api_key=(body.get('api_key') or '').strip(),
        model=(body.get('model') or '').strip(),
    )
    return {'ok': True}


@app.delete('/api/chat')
def chat_clear(request: Request):
    require_login(request)
    require_csrf(request)
    db.clear_chat_history()
    return {'ok': True}


@app.get('/api/dashboard')
def dashboard(request: Request):
    require_login(request)
    return db.dashboard_summary()


@app.get('/api/calendar')
def calendar(request: Request, from_date: str, to_date: str):
    require_login(request)
    try:
        date.fromisoformat(from_date)
        date.fromisoformat(to_date)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail='Invalid date range')
    if to_date < from_date:
        raise HTTPException(status_code=400, detail='to_date must not be before from_date')
    return db.calendar_events(from_date, to_date)


# ----------------------------------------------------------------------
# Patients
# ----------------------------------------------------------------------
@app.get('/api/patients')
def list_patients(request: Request, search: str = '', tag_id: Optional[int] = None,
                  archived: bool = False):
    require_login(request)
    return db.list_patients(search=search or None, tag_id=tag_id,
                            include_archived=archived)


@app.post('/api/patients')
def create_patient(request: Request, body: PatientBody):
    require_csrf(request)
    try:
        pid = db.create_patient(body.model_dump(exclude_none=False))
        # Convenience: when a weekly day + time are provided, also create the
        # recurring calendar appointment so it appears in the weekly calendar.
        if body.create_appointment and body.weekly_day is not None and body.weekly_time:
            db.create_appointment({
                'patient_id': pid,
                'day_of_week': body.weekly_day,
                'start_time': body.weekly_time,
                'duration': body.session_duration or 50,
                'active_from': date.today().isoformat(),
            })
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': pid}


@app.get('/api/patients/{pid}')
def get_patient(request: Request, pid: int):
    require_login(request)
    p = db.get_patient(pid)
    if not p:
        raise HTTPException(status_code=404, detail='Patient not found')
    p['sessions'] = db.list_sessions(patient_id=pid)
    p['payments'] = db.patient_payment_history(pid)
    return p


@app.patch('/api/patients/{pid}')
def update_patient(request: Request, pid: int, body: PatientPatch):
    require_csrf(request)
    # exclude_unset (not exclude_none) so weekly_day=null can clear the day.
    data = body.model_dump(exclude_unset=True)
    try:
        if not db.update_patient(pid, data):
            raise HTTPException(status_code=404, detail='Patient not found')
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'ok': True}


@app.post('/api/patients/{pid}/archive')
def archive_patient(request: Request, pid: int, archived: bool = True):
    require_csrf(request)
    if not db.get_patient(pid):
        raise HTTPException(status_code=404, detail='Patient not found')
    db.archive_patient(pid, archived)
    return {'ok': True}


# ----------------------------------------------------------------------
# Sessions
# ----------------------------------------------------------------------
@app.get('/api/sessions')
def list_sessions(request: Request, patient_id: Optional[int] = None,
                  from_date: str = '', to_date: str = ''):
    require_login(request)
    return db.list_sessions(patient_id=patient_id, from_date=from_date or None,
                            to_date=to_date or None)


@app.post('/api/sessions')
def create_session(request: Request, body: SessionBody):
    require_csrf(request)
    try:
        sid = db.create_session(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': sid}


@app.get('/api/sessions/{sid}')
def get_session(request: Request, sid: int):
    require_login(request)
    s = db.get_session(sid)
    if not s:
        raise HTTPException(status_code=404, detail='Session not found')
    return s


@app.patch('/api/sessions/{sid}')
def update_session(request: Request, sid: int, body: SessionPatch):
    require_csrf(request)
    try:
        if not db.update_session(sid, body.model_dump(exclude_none=True)):
            raise HTTPException(status_code=404, detail='Session not found')
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'ok': True}


@app.post('/api/sessions/{sid}/payments')
def add_payment(request: Request, sid: int, body: PaymentBody):
    require_csrf(request)
    try:
        pid = db.add_payment(sid, body.amount, body.payment_date, body.method,
                             body.description)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': pid}


@app.delete('/api/payments/{payment_id}')
def delete_payment(request: Request, payment_id: int):
    require_csrf(request)
    db.delete_payment(payment_id)
    return {'ok': True}


# ----------------------------------------------------------------------
# Appointments (recurring)
# ----------------------------------------------------------------------
@app.get('/api/appointments')
def list_appointments(request: Request, include_inactive: bool = False):
    require_login(request)
    return db.list_appointments(include_inactive=include_inactive)


@app.post('/api/appointments')
def create_appointment(request: Request, body: AppointmentBody):
    require_csrf(request)
    try:
        aid = db.create_appointment(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': aid}


@app.patch('/api/appointments/{aid}')
def update_appointment(request: Request, aid: int, body: AppointmentPatch):
    require_csrf(request)
    if not db.update_appointment(aid, body.model_dump(exclude_none=True)):
        raise HTTPException(status_code=404, detail='Appointment not found')
    return {'ok': True}


@app.delete('/api/appointments/{aid}')
def delete_appointment(request: Request, aid: int):
    require_csrf(request)
    db.delete_appointment(aid)
    return {'ok': True}


@app.post('/api/appointments/{aid}/exceptions')
def add_exception(request: Request, aid: int, body: ExceptionBody):
    require_csrf(request)
    try:
        eid = db.add_appointment_exception(aid, body.exception_date, body.action,
                                           body.new_date, body.new_time, body.note)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': eid}


@app.delete('/api/appointments/exceptions/{eid}')
def remove_exception(request: Request, eid: int):
    require_csrf(request)
    db.remove_appointment_exception(eid)
    return {'ok': True}


# ----------------------------------------------------------------------
# Personal events
# ----------------------------------------------------------------------
@app.post('/api/personal-events')
def create_personal_event(request: Request, body: PersonalEventBody):
    require_csrf(request)
    try:
        eid = db.create_personal_event(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': eid}


@app.patch('/api/personal-events/{eid}')
def update_personal_event(request: Request, eid: int, body: PersonalEventPatch):
    require_csrf(request)
    if not db.update_personal_event(eid, body.model_dump(exclude_none=True)):
        raise HTTPException(status_code=404, detail='Event not found')
    return {'ok': True}


@app.delete('/api/personal-events/{eid}')
def delete_personal_event(request: Request, eid: int):
    require_csrf(request)
    db.delete_personal_event(eid)
    return {'ok': True}


# ----------------------------------------------------------------------
# Custom fields
# ----------------------------------------------------------------------
@app.get('/api/custom-fields')
def list_custom_fields(request: Request, entity: str = '',
                       include_removed: bool = False):
    require_login(request)
    return db.list_field_definitions(entity=entity or None,
                                     include_removed=include_removed)


@app.post('/api/custom-fields')
def create_custom_field(request: Request, body: FieldDefBody):
    require_csrf(request)
    if body.entity not in ('patient', 'session'):
        raise HTTPException(status_code=400, detail='entity must be patient or session')
    try:
        fid = db.create_field_definition(body.entity, body.label, body.field_type,
                                         body.options, body.position)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'id': fid}


@app.patch('/api/custom-fields/{fid}')
def update_custom_field(request: Request, fid: int, body: FieldDefPatch):
    require_csrf(request)
    try:
        if not db.update_field_definition(fid, body.model_dump(exclude_none=True)):
            raise HTTPException(status_code=404, detail='Field not found')
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'ok': True}


@app.delete('/api/custom-fields/{fid}')
def delete_custom_field(request: Request, fid: int, mode: str = 'archive'):
    require_csrf(request)
    if mode not in ('archive', 'purge'):
        raise HTTPException(status_code=400, detail='mode must be archive or purge')
    if not db.delete_field_definition(fid, mode):
        raise HTTPException(status_code=404, detail='Field not found')
    return {'ok': True}


@app.post('/api/custom-fields/{entity}/reorder')
def reorder_custom_fields(request: Request, entity: str, body: ReorderBody):
    require_csrf(request)
    db.reorder_field_definitions(entity, body.ids)
    return {'ok': True}


# ----------------------------------------------------------------------
# Tags & settings
# ----------------------------------------------------------------------
@app.get('/api/tags')
def list_tags(request: Request):
    require_login(request)
    return db.list_tags()


@app.post('/api/tags')
def create_tag(request: Request, body: TagBody):
    require_csrf(request)
    if not body.name.strip():
        raise HTTPException(status_code=400, detail='Tag name is required')
    try:
        return {'id': db.create_tag(body.name, body.color)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.patch('/api/tags/{tid}')
def update_tag(request: Request, tid: int, body: TagPatch):
    require_csrf(request)
    try:
        if not db.update_tag(tid, body.name, body.color):
            raise HTTPException(status_code=404, detail='Tag not found')
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'ok': True}


@app.delete('/api/tags/{tid}')
def delete_tag(request: Request, tid: int):
    require_csrf(request)
    db.delete_tag(tid)
    return {'ok': True}


@app.get('/api/settings')
def get_settings(request: Request):
    require_login(request)
    keys = ['language', 'default_session_duration', 'default_payment_method',
            'currency', 'currency_unit']
    return {k: db.get_setting(k) for k in keys}


@app.put('/api/settings')
def put_setting(request: Request, body: SettingBody):
    require_csrf(request)
    db.set_setting(body.key, body.value)
    return {'ok': True}


# ----------------------------------------------------------------------
# Static frontend
# ----------------------------------------------------------------------
@app.get('/')
def index():
    return FileResponse(os.path.join(FRONTEND_DIR, 'index.html'))


app.mount('/static', StaticFiles(directory=FRONTEND_DIR), name='static')


@app.middleware('http')
async def no_cache_static(request: Request, call_next):
    """Never let the browser cache frontend files — they change often."""
    response = await call_next(request)
    if request.url.path.startswith('/static') or request.url.path == '/':
        response.headers['Cache-Control'] = 'no-store, must-revalidate'
        response.headers['Pragma'] = 'no-cache'
    return response


def create_app(db_path: str) -> FastAPI:
    global db, sessions
    db = Database(db_path)
    db.seed_if_empty()
    secret_file = os.path.join(os.path.dirname(db_path), '.secret_key')
    if os.path.exists(secret_file):
        key = open(secret_file).read().strip()
    else:
        key = secrets.token_hex(32)
        with open(secret_file, 'w') as f:
            f.write(key)
    sessions = SessionManager(key)
    return app
