"""Single flat local directory, conservative transactional snapshots, no network."""
import os,time,json,uuid,math,threading
from pathlib import Path
from .store import dump,now
from .local_pdf import *
MIGRATION='''CREATE TABLE IF NOT EXISTS local_library(id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL DEFAULT 'synthetic_fixture', configured_path TEXT NOT NULL DEFAULT '', verified_path TEXT NOT NULL DEFAULT '', root_identity TEXT, status TEXT NOT NULL DEFAULT 'unconfigured', last_attempt TEXT, last_success TEXT, report TEXT NOT NULL DEFAULT '{}');
INSERT OR IGNORE INTO local_library(id) VALUES(1);
CREATE TABLE IF NOT EXISTS local_pdf_cache(hash TEXT PRIMARY KEY, parser TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS local_pdf_stats(file_id TEXT PRIMARY KEY REFERENCES paper_files(id), signature TEXT NOT NULL);
'''

def library(db):
    r=dict(db.execute('SELECT * FROM local_library WHERE id=1').fetchone());r['report']=json.loads(r['report']);return r

def configure(db,path,root_data):
    p=Path(path).expanduser()
    if not p.is_absolute():raise ScanError('请输入本机绝对目录路径')
    p=p.resolve(strict=False); data=Path(root_data).resolve()
    if p==data or data in p.parents or p in data.parents:raise ScanError('文献目录必须与运行数据目录分离')
    old=library(db);same=old['configured_path']==str(p)
    # Explicitly reselecting same path authorizes revalidation of a replaced volume.
    db.execute("UPDATE local_library SET mode='local_pdf',configured_path=?,status='pending',root_identity=NULL,last_attempt=NULL,report='{}' WHERE id=1",(str(p),))
    if old['mode']!='local_pdf':
        # Fixture records remain archived in the original DB, never included in real state.
        db.execute("UPDATE papers SET valid=0 WHERE id IN (SELECT paper_id FROM paper_files WHERE status='synthetic_fixture')")
    return str(p)

def inventory(root):
    if not root.is_dir():raise ScanError('目录不存在或不可访问')
    stat=root.stat();items={}
    with os.scandir(root) as entries:
        for entry in entries:
            if not entry.name.lower().endswith('.pdf'):continue
            if entry.is_dir(follow_symlinks=False):continue
            path=Path(entry.path)
            if entry.is_symlink() or getattr(path,'is_junction',lambda:False)():raise ScanError('目录含 PDF 链接，不能确认完整快照：'+entry.name)
            if not entry.is_file(follow_symlinks=False):raise ScanError('目录含非普通 PDF：'+entry.name)
            items[str(path)]=signature(entry.stat(follow_symlinks=False))
    return root_identity(stat),items

