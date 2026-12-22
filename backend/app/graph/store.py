"""S3 SQLite authority. Fictional fixtures only; no file system access to PDFs."""
from pathlib import Path
import sqlite3,json,copy,uuid,hashlib,re,threading
from contextlib import contextmanager
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parent
SEED=json.loads((ROOT/'fixtures/seed.json').read_text(encoding='utf-8'))
RESOURCE='s3-fixture-v1'
SCHEMA='''
CREATE TABLE IF NOT EXISTS schema_versions(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS resource_versions(name TEXT PRIMARY KEY, version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_profile(id TEXT PRIMARY KEY, research_domains TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS library_source(id INTEGER PRIMARY KEY CHECK(id=1), path TEXT NOT NULL, scenario TEXT NOT NULL, last_success_at TEXT, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS papers(id TEXT PRIMARY KEY, payload TEXT NOT NULL, valid INTEGER NOT NULL CHECK(valid IN(0,1)));
CREATE TABLE IF NOT EXISTS paper_files(id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers(id), path TEXT, fingerprint TEXT, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS file_versions(id TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES paper_files(id), content_hash TEXT, version TEXT NOT NULL, UNIQUE(file_id,version));
CREATE TABLE IF NOT EXISTS abstracts(paper_id TEXT PRIMARY KEY REFERENCES papers(id), version TEXT NOT NULL, text TEXT NOT NULL, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS personal_keywords(id TEXT PRIMARY KEY, payload TEXT NOT NULL, deleted INTEGER NOT NULL CHECK(deleted IN(0,1)));
CREATE TABLE IF NOT EXISTS keyword_aliases(keyword_id TEXT NOT NULL REFERENCES personal_keywords(id) ON DELETE CASCADE, alias TEXT NOT NULL, PRIMARY KEY(keyword_id,alias));
CREATE TABLE IF NOT EXISTS keyword_match_rules(keyword_id TEXT PRIMARY KEY REFERENCES personal_keywords(id) ON DELETE CASCADE, enabled INTEGER NOT NULL CHECK(enabled IN(0,1)));
CREATE TABLE IF NOT EXISTS paper_keywords(id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers(id), keyword_id TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN('system','personal')), excluded INTEGER NOT NULL CHECK(excluded IN(0,1)), UNIQUE(paper_id,keyword_id));
CREATE TABLE IF NOT EXISTS keyword_evidence(id TEXT PRIMARY KEY, relation_id TEXT NOT NULL REFERENCES paper_keywords(id) ON DELETE CASCADE, kind TEXT NOT NULL CHECK(kind IN('auto','manual')), version TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS graph_preferences(keyword_id TEXT PRIMARY KEY, pinned INTEGER NOT NULL CHECK(pinned IN(0,1)));
CREATE TABLE IF NOT EXISTS operation_history(id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, before_state TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sync_outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, revision INTEGER NOT NULL, target TEXT NOT NULL CHECK(target IN('neo4j','vector')), status TEXT NOT NULL DEFAULT 'PENDING', event TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(revision,target));
CREATE TABLE IF NOT EXISTS backup_history(id INTEGER PRIMARY KEY, created_at TEXT, manifest TEXT);
CREATE TABLE IF NOT EXISTS workspace_keywords(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workspace_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
'''
def now():return datetime.now(timezone.utc).isoformat()
def dump(v):return json.dumps(v,ensure_ascii=False,separators=(',',':'))
def clone(v):return copy.deepcopy(v)
def connect(p,readonly=False):
    db=sqlite3.connect(p.as_uri()+'?mode=ro' if readonly else str(p),uri=readonly,timeout=10,isolation_level=None)
    db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON');db.execute('PRAGMA busy_timeout=10000')
    if not readonly:db.execute('PRAGMA journal_mode=WAL')
    else:db.execute('PRAGMA query_only=ON')
    return db
