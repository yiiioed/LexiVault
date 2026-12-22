"""S5 read-only research registry. No online queries, no equivalence or graph decisions."""
from pathlib import Path
import sqlite3, json, unicodedata, re, uuid, gzip, hashlib, os, threading
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parent
SCHEMA_VERSION=1
TARGET_MIN=50000
NAMESPACE=uuid.UUID('c0516591-f3cc-48a2-b9a4-40d4ba56b5a4')
def normalize(value):
    # Conservative candidate key; preserve case, charges, Greek symbols, numbers and subscripts.
    return ' '.join(unicodedata.normalize('NFC',value).split())
def search_key(value):return normalize(value).casefold()
def keyword_id(source,external_id):return 'kw_'+uuid.uuid5(NAMESPACE,source+'\x1f'+external_id).hex
SCHEMA='''
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE sources(source TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE inputs(id INTEGER PRIMARY KEY,source TEXT REFERENCES sources(source),version TEXT NOT NULL,filename TEXT NOT NULL,sha256 TEXT NOT NULL,records INTEGER NOT NULL);
CREATE TABLE concepts(id TEXT PRIMARY KEY,source TEXT NOT NULL REFERENCES sources(source),external_id TEXT NOT NULL,name TEXT NOT NULL,normalized TEXT NOT NULL,search_key TEXT NOT NULL,definition TEXT NOT NULL,domains TEXT NOT NULL,source_version TEXT NOT NULL,source_url TEXT NOT NULL,language TEXT NOT NULL,raw_payload TEXT NOT NULL,UNIQUE(source,external_id));
CREATE TABLE expressions(keyword_id TEXT REFERENCES concepts(id) ON DELETE CASCADE,text TEXT NOT NULL,normalized TEXT NOT NULL,search_key TEXT NOT NULL,language TEXT NOT NULL,status TEXT NOT NULL CHECK(status IN('preferred','source_asserted','candidate')),PRIMARY KEY(keyword_id,text,language,status));
CREATE TABLE mappings(keyword_id TEXT REFERENCES concepts(id) ON DELETE CASCADE,relation TEXT NOT NULL,target TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'candidate',PRIMARY KEY(keyword_id,relation,target));
CREATE INDEX expressions_normalized ON expressions(normalized,keyword_id);
CREATE INDEX expressions_search ON expressions(search_key,keyword_id);
CREATE INDEX concepts_external ON concepts(external_id,source);
CREATE INDEX concepts_source ON concepts(source,id);
CREATE INDEX concepts_search ON concepts(search_key,id);
'''
VOCAB_DB_BYTES=354086912
VOCAB_DB_SHA256='b5a810fd378d579bb93871cc5c08b65177760c1c1f5c6e6772c472a5c4adb7fd'
_extract_lock=threading.Lock()
def _extract_vocabulary(runtime_root):
    """Restore the compressed vocabulary shipped with the repo into the data dir."""
    target=Path(runtime_root)/'shared'/'research_vocabulary.db'
    archive=ROOT/'resources'/'research_vocabulary.db.gz'
    if target.exists() or not archive.exists():return target if target.exists() else None
    with _extract_lock:
        if target.exists():return target
        target.parent.mkdir(parents=True,exist_ok=True)
        tmp=target.with_name(target.name+'.tmp')
        digest=hashlib.sha256();size=0
        try:
            with gzip.open(archive,'rb') as src,open(tmp,'wb') as dst:
                while True:
                    chunk=src.read(1<<20)
                    if not chunk:break
                    dst.write(chunk);digest.update(chunk);size+=len(chunk)
            if size!=VOCAB_DB_BYTES or digest.hexdigest()!=VOCAB_DB_SHA256:
                raise ValueError('词表压缩包校验失败')
            os.replace(tmp,target)
        except Exception:
            try:tmp.unlink()
            except OSError:pass
            raise
    return target
class VocabularyService:
    def __init__(self,runtime_root):
        # 优先使用随项目发布的词表资源（打包后自带）；
        # 若仓库中只有压缩包（research_vocabulary.db.gz），首次使用时自动解压到数据目录并校验；
        # 其次兼容旧部署的数据目录覆盖文件；找不到时直接报错由接口返回 503。
        candidates=[
            ROOT/'resources'/'research_vocabulary.db',
            Path(runtime_root)/'shared'/'research_vocabulary.db',
        ]
        found=next((p for p in candidates if p.exists()),None)
        if found is None:
            try:found=_extract_vocabulary(runtime_root)
            except Exception:found=None
        self.path=found or candidates[0]
    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA query_only=ON');db.execute('PRAGMA foreign_keys=ON')
            row=db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
            if not row or json.loads(row[0])!=SCHEMA_VERSION:raise ValueError('词表资源版本不支持')
            yield db
        finally:db.close()
    def info(self):
        with self.connection() as db:
            info={r[0]:json.loads(r[1]) for r in db.execute('SELECT key,value FROM metadata')}
            info['sources']=[json.loads(r[0]) for r in db.execute('SELECT payload FROM sources ORDER BY source')]
            return info
    def _item(self,db,r):
        d=dict(r);d['domains']=json.loads(d['domains']);d.pop('raw_payload',None);d.pop('search_key',None)
        d['aliases']=[dict(a) for a in db.execute("SELECT text,language,status FROM expressions WHERE keyword_id=? AND status!='preferred' ORDER BY text,language",(d['id'],))]
        d['mappings']=[dict(a) for a in db.execute('SELECT relation,target,status FROM mappings WHERE keyword_id=? ORDER BY relation,target',(d['id'],))]
        d['origin']='system';d['dedup_status']='not_validated_s6';d['auto_match_enabled']=False
        return d
    def get(self,kid):
        with self.connection() as db:
            r=db.execute('SELECT * FROM concepts WHERE id=?',(kid,)).fetchone()
            return self._item(db,r) if r else None
    def search(self,q='',source='',mode='prefix',offset=0,limit=50):
        q=normalize(q);key=search_key(q);params=[];where=[]
        if source:where.append('c.source=?');params.append(source)
        if q:
            if mode=='external':where.append('c.external_id=?');params.append(q)
            elif mode=='exact':where.append('c.id IN (SELECT keyword_id FROM expressions WHERE normalized=?)');params.append(q)
            elif mode=='prefix':
                # Binary prefix interval; U+10FFFF suffix safe for normal scientific expressions.
                where.append('c.id IN (SELECT keyword_id FROM expressions WHERE search_key>=? AND search_key<?)');params.extend([key,key+'\U0010ffff'])
            elif mode=='contains':where.append('c.id IN (SELECT keyword_id FROM expressions WHERE instr(search_key,?)>0)');params.append(key)
            else:raise ValueError('未知检索模式')
        clause=' WHERE '+' AND '.join(where) if where else ''
        with self.connection() as db:
            total=db.execute('SELECT count(*) FROM concepts c'+clause,params).fetchone()[0]
            rows=db.execute('SELECT c.* FROM concepts c'+clause+' ORDER BY c.search_key,c.id LIMIT ? OFFSET ?',params+[limit,offset]).fetchall()
            return {'total':total,'offset':offset,'limit':limit,'items':[self._item(db,r) for r in rows], 'mode':mode,'query':q}
