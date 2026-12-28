"""Durable local records. Each operation owns a SQLite connection."""
from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from app_features import set_insights

def now():
    return datetime.now(timezone.utc).isoformat()

def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)

class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.media = self.directory / "media"
        self.media.mkdir(parents=True, exist_ok=True)
        self.database = self.directory / "openvbt.sqlite3"
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS catalog (
                kind TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT 'other', builtin INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(kind,id), UNIQUE(kind,name))""")
            for key,name in [('squat','深蹲'),('deadlift','硬拉'),('bench','卧推'),('row','划船'),('other','其他动作')]:
                if not db.execute('SELECT 1 FROM catalog WHERE kind=? AND id=?',('exercise',key)).fetchone():
                    taken=db.execute('SELECT 1 FROM catalog WHERE kind=? AND name=?',('exercise',name)).fetchone()
                    safe_name=('杠铃划船' if key=='row' else f'{name}（内置）') if taken else name
                    db.execute('INSERT OR IGNORE INTO catalog VALUES (?,?,?,?,1)',('exercise',key,safe_name,key))
            db.execute("""CREATE TABLE IF NOT EXISTS records (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                status TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0,
                stage TEXT NOT NULL, metadata TEXT NOT NULL, options TEXT NOT NULL,
                video TEXT, poster TEXT, payload TEXT, error TEXT)""")
            db.execute('CREATE TABLE IF NOT EXISTS drafts (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
            db.execute('''CREATE TABLE IF NOT EXISTS movement_reviews (
                id TEXT NOT NULL, start_a INTEGER NOT NULL, start_b INTEGER NOT NULL,
                value TEXT NOT NULL, PRIMARY KEY(id,start_a,start_b))''')
            db.execute('''CREATE TABLE IF NOT EXISTS pose_corrections (
                id TEXT NOT NULL, frame INTEGER NOT NULL, value TEXT NOT NULL,
                updated_at TEXT NOT NULL, PRIMARY KEY(id,frame))''')
            if 'summary' not in {r[1] for r in db.execute('PRAGMA table_info(records)')}:
                db.execute("ALTER TABLE records ADD COLUMN summary TEXT NOT NULL DEFAULT '{}'")
            db.execute("""CREATE INDEX IF NOT EXISTS records_completed_day
                ON records(julianday(created_at)) WHERE status='done'""")
            db.execute("""CREATE TABLE IF NOT EXISTS records_revision (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), value INTEGER NOT NULL)""")
            db.execute('INSERT OR IGNORE INTO records_revision VALUES (1, 0)')
            for event in ('INSERT', 'UPDATE', 'DELETE'):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS records_changed_{event.lower()}
                    AFTER {event} ON records BEGIN
                        UPDATE records_revision SET value=value+1 WHERE singleton=1;
                    END""")
            # Older records have velocity scalars but no cached review decision.
            rows = db.execute("""SELECT id, metadata, payload FROM records
                WHERE payload IS NOT NULL AND (summary='{}' OR
                    (json_type(summary,'$.quality') IS NULL AND json_type(payload,'$.analysis')='object'))""")
            for row in rows:
                db.execute('UPDATE records SET summary=? WHERE id=?', (
                    dump(self.summary(json.loads(row['payload']), json.loads(row['metadata']))), row['id']))
            for row in db.execute("""SELECT id,video,options FROM records
                WHERE status='running' AND json_type(payload,'$.analysis')='object'""").fetchall():
                video=row['video']
                if video and not json.loads(row['options']).get('save_video',True):
                    Path(video).unlink(missing_ok=True)
                    video=None
                db.execute("""UPDATE records SET status='done',stage='已保存杠铃分析',progress=1,
                    video=?,updated_at=? WHERE id=?""",(video,now(),row['id']))
            db.execute("""UPDATE records SET status='error', stage='分析已中断',
                error='服务重启中断了分析，请重新导入视频。', updated_at=?
                WHERE status IN ('queued','running')""", (now(),))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.database), timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, rid, metadata, options, video):
        stamp = now()
        with self.connect() as db:
            db.execute("""INSERT INTO records
                       (id,created_at,updated_at,status,progress,stage,metadata,options,video,poster,payload,error)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (rid, stamp, stamp, "queued", 0, "等待分析", dump(metadata),
                        dump(options), str(video), None, None, None))

    def update(self, rid, **values):
        allowed = {"status", "progress", "stage", "video", "poster", "payload", "error", "options"}
        if not values or not set(values) <= allowed:
            raise ValueError("Invalid record fields")
        if "options" in values:
            values['options'] = dump(values['options'])
        values["updated_at"] = now()
        with self.connect() as db:
            if "payload" in values:
                db.execute("BEGIN IMMEDIATE")
                record = db.execute('SELECT metadata FROM records WHERE id=?', (rid,)).fetchone()
                if record is None:
                    return
                values['summary'] = dump(self.summary(values['payload'], json.loads(record['metadata'])))
                values["payload"] = dump(values["payload"])
            db.execute("UPDATE records SET " + ",".join(k + "=?" for k in values)
                       + " WHERE id=?", [*values.values(), rid])

    @staticmethod
    def summary(payload, metadata):
        analysis=payload.get('analysis',{})
        result = {key:analysis.get(key) for key in
                  ('mean_velocity','peak_velocity','velocity_loss','rep_count','complete_rep_count')}
        if 'analysis' in payload:
            facts = set_insights(metadata, analysis, payload)
            verified = facts['status'] != 'limited'
            result['quality'] = 'ready' if verified else 'review'
            result['fastest_rep_speed_m_s'] = facts['speed']['fastest']['speed_m_s'] if verified else None
        return result

    @staticmethod
    def decode(row):
        if row is None: return None
        item = dict(row)
        if 'payload' not in item:
            item['payload'] = dump({'analysis':json.loads(item['summary'])})
        for key in ("metadata", "options", "payload"):
            item[key] = json.loads(item[key]) if item[key] else None
        return item

    def get(self, rid):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM records WHERE id=?", (rid,)).fetchone())

    def snapshot(self, known_revision=None):
        with self.connect() as db:
            db.execute('BEGIN')
            revision = db.execute('SELECT value FROM records_revision WHERE singleton=1').fetchone()[0]
            if known_revision == str(revision):
                return revision, None
            rows = db.execute("""SELECT id,created_at,updated_at,status,progress,stage,
                metadata,options,video,poster,error,summary FROM records ORDER BY created_at DESC""").fetchall()
        return revision, [self.decode(row) for row in rows]

    def list(self):
        return self.snapshot()[1]

    def edit(self, rid, metadata):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT payload FROM records WHERE id=?', (rid,)).fetchone()
            if row is None:
                return
            summary = self.summary(json.loads(row['payload']), metadata) if row['payload'] else {}
            db.execute("UPDATE records SET metadata=?, updated_at=?, summary=? WHERE id=?",
                       (dump(metadata), now(), dump(summary), rid))

    def completed_between(self, start, end):
        with self.connect() as db:
            # Include both boundary instants here, then apply the exact calendar
            # filter in training_report (SQLite date math rounds submilliseconds).
            rows = db.execute("""SELECT * FROM records WHERE status='done'
                AND julianday(created_at) BETWEEN julianday(?) AND julianday(?)""",
                (start.isoformat(), end.isoformat())).fetchall()
        return [self.decode(row) for row in rows]

    def prior(self, item):
        with self.connect() as db:
            rows = db.execute("""SELECT * FROM records WHERE status='done'
                AND (created_at < ? OR (created_at = ? AND id < ?))
                AND json_extract(metadata,'$.exercise') = ? ORDER BY created_at DESC,id DESC""",
                (item['created_at'], item['created_at'], item['id'], item['metadata'].get('exercise'))).fetchall()
        return [self.decode(row) for row in rows]

    def draft(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM drafts WHERE name='next_set'").fetchone()
        return json.loads(row['value']) if row else None

    def save_draft(self, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO drafts VALUES ('next_set',?)", (dump(value),))

    def clear_draft(self, source_id):
        with self.connect() as db:
            db.execute("DELETE FROM drafts WHERE name='next_set' AND json_extract(value,'$.source_id')=?", (source_id,))

    def remove_video(self, rid):
        item = self.get(rid)
        if item is None: return
        for key in ('video', 'poster'):
            if item[key]:
                path = Path(item[key])
                if path.parent.resolve() == self.media.resolve(): path.unlink(missing_ok=True)
        self.update(rid, video=None, poster=None)

    def movement_review(self, rid, starts):
        with self.connect() as db:
            row = db.execute('SELECT value FROM movement_reviews WHERE id=? AND start_a=? AND start_b=?',
                             (rid, *starts)).fetchone()
        return json.loads(row['value']) if row else None

    def save_movement_review(self, rid, value):
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM records WHERE id=?', (rid,)).fetchone():
                raise ValueError('训练记录已删除')
            db.execute('INSERT OR REPLACE INTO movement_reviews VALUES (?,?,?,?)',
                       (rid, *value['starts'], dump(value)))

    def pose_corrections(self, rid):
        with self.connect() as db:
            rows = db.execute('SELECT frame,value FROM pose_corrections WHERE id=? ORDER BY frame', (rid,)).fetchall()
        return [dict(frame=r['frame'], value=json.loads(r['value'])) for r in rows]

    def save_pose_correction(self, rid, value):
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM records WHERE id=?', (rid,)).fetchone():
                raise ValueError('训练记录已删除')
            if value['action'] == 'reset':
                db.execute('DELETE FROM pose_corrections WHERE id=? AND frame=?', (rid, value['frame']))
            else:
                db.execute('INSERT OR REPLACE INTO pose_corrections VALUES (?,?,?,?)',
                           (rid, value['frame'], dump(value), now()))

    def catalog(self):
        with self.connect() as db:
            rows=db.execute('SELECT * FROM catalog ORDER BY builtin DESC,rowid').fetchall()
        return {kind:[dict(r) for r in rows if r['kind']==kind] for kind in ('exercise','tag')}

    def save_catalog(self,kind,value,cid=None):
        if kind not in ('exercise','tag'): raise ValueError('目录类型无效')
        name=str(value.get('name','')).strip()
        icon=value.get('icon','other')
        if not 1<=len(name)<=40 or icon not in ('squat','deadlift','bench','row','other'): raise ValueError('名称须为 1–40 字，图标须从列表选择')
        with self.connect() as db:
            old=db.execute('SELECT * FROM catalog WHERE kind=? AND id=?',(kind,cid)).fetchone() if cid else None
            if cid and not old: raise ValueError('目录项不存在')
            cid=cid or 'custom_'+uuid.uuid4().hex[:12]
            try:
                if old: db.execute('UPDATE catalog SET name=?,icon=? WHERE kind=? AND id=?',(name,icon,kind,cid))
                else: db.execute('INSERT INTO catalog VALUES (?,?,?,?,0)',(kind,cid,name,icon))
            except sqlite3.IntegrityError: raise ValueError('已有同名项目')
        return self.catalog()

    def delete_catalog(self,kind,cid):
        if kind not in ('exercise','tag'): raise ValueError('目录类型无效')
        with self.connect() as db:
            old=db.execute('SELECT * FROM catalog WHERE kind=? AND id=?',(kind,cid)).fetchone()
            if not old: raise ValueError('目录项不存在')
            if old['builtin']: raise ValueError('内置动作可改名，不能删除')
            for row in db.execute('SELECT metadata FROM records'):
                metadata=json.loads(row['metadata'])
                if (kind=='exercise' and metadata.get('exercise')==cid) or (kind=='tag' and cid in metadata.get('tags',[])):
                    raise ValueError('已有训练使用此项目，请先在训练记录中更换或移除')
            db.execute('DELETE FROM catalog WHERE kind=? AND id=?',(kind,cid))
        return self.catalog()

    def delete(self, rid):
        item = self.get(rid)
        if item is None: return
        with self.connect() as db:
            db.execute("DELETE FROM records WHERE id=?", (rid,))
            db.execute('DELETE FROM movement_reviews WHERE id=?', (rid,))
            db.execute('DELETE FROM pose_corrections WHERE id=?', (rid,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='poses'").fetchone():
                db.execute("DELETE FROM poses WHERE id=?", (rid,))
            db.execute("DELETE FROM drafts WHERE json_extract(value,'$.source_id')=?", (rid,))
        for key in ("video", "poster"):
            if item[key]:
                path = Path(item[key])
                if path.parent.resolve() == self.media.resolve():
                    path.unlink(missing_ok=True)