class Store:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.owners=set();self._ensure_lock=threading.Lock()
    def path(self,owner):
        if not isinstance(owner,str) or not re.fullmatch(r'[A-Za-z0-9_-]{4,64}',owner):raise ValueError('unknown account')
        return self.root/'users'/owner/'workspace.db'
    def ensure(self,owner):
        if owner in self.owners:return
        with self._ensure_lock:
            if owner in self.owners:return
            if not self.path(owner).exists():self.initialize(owner)
            self.owners.add(owner)
    def ensure_workspace(self,owner,library_path):
        if owner in self.owners:return
        with self._ensure_lock:
            if owner in self.owners:return
            if not self.path(owner).exists():self.initialize(owner,seed=False,library_path=library_path)
            self.owners.add(owner)

    def system(self):
        # 系统主题直接取自随项目发布的 seed.json，不再落盘 shared/system_vocabulary.db
        return [{k:v for k,v in clone(n).items() if k!='pinned'} for n in SEED['data'] if n.get('origin')=='system']
    def initialize(self,owner,seed=True,library_path=None):
        p=self.path(owner);p.parent.mkdir(parents=True,exist_ok=True);db=connect(p)
        try:
            from .library import MIGRATION
            db.executescript(SCHEMA+MIGRATION);db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM schema_versions').fetchone():
                db.execute('INSERT INTO schema_versions VALUES(1,?)',(now(),));db.execute('INSERT INTO resource_versions VALUES(?,?)',('system_vocabulary',RESOURCE));db.execute('INSERT INTO user_profile(id) VALUES(?)',(owner,));db.execute('INSERT INTO library_source VALUES(1,?,?,?,0)',(SEED['path'] if seed else (library_path or ''),SEED['scenario'] if seed else 'normal',now()))
                if seed:self.save(db,clone(SEED));self.enqueue(db,0,'seed')
            elif db.execute('SELECT max(version) FROM schema_versions').fetchone()[0]not in (1,2):raise RuntimeError('不支持的数据库版本')
            db.execute('INSERT OR IGNORE INTO schema_versions VALUES(2,?)',(now(),))
            if db.execute('SELECT id FROM user_profile').fetchone()[0]!=owner:raise RuntimeError('数据库账号不匹配')
            if db.execute("SELECT version FROM resource_versions WHERE name='system_vocabulary'").fetchone()[0]!=RESOURCE:raise RuntimeError('资源版本不匹配')
            db.commit()
        finally:db.close()
    @contextmanager
    def transaction(self,owner,write=False):
        self.ensure(owner)
        db=connect(self.path(owner));db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()
    def load(self,db):
        meta=dict(db.execute('SELECT * FROM library_source').fetchone())
        wsmode=db.execute("SELECT value FROM workspace_meta WHERE key='mode'").fetchone()
        data=[] if (wsmode and wsmode[0]=='workspace') else self.system()
        data+= [json.loads(r[0]) for r in db.execute('SELECT payload FROM workspace_keywords')]
        data+= [json.loads(r[0]) for r in db.execute('SELECT payload FROM personal_keywords')]
        for r in db.execute('SELECT payload,valid,id FROM papers'):
            n=json.loads(r['payload']);n['valid']=bool(r['valid']);a=db.execute('SELECT text,version,source FROM abstracts WHERE paper_id=?',(r['id'],)).fetchone();n['abstract']=a['text'] if a else '';n['abstract_version']=a['version'] if a else '';n['abstract_source']=a['source'] if a else '';data.append(n)
        pinned={r[0]:bool(r[1]) for r in db.execute('SELECT * FROM graph_preferences')};rules={r[0]:bool(r[1]) for r in db.execute('SELECT * FROM keyword_match_rules')}
        for n in data:
            if n['type']=='keyword':
                n['pinned']=pinned.get(n['id'],False)
                if n['origin']=='personal':n['enabled']=rules.get(n['id'],False);n['aliases']=[r[0] for r in db.execute('SELECT alias FROM keyword_aliases WHERE keyword_id=?',(n['id'],))]
        links=[]
        for r in db.execute('SELECT * FROM paper_keywords ORDER BY rowid'):
            ev=[json.loads(v[0]) for v in db.execute('SELECT payload FROM keyword_evidence WHERE relation_id=? ORDER BY rowid',(r['id'],))];e={'id':r['id'],'paper':r['paper_id'],'keyword':r['keyword_id'],'excluded':bool(r['excluded']),'evidence':ev};source(e);links.append(e)
        return {'data':data,'links':links,'scenario':meta['scenario'],'path':meta['path'],'revision':meta['revision'],'history':[r[0] for r in db.execute('SELECT label FROM operation_history ORDER BY id')], 'sync':{'state':'NOT_CONNECTED','projection_version':None,'pending':db.execute("SELECT count(*) FROM sync_outbox WHERE status='PENDING'").fetchone()[0]},'resource_version':RESOURCE,'last_success_at':meta['last_success_at']}
    def save(self,db,s):
        # Small fixture implementation: replace relation/word rows within one transaction. No user-supplied snapshots accepted.
        wsmode=db.execute("SELECT value FROM workspace_meta WHERE key='mode'").fetchone()
        is_ws=bool(wsmode and wsmode[0]=='workspace')
        base_systems={} if is_ws else {n['id']:n for n in self.system()}
        extra={n['id']:n for n in s['data'] if n.get('type')=='keyword' and n.get('origin')=='system' and n['id'] not in base_systems}
        systems={**base_systems,**extra};personal={n['id']:n for n in s['data'] if n.get('origin')=='personal'};papers={n['id']:n for n in s['data'] if n['type']=='paper'}
        if set(systems)&set(personal):raise ValueError('概念 ID 冲突')
        db.execute('DELETE FROM keyword_evidence');db.execute('DELETE FROM paper_keywords');db.execute('DELETE FROM graph_preferences');db.execute('DELETE FROM personal_keywords');db.execute('DELETE FROM workspace_keywords')
        for n in extra.values():
            db.execute('INSERT INTO workspace_keywords VALUES(?,?)',(n['id'],dump({k:v for k,v in n.items() if k!='pinned'})))
        for n in personal.values():
            payload={k:v for k,v in n.items() if k not in ('aliases','enabled','pinned')};db.execute('INSERT INTO personal_keywords VALUES(?,?,?)',(n['id'],dump(payload),int(n.get('deleted',False))));db.executemany('INSERT INTO keyword_aliases VALUES(?,?)',[(n['id'],a) for a in dict.fromkeys(n.get('aliases',[]))]);db.execute('INSERT INTO keyword_match_rules VALUES(?,?)',(n['id'],int(n.get('enabled',False))))
        for n in papers.values():
            db.execute('INSERT INTO papers VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,valid=excluded.valid',(n['id'],dump({k:v for k,v in n.items() if k!='abstract'}),int(n['valid'])));db.execute('INSERT INTO abstracts VALUES(?,?,?,?) ON CONFLICT(paper_id) DO UPDATE SET version=excluded.version,text=excluded.text,source=excluded.source',(n['id'],n.get('abstract_version') or 'abstract-mock-v1',n.get('abstract') or '',n.get('abstract_source') or 'synthetic_fixture'))
            if not is_ws:
                # Empty real path/hash: these are explicitly fictional versions.
                db.execute('INSERT OR IGNORE INTO paper_files VALUES(?,?,NULL,NULL,?)',('fixture-'+n['id'],n['id'],'synthetic_fixture'));db.execute('INSERT OR IGNORE INTO file_versions VALUES(?,?,NULL,?)',('fixture-version-'+n['id'],'fixture-'+n['id'],n['version']))
        for n in s['data']:
            if n['type']=='keyword' and n.get('pinned'):db.execute('INSERT INTO graph_preferences VALUES(?,1)',(n['id'],))
        for e in s['links']:
            k=e['keyword'];origin='system' if k in systems else 'personal'
            if k not in systems and k not in personal:raise ValueError('未知概念')
            db.execute('INSERT INTO paper_keywords VALUES(?,?,?,?,?)',(e['id'],e['paper'],k,origin,int(e.get('excluded',False))))
            for v in e['evidence']:
                eid=hashlib.sha256((e['id']+dump(v)).encode()).hexdigest();db.execute('INSERT INTO keyword_evidence VALUES(?,?,?,?,?)',(eid,e['id'],v['kind'],v['version'],dump(v)))
        db.execute('UPDATE library_source SET path=?,scenario=? WHERE id=1',(s['path'],s['scenario']))
    def enqueue(self,db,rev,event):
        db.executemany('INSERT INTO sync_outbox(revision,target,event,created_at) VALUES(?,?,?,?)',[(rev,t,event,now()) for t in ('neo4j','vector')])
def source(e):
    a=any(v['kind']=='auto' for v in e['evidence']);m=any(v['kind']=='manual' for v in e['evidence']);e['source']='dual' if a and m else 'auto' if a else 'manual' if m else None
