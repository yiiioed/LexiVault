"""Server-side fixture rules. Full semantic validation is S6, real input S4."""
import re,unicodedata,uuid
from .store import source,clone,SEED
SCENARIOS={'normal','unconfigured','first','processing','empty','noabstract','partial','offline','lag','index','denied'}
EMPTY={'empty','unconfigured','first'}
def norm(s):return re.sub(r'\s+',' ',unicodedata.normalize('NFC',s).strip())
def fold(s):return norm(s).replace('₄','4')
def terms(s):return [n for n in s['data'] if n['type']=='keyword' and not n.get('deleted')]
def papers(s):return [n for n in s['data'] if n['type']=='paper' and n['valid']] if s['scenario'] not in EMPTY else []
def find(s,id):return next((n for n in s['data'] if n['id']==id),None)
def fail(msg):raise ValueError(msg)
def guard(s):
    if s['scenario'] in ('index','denied'):fail('模拟索引不可用或权限拒绝，禁止写入。')
def check(s,name,skip=None,context=None):
    name=norm(name);c=[]
    def r(status,msg,**kw):return dict(status=status,message=msg,candidates=c,**kw)
    if s['scenario'] in ('index','denied'):return r('blocked','模拟校验不可用，禁止写入。')
    if not name:return r('blocked','请输入主题名称')
    def same(a):return fold(a)==fold(name) or (not re.fullmatch('[A-Z0-9]+',a) and fold(a).lower()==fold(name).lower())
    c=[n for n in terms(s) if n['id']!=skip and any(same(a) for a in [n['name'],*n.get('aliases',[])])]
    if len(c)==1:return r('equivalent','预设已核验别名或名称：只能复用，不可重复创建。')
    if len(c)>1:
        if name=='Transformer' and context and context['text']=='Transformer' and 'Transformer 在神经网络架构中' in context['context']:return r('confirm','预设原文语境支持神经网络架构，请确认。',allowed='k18')
        return r('unresolved','同名异义，证据不足；禁止提交。')
    if name in ('学习算法','界面阻抗'):
        c=[n for n in terms(s) if n['id']==('k7' if name=='学习算法' else 'k4')];return r('unresolved','预设疑似重复，禁止直接合并。')
    if name=='NMC622 / NMC811':
        c=[n for n in terms(s) if n['id'] in ('k10','k11')];return r('conflict','预设硬性冲突：不同材料组成，不可合并。')
    return r('new','演示词表未找到候选（不代表真实全库查重）。')
def new(s,name,definition):
    n=dict(id='k'+uuid.uuid4().hex,type='keyword',name=norm(name),definition=definition,aliases=[],origin='personal',enabled=False,deleted=False,x=480,y=140);s['data'].append(n);return n
def relation(s,p,k):
    return next((e for e in s['links'] if e['paper']==p and e['keyword']==k),None)
def new_edge(s,p,k):
    e=dict(id='e'+uuid.uuid4().hex,paper=p,keyword=k,excluded=False,evidence=[]);s['links'].append(e);return e
def offset(text,sub):return len(text[:text.index(sub)].encode('utf-16-le'))//2
def match(s,n):
    for p in papers(s):
        if not p['abstract'] or (s['scenario']=='noabstract' and p['id']=='p8'):continue
        text=next((a for a in [n['name'],*n.get('aliases',[])] if a and a in p['abstract']),None);e=relation(s,p['id'],n['id'])
        if e:e['evidence']=[v for v in e['evidence'] if v['kind']!='auto']
        if n['enabled'] and text:
            e=e or new_edge(s,p['id'],n['id']);e['evidence'].append(dict(kind='auto',text=text,version='abstract-mock-v1',offset=offset(p['abstract'],text)))
        if e:source(e)
def personal(s,id):
    n=find(s,id)
    if not n or n.get('origin')!='personal' or n.get('deleted'):fail('仅可维护有效个人词条')
    return n
def selection(s,pid,sel):
    p=next((n for n in papers(s) if n['id']==pid),None)
    if not p:fail('无有效论文')
    a=sel['abstract'];page=sel['page'];text=p['abstract'] if a else p['pages'][page-1] if 1<=page<=len(p['pages']) else ''
    if a and s['scenario']=='noabstract' and pid=='p8':fail('摘要不可用')
    version='abstract-mock-v1' if a else p['version'];start=sel['offset']*2;raw=text.encode('utf-16-le');end=start+len(sel['text'].encode('utf-16-le'))
    if not sel['text'] or version!=sel['version'] or raw[start:end]!=sel['text'].encode('utf-16-le'):fail('选区或版本无效')
    return dict(text=sel['text'],offset=sel['offset'],page=page,version=version,abstract=a,context=text)
def perform(s,action,a):
    if action=='scenario':s['scenario']=a['value'];return None,None
    if action=='configure':s['path']=a['path'];s['scenario']='first';return None,None
    if action=='reset':s.update(clone(SEED));return None,None
    guard(s)
    if action=='create':
        if check(s,a['name'])['status']!='new':fail('未通过模拟查重')
        n=new(s,a['name'],a['definition']);n['enabled']=a['enabled'];match(s,n);return n,'新增个人词条'
    if action=='edit':
        n=personal(s,a['id']);name=norm(a['name']);rename=name!=norm(n['name'])
        if rename and (fold(name).lower()!=fold(n['name']).lower() or check(s,name,n['id'])['status']!='new'):fail('仅支持保守格式修正，身份迁移待 S8')
        n.update(name=name,definition=a['definition'],enabled=a['enabled']);match(s,n);return n,'修改个人词条'
    if action=='remove':personal(s,a['id'])['deleted']=True;return None,'删除个人词条'
    if action=='pin':
        n=find(s,a['id'])
        if not n or n['type']!='keyword' or n.get('deleted'):fail('无有效主题')
        n['pinned']=not n.get('pinned',False);return None,'置顶设置'
    if action=='exclude':
        e=next((e for e in s['links'] if e['id']==a['id']),None)
        if not e or not e['source'] or not any(n['id']==e['paper'] for n in papers(s)) or not any(n['id']==e['keyword'] for n in terms(s)):fail('关系无有效证据')
        if s['scenario']=='noabstract' and e['paper']=='p8' and e['source']=='auto':fail('关系无有效证据')
        e['excluded']=a['flag'];return e,'排除关系' if a['flag'] else '恢复关系'
    if action=='annotate':
        sel=selection(s,a['paper'],a['selection']);r=check(s,a['name'],context=sel);target=a['target']
        if target:
            if not ((r['status']=='equivalent' and r['candidates'][0]['id']==target) or (r['status']=='confirm' and r['allowed']==target)):fail('不能绕过等价校验')
            n=find(s,target)
        else:
            if r['status']!='new':fail('未解决候选')
            n=new(s,a['name'],a['definition'])
        e=relation(s,a['paper'],n['id'])
        if e and e['excluded'] and not a['restore']:fail('该关系已排除，需要确认恢复')
        e=e or new_edge(s,a['paper'],n['id'])
        if a['restore']:e['excluded']=False
        v={**sel,'kind':'manual'};v.pop('context')
        if not any(x['kind']=='manual' and all(x.get(k,False if k=='abstract' else None)==v[k] for k in ('text','version','page','offset','abstract')) for x in e['evidence']):e['evidence'].append(v)
        source(e)
        if a['enabled'] and n['origin']=='personal':n['enabled']=True;match(s,n)
        return e,'手动标记'
    fail('未知操作')
