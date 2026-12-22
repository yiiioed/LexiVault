"""S4 local-only PDF parser. PDFium reads bytes; never writes PDF or uses network.
All evidence offsets refer to extracted page text (PDFium), not PDF byte offsets.
"""
from pathlib import Path
import re, hashlib, os, time, threading, unicodedata, json, statistics, ctypes
import pypdfium2 as pdfium
import pypdfium2.raw as raw
from .store import dump, now

RULE='local-pdf-v4'
MAX_BYTES=256*1024*1024
PDF_LOCK=threading.RLock()  # PDFium C library is not thread-safe.
class ScanError(ValueError):pass

def signature(st):return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
def root_identity(st):return [st.st_dev,st.st_ino]
def sha(b):return hashlib.sha256(b).hexdigest()
def read_bytes(path, expected=None, stable=True):
    if path.is_symlink() or getattr(path,'is_junction',lambda:False)():raise ScanError('不读取链接或重解析点')
    st=path.stat()
    if not path.is_file() or st.st_size>MAX_BYTES or st.st_size<16:raise ScanError('非普通 PDF 文件、空文件或超过 256 MiB')
    if stable and time.time_ns()-st.st_mtime_ns<2_000_000_000:raise ScanError('文件刚写入，等待稳定后重试')
    if expected is not None and signature(st)!=tuple(expected):raise ScanError('文件状态已改变')
    with path.open('rb') as f:
        if signature(os.fstat(f.fileno()))!=signature(st):raise ScanError('文件已替换')
        b=f.read(MAX_BYTES+1)
        if signature(os.fstat(f.fileno()))!=signature(st):raise ScanError('读取时文件变化')
    if signature(path.stat())!=signature(st) or len(b)!=st.st_size:raise ScanError('读取时文件变化')
    if b'%PDF-' not in b[:1024] or not re.search(rb'%%EOF\s*$',b[-4096:]):raise ScanError('PDF 文件头/结束标记异常，可能未下载完成')
    return b,signature(st)

def clean(s):
    # PDFium discretionary hyphen control marker + physical line wrap.
    s=re.sub(r'\x02[ \t]*\r?\n[ \t]*','',s)
    s=s.replace('\x02','-').replace('\xad','')
    return re.sub(r'\s+',' ',s).strip()
