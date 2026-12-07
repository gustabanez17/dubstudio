"""SQLite storage: creators (clients), jobs (one video in one language) and leads."""
import json
import sqlite3
import threading
from datetime import datetime

from . import config

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS creators (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    channel_url TEXT,
    voice_id TEXT,
    voice_name TEXT,
    languages TEXT DEFAULT '[]',
    glossary TEXT DEFAULT '',
    style_notes TEXT DEFAULT '',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creator_id INTEGER,
    title TEXT,
    video_path TEXT,
    status TEXT DEFAULT 'novo',
    segments TEXT DEFAULT '[]',
    dubs TEXT DEFAULT '{}',
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id TEXT UNIQUE,
    title TEXT,
    handle TEXT,
    url TEXT,
    subscribers INTEGER,
    country TEXT,
    category TEXT,
    email TEXT,
    reason TEXT,
    score INTEGER,
    status TEXT DEFAULT 'novo',
    email_draft_subject TEXT,
    email_draft_body TEXT,
    found_on TEXT,
    contacted_on TEXT,
    notes TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS rejected_channels (
    channel_id TEXT PRIMARY KEY,
    reason TEXT,
    checked_on TEXT
);
"""


MIGRATIONS = [("jobs", "translations", "TEXT DEFAULT '{}'"), ("jobs", "parts_done", "TEXT DEFAULT '{}'"),
              ("creators", "cps", "TEXT DEFAULT '{}'"),
              ("jobs", "tr_src", "TEXT DEFAULT '{}'"), ("jobs", "source_url", "TEXT DEFAULT ''"),
              ("jobs", "done_at", "TEXT DEFAULT ''"),
              ("jobs", "bible", "TEXT DEFAULT '{}'"), ("jobs", "tr_notes", "TEXT DEFAULT '{}'"),
              ("jobs", "error", "TEXT DEFAULT ''"),  # why the last preparation failed (status "falhou")
              ("creators", "avatar", "TEXT DEFAULT ''"), ("leads", "avatar", "TEXT DEFAULT ''"),  # channel photo URL
              ("leads", "email_hidden", "INTEGER"),  # 1: business e-mail behind YouTube's "não sou um robô"; NULL: not checked
              ("jobs", "script_pasted", "INTEGER")]  # 1: Portuguese pasted by her; 0: it came from the transcription; NULL: older video

_conn = None
_conn_path = None


def _db():
    """Connection to the active profile's database (reopened when the profile changes)."""
    global _conn, _conn_path
    if config.LOCKED:
        raise RuntimeError("Faça login para continuar.")
    if _conn is None or _conn_path != config.DB_PATH:
        if _conn is not None:
            _conn.close()
        conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        for table, col, ddl in MIGRATIONS:  # databases created by older versions
            if col not in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        conn.commit()
        _conn, _conn_path = conn, config.DB_PATH
    return _conn


def close():
    global _conn, _conn_path
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = _conn_path = None


# bible: {lang: {"key": hash of script+creator, "data": video guide}} (translator.build_bible)
# tr_notes: {lang: {"<id>": what still needs her attention after the translation (timing, review)}}
JSON_COLS = {"segments": "[]", "dubs": "{}", "translations": "{}", "parts_done": "{}", "languages": "[]", "cps": "{}",
             "tr_src": "{}", "bible": "{}", "tr_notes": "{}"}


def now():
    return datetime.now().isoformat(timespec="seconds")


def q(sql, params=(), one=False):
    with _lock:
        cur = _db().execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def x(sql, params=()):
    with _lock:
        conn = _db()
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid


# ---------- creators ----------
def _decode(r):
    if r:
        for k, default in JSON_COLS.items():
            if k in r:
                r[k] = json.loads(r[k] or default)
    return r


def list_creators():
    return [_decode(r) for r in q("SELECT * FROM creators ORDER BY name")]


def get_creator(cid):
    return _decode(q("SELECT * FROM creators WHERE id=?", (cid,), one=True))


def save_creator(data: dict):
    vals = (data["name"], data.get("channel_url", ""), json.dumps(data.get("languages", [])),
            data.get("glossary", ""), data.get("style_notes", ""), json.dumps(data.get("cps", {})))
    if data.get("id"):
        x("UPDATE creators SET name=?, channel_url=?, languages=?, glossary=?, style_notes=?, cps=?, "
          "avatar=CASE WHEN channel_url=? THEN avatar ELSE '' END WHERE id=?",  # new link: look the photo up again
          (*vals, data.get("channel_url", ""), data["id"]))
        return data["id"]
    return x("""INSERT INTO creators (name, channel_url, languages, glossary, style_notes, cps, created_at)
                VALUES (?,?,?,?,?,?,?)""", (*vals, now()))


def set_creator_cps(cid, lang, cps):
    c = get_creator(cid)
    c["cps"][lang] = cps
    x("UPDATE creators SET cps=? WHERE id=?", (json.dumps(c["cps"]), cid))


def set_email_hidden(lead_id, hidden: bool):
    x("UPDATE leads SET email_hidden=? WHERE id=?", (int(hidden), lead_id))


def set_avatar(table, row_id, url):
    if table not in ("creators", "leads"):
        raise ValueError(table)
    x(f"UPDATE {table} SET avatar=? WHERE id=?", (url, row_id))


def delete_creator(cid):
    x("DELETE FROM creators WHERE id=?", (cid,))


# ---------- jobs ----------
def progress(segments, translations, parts_done):
    """How much is finished ("traduzido + voz gerada" checked) per language, and the traffic light:
    vermelho = nothing done, amarelo = partly done, verde = every paragraph done in every language."""
    ids = [str(s["id"]) for s in segments]
    done = {lang: sum(1 for i in ids if parts_done.get(f"{lang}:{i}")) for lang in translations}
    total = len(ids) * len(done)
    count = sum(done.values())
    light = "vermelho" if count == 0 else "verde" if count == total else "amarelo"
    return done, light


def _sync_done_at(jid):
    """Remember when a video became fully done (cleared again if something is unchecked or a language is added)."""
    r = q("SELECT segments, translations, parts_done, done_at FROM jobs WHERE id=?", (jid,), one=True)
    if not r:
        return
    _, light = progress(json.loads(r["segments"] or "[]"), json.loads(r["translations"] or "{}"),
                        json.loads(r["parts_done"] or "{}"))
    if light == "verde" and not r["done_at"]:
        x("UPDATE jobs SET done_at=? WHERE id=?", (now(), jid))
    elif light != "verde" and r["done_at"]:
        x("UPDATE jobs SET done_at='' WHERE id=?", (jid,))


def list_jobs():
    rows = q("""SELECT j.id, j.title, j.status, j.created_at, j.updated_at, j.done_at, j.creator_id, j.video_path,
                       j.source_url, j.error, j.translations, j.segments, j.parts_done, c.name AS creator
                FROM jobs j LEFT JOIN creators c ON c.id=j.creator_id ORDER BY j.updated_at DESC""")
    out = []
    for r in rows:
        tr = json.loads(r.pop("translations") or "{}")
        segs = json.loads(r.pop("segments") or "[]")
        r["phrases"] = len(segs)
        r["languages"] = {lang: sum(1 for v in t.values() if v.strip()) for lang, t in tr.items()}
        r["done"], r["light"] = progress(segs, tr, json.loads(r.pop("parts_done") or "{}"))
        if r["light"] == "verde" and not r["done_at"]:  # finished before this column existed
            r["done_at"] = r["updated_at"]
            x("UPDATE jobs SET done_at=? WHERE id=?", (r["done_at"], r["id"]))
        out.append(r)
    return out


def get_job(jid):
    return _decode(q("SELECT * FROM jobs WHERE id=?", (jid,), one=True))


def create_job(creator_id, title, video_path, source_url=""):
    return x("INSERT INTO jobs (creator_id, title, video_path, source_url, created_at, updated_at) VALUES (?,?,?,?,?,?)",
             (creator_id, title, video_path, source_url, now(), now()))


def update_job(jid, **fields):
    sets, vals = [], []
    for k, v in fields.items():
        if k in JSON_COLS:
            v = json.dumps(v, ensure_ascii=False)
        sets.append(f"{k}=?")
        vals.append(v)
    sets.append("updated_at=?")
    vals.append(now())
    vals.append(jid)
    x(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", vals)
    if fields.keys() & {"segments", "translations", "parts_done"}:
        _sync_done_at(jid)


def delete_job(jid):
    x("DELETE FROM jobs WHERE id=?", (jid,))


# ---------- leads ----------
def list_leads(status=None):
    if status:
        return q("SELECT * FROM leads WHERE status=? ORDER BY found_on DESC, score DESC", (status,))
    return q("SELECT * FROM leads ORDER BY found_on DESC, score DESC")


def known_channel(channel_id):
    return bool(q("SELECT 1 FROM leads WHERE channel_id=? UNION SELECT 1 FROM rejected_channels WHERE channel_id=?",
                  (channel_id, channel_id), one=True))


def add_lead(d: dict):
    return x("""INSERT OR IGNORE INTO leads (channel_id, title, handle, url, subscribers, country, category, email,
                reason, score, email_draft_subject, email_draft_body, found_on, avatar, email_hidden)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             (d["channel_id"], d["title"], d.get("handle", ""), d["url"], d.get("subscribers", 0), d.get("country", ""),
              d.get("category", ""), d.get("email", ""), d.get("reason", ""), d.get("score", 0),
              d.get("email_draft_subject", ""), d.get("email_draft_body", ""), now()[:10], d.get("avatar", ""),
              None if d.get("email_hidden") is None else int(d["email_hidden"])))


def reject_channel(channel_id, reason):
    x("INSERT OR REPLACE INTO rejected_channels VALUES (?,?,?)", (channel_id, reason, now()))


def update_lead(lid, **fields):
    sets = ", ".join(f"{k}=?" for k in fields)
    x(f"UPDATE leads SET {sets} WHERE id=?", (*fields.values(), lid))


def leads_found_today():
    return q("SELECT COUNT(*) AS n FROM leads WHERE found_on=?", (now()[:10],), one=True)["n"]