def scan(db,store,force=True):
    L=library(db);root=Path(L['configured_path']);start=time.monotonic();report={'files':0,'parsed':0,'cached':0,'papers':0,'abstracts':0,'errors':[]}
    if L['mode']!='local_pdf' or not L['configured_path']:raise ScanError('请先配置目录')
    try:
        rootid,items=inventory(root);report['files']=len(items)
        if L['root_identity'] and json.loads(L['root_identity'])!=rootid:raise ScanError('目录或卷身份发生变化，请重新确认目录')
    except (OSError,ScanError) as e:
        report['errors']=[str(e)];db.execute('UPDATE local_library SET status=?,last_attempt=?,report=? WHERE id=1',('offline',now(),dump(report)));return report
    existing={r['path']:dict(r) for r in db.execute("SELECT f.*,s.signature FROM paper_files f LEFT JOIN local_pdf_stats s ON s.file_id=f.id WHERE f.status='active'")}
    if not force and L['status']=='ready' and L['verified_path']==str(root) and set(items)==set(existing) and all(existing[p]['signature'] and json.loads(existing[p]['signature'])==list(sig) for p,sig in items.items()):return L['report']
    records=[];temp_cache={}
    for path,sig in sorted(items.items()):
        try:
            # Always hash on explicit / periodic full scan; reuse parse cache by hash and rule.
            b,_=read_bytes(Path(path),sig);h=sha(b)
            cached=temp_cache.get(h)
            if cached is None:
                row=db.execute('SELECT payload FROM local_pdf_cache WHERE hash=? AND parser=?',(h,RULE)).fetchone();cached=json.loads(row[0]) if row else None
            if cached is None:cached=parse_pdf(b,Path(path).name);report['parsed']+=1;temp_cache[h]=cached
            else:report['cached']+=1
            records.append((path,sig,h,cached))
        except Exception as e:report['errors'].append({'file':Path(path).name,'reason':str(e)[:400]})
    try:
        rid2,items2=inventory(root)
        if rid2!=rootid or items2!=items:report['errors'].append('扫描期间目录或文件发生变化')
    except (OSError,ScanError) as e:report['errors'].append(str(e))
    if report['errors']:
        db.execute('UPDATE local_library SET status=?,last_attempt=?,report=? WHERE id=1',('partial',now(),dump(report)));return report
    # Prior work IDs by validated full content hash; cross-content DOI + title agreement only.
    oldpapers={r['id']:json.loads(r['payload']) for r in db.execute("SELECT id,payload FROM papers WHERE id LIKE 'lp-%'")}
    byhash={r['content_hash']:r['paper_id'] for r in db.execute("SELECT v.content_hash,f.paper_id FROM file_versions v JOIN paper_files f ON f.id=v.file_id WHERE v.content_hash IS NOT NULL AND f.paper_id LIKE 'lp-%'")}
    grouped={}; assigned={};activeids=set()
    for path,sig,h,m in records:
        pid=byhash.get(h) or assigned.get(h)
        if not pid and m['doi'] and m['title'] and m['title_source']=='pdf_metadata':
            candidates=[p for p,x in oldpapers.items() if x.get('doi')==m['doi'] and x.get('title_source')=='pdf_metadata' and key(x.get('name',''))==key(m['title']) and (not x.get('year') or not m['year'] or x['year']==m['year']) and (not x.get('author') or not m['author'] or key(x['author'])==key(m['author']))]
            if len(candidates)==1:pid=candidates[0]
        if not pid:pid='lp-'+uuid.uuid4().hex
        assigned[h]=pid;grouped.setdefault(pid,[]).append((path,sig,h,m))
        oldpapers.setdefault(pid,{'name':m['title'],'doi':m['doi'],'title_source':m['title_source'],'year':m['year'],'author':m['author']})
    # Compare snapshots, do not enqueue on unchanged content or path.
    changed=(L['verified_path']!=str(root) or set(existing)!=set(items) or any(existing.get(p,{}).get('fingerprint')!=h or existing.get(p,{}).get('signature')!=dump(sig) for p,sig,h,m in records))
    if not changed and L['last_success'] is None:changed=True
    db.execute("UPDATE papers SET valid=0 WHERE id LIKE 'lp-%'")
    db.execute("UPDATE paper_files SET status='missing' WHERE status='active'")
    # Reuse same path+hash or unique renamed missing reference. Preserve version history.
    prior=[dict(r) for r in db.execute("SELECT * FROM paper_files WHERE paper_id LIKE 'lp-%'")];used=set();paths=set(items)
    for pid,group in grouped.items():
        # Prefer previous selected version if still available, otherwise deterministic reliable candidate.
        prev=oldpapers.get(pid,{}).get('version');chosen=next((x for x in group if x[2]==prev),None) or sorted(group,key=lambda x:(not bool(x[3]['abstract']),x[2]))[0]
        path,sig,h,m=chosen;title=m['title'] or ('未核验标题 · '+Path(path).stem)
        pos=len(activeids);x=485+300*math.cos(2*math.pi*pos/max(1,len(grouped)));y=382+270*math.sin(2*math.pi*pos/max(1,len(grouped)))
        prov={**m['abstract_provenance'],'file_version':h};av='abs-'+sha((h+RULE+m['abstract']).encode())
        payload={'id':pid,'type':'paper','name':title,'author':m['author'] or '未提取','year':m['year'],'version':h,'valid':True,'page_count':m['page_count'],'abstract_version':av,'abstract_provenance':prov,'title_source':m['title_source'],'title_page':m['title_page'],'author_source':m['author_source'],'year_source':m['year_source'],'doi':m['doi'],'doi_source':m['doi_source'],'file_count':len(group),'file_name':Path(path).name,'local':True,'x':x,'y':y}
        db.execute('INSERT INTO papers VALUES(?,?,1) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,valid=1',(pid,dump(payload)))
        db.execute('INSERT INTO abstracts VALUES(?,?,?,?) ON CONFLICT(paper_id) DO UPDATE SET version=excluded.version,text=excluded.text,source=excluded.source',(pid,av,m['abstract'],'local_pdf' if m['abstract'] else 'missing'))
        activeids.add(pid)
        for p,sig,h,m in group:
            row=next((r for r in prior if r['path']==p and r['fingerprint']==h and r['paper_id']==pid and r['id'] not in used),None)
            if not row:
                ren=[r for r in prior if r['fingerprint']==h and r['paper_id']==pid and r['path'] not in paths and r['id'] not in used]
                if len(ren)==1:row=ren[0]
            fid=row['id'] if row else 'lf-'+uuid.uuid4().hex;used.add(fid)
            db.execute("INSERT INTO paper_files VALUES(?,?,?,?, 'active') ON CONFLICT(id) DO UPDATE SET path=excluded.path,fingerprint=excluded.fingerprint,status='active'",(fid,pid,p,h))
            db.execute('INSERT OR IGNORE INTO file_versions VALUES(?,?,?,?)',('lv-'+sha((fid+h).encode()),fid,h,h));db.execute('INSERT INTO local_pdf_stats VALUES(?,?) ON CONFLICT(file_id) DO UPDATE SET signature=excluded.signature',(fid,dump(sig)))
    for h,m in temp_cache.items():db.execute('INSERT INTO local_pdf_cache VALUES(?,?,?) ON CONFLICT(hash) DO UPDATE SET parser=excluded.parser,payload=excluded.payload',(h,RULE,dump(m)))
    report.update(papers=len(grouped),abstracts=sum(bool(json.loads(db.execute('SELECT payload FROM papers WHERE id=?',(p,)).fetchone()[0])['abstract_provenance']['status']=='extracted') for p in activeids),elapsed_ms=round((time.monotonic()-start)*1000),changed=changed)
    db.execute('UPDATE local_library SET verified_path=?,root_identity=?,status=?,last_attempt=?,last_success=?,report=? WHERE id=1',(str(root),dump(rootid),'ready',now(),now(),dump(report)))
    if changed:
        db.execute('UPDATE library_source SET revision=revision+1,last_success_at=? WHERE id=1',(now(),));rev=db.execute('SELECT revision FROM library_source WHERE id=1').fetchone()[0];store.enqueue(db,rev,'local_pdf_scan')
    return report