def key(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
DOI=re.compile(r'10\.\d{4,9}/[-._;()/:A-Z0-9]+',re.I)
def dois(s):return {v.rstrip('.,;:').lower() for v in DOI.findall(s)}
START=re.compile(r'(?im)^[ \t\u00a0]*(?:a[ \t]*b[ \t]*s[ \t]*t[ \t]*r[ \t]*a[ \t]*c[ \t]*t\b|摘[ \t\u00a0]*要|abstrak\b)[ \t\u00a0]*[:：.\-–—]?[ \t\u00a0]*')
END=re.compile(r'(?im)(?:^[ \t\u00a0]*(?:key[ \t]*words?\b|index terms\b|关键词|关键字|PACS\s*[:：]|(?:\d+\s*[.、]?\s*)?(?:introduction\b|引\s*言|绪论)|abstract\b|abstrak\b|references\b|acknowledg(?:e)?ments\b|copyright\b|©|citation\s*[:：]|article history\b)|[ \t]+(?:KEYWORDS|Keywords|Key words|关键词)\s*[:：])')
BAD=re.compile(r'(?im)^\s*(?:article in press\s*$|just accepted\s*$|page \d+|downloaded from|www\.|https?://|copyright\b|©|\d+\s*/\s*\d+\s*$)')

def extract_abstract(pages):
    # Require explicit start + explicit end. Cross-page only when next page begins with continuation text;
    # if boundary or header removal uncertain, do not promote it to trusted abstract.
    for pi,p in enumerate(pages):
        for m in START.finditer(p):
            tail=p[m.end():];end=END.search(tail); spans=[]
            if end:spans=[(pi,m.end(),m.end()+end.start())]
            elif pi+1<len(pages):
                nxt=pages[pi+1];end=END.search(nxt)
                head=re.match(r'(?i)(?:[ \t]*(?:ARTICLE IN PRESS|JUST ACCEPTED)[ \t]*\r?\n)+',nxt);skip=head.end() if head else 0
                if end and skip<end.start()<3500 and not BAD.search(nxt[skip:end.start()]) and not BAD.search(tail):
                    spans=[(pi,m.end(),len(p)),(pi+1,skip,end.start())]
            if not spans:continue
            chunks=[pages[i][a:b] for i,a,b in spans];txt=clean('\n'.join(chunks))
            if not 80<=len(txt)<=12000 or BAD.search('\n'.join(chunks)) or not re.search(r'[.!?。！？；;][\s\)\]”’]*$',txt):continue
            return txt,{'status':'extracted','method':'explicit_heading_boundary','rule':RULE,'spans':[{'page':i+1,'start':a,'end':b,'raw':pages[i][a:b]} for i,a,b in spans]}
    return '',{'status':'needs_review' if any(p.strip() for p in pages) else 'no_text_layer','method':None,'rule':RULE,'spans':[],'reason':'未找到可靠的摘要起止边界；不把正文当摘要'}

def title_from_text(pages,filename):
    # Filename only a locator hint. Return actual contiguous text from PDF, never the filename as a title.
    hint=re.sub(r'_W\d+$','',Path(filename).stem); h=key(hint)
    if len(h)<24:return None
    for pi,p in enumerate(pages):
        lines=p.splitlines()[:45]
        for i in range(len(lines)):
            if len(key(lines[i]))<10 or not h.startswith(key(lines[i])[:min(35,len(key(lines[i])))]):continue
            for j in range(i+1,min(i+7,len(lines))+1):
                v=clean(' '.join(lines[i:j]));k=key(v)
                if len(k)<24:continue
                # Require entire filename prefix or full visible line group; include final continuation line only
                # when it completes a truncated filename, not arbitrary author lines.
                if k.startswith(h) and len(k)<=len(h)+100:return v,pi+1
                if h==k:return v,pi+1
    return None

def layout_lines(tp,text):
    chars=[];indices=[]
    for i in range(tp.count_chars()):
        u=raw.FPDFText_GetUnicode(tp.raw,i)
        if not 0<u<=0x10ffff:continue
        k=key(chr(u))
        for c in k:chars.append(c);indices.append(i)
    allkey=''.join(chars);cursor=0;out=[];pos=0
    for line in text.splitlines(keepends=True):
        a=pos;pos+=len(line);k=key(line)
        if len(k)<4:continue
        idx=allkey.find(k,cursor)
        if idx<0:idx=allkey.find(k)
        if idx<0:continue
        cursor=idx+len(k);sample=indices[idx:idx+len(k):max(1,len(k)//15)]
        try:
            boxes=[tp.get_charbox(i) for i in sample];ys=[(b[1]+b[3])/2 for b in boxes];h=[b[3]-b[1] for b in boxes];x=min(b[0] for b in boxes);w=statistics.median(raw.FPDFText_GetFontWeight(tp.raw,i) for i in sample)
            out.append(dict(a=a,b=pos,text=line,y=statistics.median(ys),x=x,h=statistics.median(h),w=w))
        except Exception:continue
    return out

def paragraph_groups(lines):
    # Separate blocks by physical spacing. No semantic guessing or whole-body search.
    groups=[];g=[]
    for l in lines:
        if g:
            prev=g[-1];delta=prev['y']-l['y'];typ=statistics.median([max(1,x['h']) for x in g[-5:]])
            # Native paragraph spacing varies by publication; body lines normally 1.4–2.8 glyph heights.
            if delta<0.8 or delta>max(19,typ*3.25) or abs(l['x']-prev['x'])>55:
                groups.append(g);g=[]
        g.append(l)
    if g:groups.append(g)
    return groups

def unlabeled_abstract(pages,layouts,title):
    """Small set of verified front-matter layout patterns. Refuse ambiguous boundaries."""
    for pi,(p,lines) in enumerate(zip(pages,layouts)):
        if pi>1:break
        journal=None;spans=[]
        if re.search(r'(?i)NATURE COMMUNICATIONS\s*\|',p) and 'ARTICLE' in p[:100]:
            journal='nature_communications'
            stop=re.search(r'(?im)^\s*https?://doi\.org/[^\r\n]+',p)
            if stop:
                ls=[l for l in lines if l['b']<=stop.start()+2]
                # Title/byline to abstract is a large physical gap; internal line spacing smaller.
                cuts=[i for i in range(1,len(ls)) if ls[i-1]['y']-ls[i]['y']>38 and len(clean(ls[i]['text']))>=45 and len(clean(p[ls[i]['a']:stop.start()]))>=300]
                if cuts:spans=[(ls[cuts[-1]]['a'],stop.start())]
        elif re.search(r'(?i)Scientific Reports\s*\|',p[:400]):
            journal='scientific_reports'
            for i,l in enumerate(lines[1:],1):
                prev=lines[i-1]
                # Bold abstract begins below smaller byline and ends at normal-weight body.
                if l['w']>=500 and l['h']<9 and len(clean(l['text']))>=65 and prev['y']-l['y']>13 and len(clean(p[:l['a']]))<1700:
                    j=i
                    while j+1<len(lines) and lines[j+1]['w']>=500 and 0<lines[j]['y']-lines[j+1]['y']<20:j+=1
                    if j+1<len(lines) and lines[j+1]['w']<500 and lines[j]['y']-lines[j+1]['y']>18:spans.append((l['a'],lines[j]['b']))
        elif re.search(r'(?i)Nature Energy\s*\|',p[:400]):
            journal='nature_energy'
            for g in paragraph_groups(lines):
                a,b=g[0]['a'],g[-1]['b'];nxt=next((x for x in lines if x['a']>=b),None)
                if nxt and len(g)>=5 and g[0]['x']>120 and nxt['x']<g[0]['x']-80 and len(clean(p[:a]))<1800:spans.append((a,b))
        elif 'The Electrochemical Society' in p[:5000] and '©' in p[:5000]:
            journal='electrochemical_society'
            stop=re.search(r'(?m)^©',p)
            if stop:
                ls=[l for l in lines if l['b']<=stop.start()]
                cuts=[i for i in range(1,len(ls)) if ls[i-1]['y']-ls[i]['y']>12 and ls[i]['x']<ls[i-1]['x']-20 and len(clean(p[ls[i]['a']:stop.start()]))>=350 and re.search(r'(?i)university|laboratory|corporation|institute',p[:ls[i]['a']])]
                if cuts:spans=[(ls[cuts[-1]]['a'],stop.start())]
        else:
            journal='received_keywords_or_intro'
            date=re.search(r'(?im)^.*(?:received[^\r\n]{0,120}accepted|收到修改稿)[^\r\n]*\r?$',p[:1800])
            if date:
                stop=END.search(p,date.end())
                if stop:spans=[(date.end(),stop.start())]
        valid=[]
        for a,b in spans:
            v=clean(p[a:b]);
            if not 250<=len(v)<=4000 or not re.search(r'[.!?。！？][”’)]?$',v) or BAD.search(p[a:b]):continue
            if re.search(r'(?im)^\s*(?:abstract\b|introduction\b|references\b|keywords\b|关键词|\d+\s*引\s*言)',p[a:b]):continue
            if len([l for l in lines if a<=l['a']<b])<4:continue
            valid.append((a,b,v))
        if len(valid)==1:
            a,b,v=valid[0];return v,{'status':'extracted','method':'printed_front_matter_layout:'+journal,'rule':RULE,'spans':[{'page':pi+1,'start':a,'end':b,'raw':p[a:b]}]}
    return None

def layout_title(pages,layouts,filename):
    hint=key(re.sub(r'_W\d+$','',Path(filename).stem));poss=[]
    for pi,(p,ls) in enumerate(zip(pages,layouts)):
        if pi>2:break
        if 'Publication date:' in p and 'Published in:' in p:
            for g in paragraph_groups(ls):
                v=clean(p[g[0]['a']:g[-1]['b']]);k=key(v)
                if len(k)>24 and k.startswith(hint):return v,pi+1
        for i,l in enumerate(ls[:15]):
            if re.match(r'(?i)^LITERATURE REVIEW:',l['text']):
                grp=[l]
                for n in ls[i+1:i+5]:
                    if not n['text'].strip().isupper():break
                    grp.append(n)
                if len(grp)>=2:return clean(p[grp[0]['a']:grp[-1]['b']]),pi+1
        for i,l in enumerate(ls[:28]):
            k=key(l['text']);
            if len(k)<15 or not hint.startswith(k[:min(len(k),30)]):continue
            group=[l]
            for nxt in ls[i+1:i+6]:
                if nxt['h']<l['h']*.80 or nxt['h']>l['h']*1.5 or not 1<group[-1]['y']-nxt['y']<max(60,l['h']*4):break
                if abs(nxt['x']-l['x'])>160 or re.match(r'^[\w.-]+\s+[\w.-]+\s*\d*[,§✉*]\s*$',nxt['text'].strip()):break
                group.append(nxt)
            text=clean(p[group[0]['a']:group[-1]['b']]);kk=key(text)
            if len(kk)>=24 and kk.startswith(hint) and len(kk)<=len(hint)+100:poss.append((len(kk),text,pi+1))
        # CJK title: title line between review/article label and author byline; visually large.
        for i,l in enumerate(ls[:12]):
            if re.fullmatch(r'[\u3400-\u9fff\s*†]{10,100}',l['text'].strip()) and l['h']>=12 and (i==0 or re.search(r'综述|论文|研究',ls[i-1]['text'])):
                poss.append((len(key(l['text']))+1000,clean(l['text']).rstrip('*'),pi+1))
    if poss:
        _,v,pg=max(poss,key=lambda x:x[0]);return v,pg
    return None

def title_locations(pages,title):
    needle=key(title)
    if not needle:return
    for pi,p in enumerate(pages):
        ks=[];idx=[]
        for i,c in enumerate(p):
            for z in key(c):ks.append(z);idx.append(i)
        k=''.join(ks);pos=0
        while True:
            q=k.find(needle,pos)
            if q<0:break
            pos=q+len(needle);yield pi,idx[q],idx[pos-1]+1

def printed_author(pages,title,metadata,prov):
    # Store printed byline as raw candidate, including affiliation superscript markers.
    # Do not present PDF creator software/publisher metadata as an author.
    for pi,a,b in title_locations(pages,title):
        rest=pages[pi][b:];span=next((v for v in prov.get('spans',[]) if v['page']==pi+1 and v['start']>b),None)
        if span:rest=pages[pi][b:span['start']]
        ls=rest.splitlines();selected=[];saw_name=False
        for l in ls[:24]:
            l=clean(l)
            if not l or re.fullmatch(r'[*†‡§,;0-9\s]+',l) or l in ('OPEN','( )'):continue
            if re.search(r'(?i)^(?:[0-9a-z.)*§†\s]*)(?:department|school|university|college|institute|national|laboratory|center|centre|faculty|published|received|abstract|keywords|highlights|©|corresponding|article history|affiliation|doi|https?://|[（(]?中国|[（(]?青岛)',l):break
            if '@' in l or re.search(r'(?i)\b(?:university|laboratory|institute|corporation|beijing|china|singapore|school of|department of|these authors|contributed equally)\b',l):break
            # Capitalized person names, or Chinese names marked by affiliation numbers.
            names=re.findall(r"\b[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ’'\-]{1,}\b",l)
            cjk=bool(re.search(r'[\u3400-\u9fff]{2,4}\s*\d',l))
            if not cjk and len(names)<2:
                if selected and re.fullmatch(r'[,;\d\s*§†‡✉()a-z]+',l):selected.append(l);continue
                break
            # Byline must be short per line and include explicit name separators or affiliation markers;
            # no body sentences, even when an abstract heading is absent.
            if not cjk and (len(l)>220 or (len(names)<3 and len(l.split())>8) or re.search(r'(?i)\b(?:this|these|however|with|from|using|during|the|is|are|study|paper|results|approach|research|batteries|materials|electrolyte)\b',l)):break
            if not saw_name and not cjk and not (len(l.split())<=4 or re.search(r'[,;\d&*§†✉]',l)):break
            selected.append(l);saw_name=True
        if saw_name:
            value=clean(' '.join(selected));
            if 3<=len(value)<=1200:return value,'pdf_printed_byline_candidate'
    if metadata:
        k=key(metadata)
        # Only accept embedded metadata name if present in front pages with at least two name tokens.
        if len(metadata.split())>=2 and any(k in key(x[:2000]) for x in pages[:2]):return metadata,'pdf_metadata_name_seen_in_front'
    return '','missing'

def printed_year(pages):
    for p in pages[:2]:
        if 'Just Accepted Manuscript' in p[:2500]:
            m=re.search(r'(?i)on\s+[A-Za-z]+\.?\s+\d{1,2},\s*((?:19|20)\d{2})\b',p[:2500]);
            if m:return int(m.group(1)),'pdf_posting_date'
        for pattern in [r'(?i)publication date:\s*((?:19|20)\d{2})\b',r'(?i)published(?: online| date)?\s*[: ]\s*[^\r\n]{0,45}?\b((?:19|20)\d{2})\b',r'(?i)^.*(?:\bvol\.|\bvolume\s+\d+|scientific reports\s*\||nature communications\s*\|)[^\r\n]{0,65}?\b((?:19|20)\d{2})\b',r'(?i)\b\w+(?:\s+\w+){0,3}\s*\(((?:19|20)\d{2})\)\.\s*https?://doi\.org/',r'(?is)Citation:\s*[^\r\n]{1,250}(?:\r?\n[^\r\n]{1,250}){0,2}?[, ]((?:19|20)\d{2}),\s*\d+',r'(?i)©\s*The\s*author\(s\)\s*((?:19|20)\d{2})\b']:
            m=re.search(pattern,p[:4000],re.M)
            if m:return int(m.group(1)),'pdf_printed_date_candidate'
    return None,'missing'

def parse_pdf(b, filename):
    with PDF_LOCK:
        with pdfium.PdfDocument(b) as doc:
            n=len(doc)
            if not 1<=n<=10000:raise ScanError('PDF 页数超出限制')
            meta=doc.get_metadata_dict();pages=[];layouts=[]
            for i in range(min(4,n)):
                page=doc[i];tp=page.get_textpage()
                try:
                    text=tp.get_text_bounded();pages.append(text);layouts.append(layout_lines(tp,text))
                finally:tp.close();page.close()
            # Verify last page accessible, catching some partially downloaded PDFs.
            page=doc[n-1];page.close()
    title=clean(meta.get('Title') or '');title_src='pdf_metadata' if title else 'missing';title_page=None
    if len(title)<10 or re.search(r'(?i)(?:microsoft word|\.docx?$|\.pdf$|untitled|^article in press$)',title):
        found=layout_title(pages,layouts,filename) or title_from_text(pages,filename);title,title_page=found if found else ('',None);title_src='pdf_page_text_candidate' if found else 'missing'
    # Prefer metadata DOI; otherwise require a unique DOI printed near the front or explicit DOI line.
    md=dois((meta.get('Subject') or '')+' '+(meta.get('Title') or ''))
    front=set()
    for p in pages[:2]:
        front|=dois(p[:1800]);front|=dois('\n'.join(x for x in p.splitlines()[:75] if re.search(r'(?i)^\s*(?:doi\s*[:：]|https?://doi\.org/|https?://dx\.doi\.org/)',x)))
    # A DOI never proves identity alone; same title is required for cross-content matching.
    ids=md or front;doi=next(iter(ids)) if len(ids)==1 else None
    if md and front and not md.issubset(front):doi=None
    abstract,provenance=extract_abstract(pages)
    if not abstract:
        candidate=unlabeled_abstract(pages,layouts,title)
        if candidate:abstract,provenance=candidate
    author,author_src=printed_author(pages,title,clean(meta.get('Author') or ''),provenance)
    year,year_src=printed_year(pages)
    return {'title':title,'title_source':title_src,'title_page':title_page,'author':author,'author_source':author_src,'year':year,'year_source':year_src,'doi':doi,'doi_source':'pdf_metadata_or_front' if doi else 'missing_or_ambiguous','page_count':n,'abstract':abstract,'abstract_provenance':provenance,'parser':RULE}

def page_data(b,page_no,render=False):
    with PDF_LOCK:
        with pdfium.PdfDocument(b) as doc:
            if not 1<=page_no<=len(doc):raise ScanError('页码超出范围')
            p=doc[page_no-1]
            try:
                if render:
                    import io
                    bm=p.render(scale=min(1.6,1600/max(p.get_size())))
                    try:
                        im=bm.to_pil().copy();out=io.BytesIO();im.save(out,format='PNG');return out.getvalue()
                    finally:bm.close()
                tp=p.get_textpage()
                try:return tp.get_text_bounded()
                finally:tp.close()
            finally:p.close()