def real_state(db,s):
    L=library(db)
    if L['mode']!='local_pdf':return s
    # Keep demo vocabulary/operations separate from actual graph; only real paper records are visible.
    return {**s,'data':[n for n in s['data'] if n['type']=='paper' and n.get('local')],'links':[], 'history':[], 'path':L['configured_path'],'scenario':{'ready':'normal','partial':'partial','offline':'offline','pending':'first','unconfigured':'unconfigured'}.get(L['status'],'first') if not L['last_success'] else {'ready':'normal','partial':'partial','offline':'offline','pending':'offline'}.get(L['status'],'offline'),'library':L,'last_success_at':L['last_success']}

def verified_file(db,pid,version):
    L=library(db)
    if L['mode']!='local_pdf' or not L['last_success'] or L['configured_path']!=L['verified_path']:raise ScanError('当前目录未完成可信扫描')
    root=Path(L['verified_path'])
    if root_identity(root.stat())!=json.loads(L['root_identity'] or 'null'):raise ScanError('目录身份变化，请同步')
    row=db.execute('SELECT payload,valid FROM papers WHERE id=?',(pid,)).fetchone()
    if not row or not row['valid'] or not json.loads(row['payload']).get('local') or version!=json.loads(row['payload'])['version']:raise ScanError('论文或版本已失效')
    for ref in db.execute("SELECT path FROM paper_files WHERE paper_id=? AND fingerprint=? AND status='active'",(pid,version)):
        p=Path(ref[0]);
        try:
            if p.parent!=root or p.resolve().parent!=root:continue
            b,_=read_bytes(p,stable=False)
            if sha(b)==version:return b
        except (OSError,ScanError):continue
    raise ScanError('原始文件已变化、缺失或不可读取，请同步')
