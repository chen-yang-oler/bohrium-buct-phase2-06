"""Read the work order independently of the rendering plan. No case-specific answers."""
from pathlib import Path
import hashlib, json, re
from core import read, sha

LANG={'zh':('zh',),'en':('en',),'bilingual_zh_en':('zh','en'),'bilingual_en_zh':('en','zh')}
def is_valid(b):return isinstance(b,(list,tuple)) and len(b)==4 and all(type(n) is int for n in b)
def rect(b,size):
    if not is_valid(b):raise ValueError("Box must contain four integer edges")
    x,y,r,d=b
    if not (0<=x<r<=size[0] and 0<=y<d<=size[1]):raise ValueError('Out of image '+str(b))
    return tuple(b)
def intersect(a,b):return max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3])
def canon(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def target(row,language):
    op=row.get('op','replace')
    if op=='delete':
        if any(str(row.get(l,'')).strip() for l in ('en','zh')):raise ValueError('Deletion cannot carry replacement text: '+row['id'])
        return ''
    if op!='replace':raise ValueError('Set op to replace or delete')
    parts=[row.get(k) for k in LANG[language]]
    if not all(isinstance(x,str) and x.strip() and x==x.strip() for x in parts):
        raise ValueError('Incomplete target or outer whitespace for '+row['id'])
    sep=row.get('separator','\n')
    if sep not in ('\n',' ','  ',' / ',' · ',' | '):raise ValueError('Unexpected bilingual separator')
    return sep.join(parts)
def check_token(text,term):
    if not isinstance(term,str) or not term.strip():raise ValueError('Protected terms must be nonempty strings')
    word='A-Za-z0-9α-ωΑ-Ωµ⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹₀-₉'
    left=rf'(?<![{word}])' if term[0].isalnum() else ''
    right=rf'(?![{word}])' if term[-1].isalnum() else ''
    if term[0].isdigit():left+=r'(?<![.−+\-])'
    if term[-1].isdigit():right+=r'(?![.,]\d)'
    if not re.search(left+re.escape(term)+right,text):raise ValueError('Missing intact quantity or term: '+term)
def pointer(obj,path):
    if path=='':return obj
    if not path.startswith('/'):raise ValueError('Use /field/index JSON pointers')
    for part in path[1:].split('/'):
        key=part.replace('~1','/').replace('~0','~')
        obj=obj[int(key)] if isinstance(obj,list) else obj[key]
    return obj
def normalize(order,table=None):
    lang=order['language']
    if lang not in LANG:raise ValueError('Specify the language or bilingual order from the work order')
    labels=order['labels']
    if not isinstance(labels,list) or not labels:raise ValueError('No approved labels')
    result=[];seen=set()
    for row in labels:
        item=dict(row);key=item['id']
        if not isinstance(key,str)or not key.strip() or key in seen:raise ValueError('Need a distinct ID for each occurrence')
        seen.add(key)
        for k,path in item.get('ref',{}).items():
            if k not in ('en','zh','old') or table is None:raise ValueError('Use a reference to a supplied term table')
            try:exact=pointer(table,path)
            except (KeyError,IndexError,TypeError,AttributeError,ValueError) as err:
                raise ValueError('Invalid term reference at '+key+' / '+str(k)+' '+str(path))from err
            if not isinstance(exact,str) or not exact.strip():raise ValueError('Reference must lead to a single text value')
            if item.get(k,exact)!=exact:raise ValueError('Mismatch with supplied term at '+key+' '+k)
            item[k]=exact
        if not isinstance(item.get('old'),str) or not item['old'].strip():raise ValueError('Give the original inscription at '+key+' or supply ref.old')
        text=target(item,lang)
        for token in item.get('preserve',[]):check_token(text,token)
        for k,tokens in item.get('preserve_by_language',{}).items():
            if k not in LANG[lang]:raise ValueError('Unexpected language restriction for '+key)
            for token in tokens:check_token(item[k],token)
        item['target']=text;result.append(item)
    if 'required_ids'in order and sorted(order['required_ids'])!=sorted(seen):raise ValueError('Label inventory does not match required_ids')
    if 'expected_count'in order and order['expected_count']!=len(seen):raise ValueError('Missing or extra label occurrence')
    return result
def resolve(parent,p):
    path=Path(p)
    return path.resolve() if path.is_absolute()else (Path(parent)/path).resolve()
def validate_boxes(rows,zones,size):
    keep=[rect(a,size)for a in zones];boxes=[]
    for r in rows:
        b=rect(r['box'],size)
        if any(intersect(b,c)for c in keep+boxes):raise ValueError('Overlap at '+r['id']+'. Use distinct text areas outside protected graphics.')
        boxes.append(b)
    return boxes,keep
def case_files(cf,case):
    """Only input files explicitly declared by this case. Verify when the case provides digests."""
    files={}
    if not cf:return files
    for spec in case.get('input_files',[]):
        if isinstance(spec,str):spec={'path':spec}
        if not isinstance(spec,dict)or not spec.get('path'):continue
        file=resolve(cf.parent,spec['path'])
        if not file.is_file():raise ValueError('Declared input not found: '+file.name)
        if 'bytes'in spec and spec['bytes']!=file.stat().st_size:raise ValueError('Size mismatch: '+file.name)
        if spec.get('sha256') and sha(file)!=spec['sha256']:raise ValueError('Input digest mismatch: '+file.name)
        files[file.name]=file
    return files
def approved(path,casefile=None,take=lambda f:f):
    path=take(Path(path).resolve());order=read(path);table=None
    cf=take(Path(casefile).resolve()) if casefile else None
    c=read(cf)if cf else {}
    if c and order.get('case_id',c.get('case_id'))!=c.get('case_id'):raise ValueError('Wrong case')
    official=case_files(cf,c)
    paths=[take(f)for f in official.values()]
    src=take(resolve(path.parent,order['original']))
    if 'original.png'in official and src!=official['original.png'] and sha(src)!=sha(official['original.png']):
        raise ValueError('Use the declared source image')
    for k in ('target_language','output_language'):
        if isinstance(c.get(k),str) and c[k]in LANG and c[k]!=order['language']:raise ValueError('Target language differs from case')
    if c.get('required_ids') and sorted(r['id'] for r in order['labels'])!=sorted(c['required_ids']):raise ValueError('Missing required occurrence')
    if order.get('terms'):
        f=take(resolve(path.parent,order['terms']));table=read(f);paths.append(f)
        if 'terms.json'in official and sha(f)!=sha(official['terms.json']):raise ValueError('Use original term table')
    elif 'terms.json'in official:
        table=read(official['terms.json'])
    rows=normalize(order,table)
    if table is not None:
        for r in rows:
            if r.get('op')=='delete':continue
            for lang in LANG[order['language']]:
                if lang not in r.get('ref',{}):
                    raise ValueError('Link each translation to its exact JSON ref, including '+r['id']+' / '+lang)
    if cf:
        paths.append(cf)
        for name in ('task.md','font_rules.json','capability_scope.json'):
            q=cf.parent/name
            if q.exists():paths.append(take(q))
    lock=canon({'order':sha(path),'source':sha(src),'inputs':sorted(set(sha(x)for x in paths))})
    return order,src,rows,lock
def from_plan(ctx):
    p=ctx.plan
    order,source,rows,stamp=approved(ctx.take(p['brief']),ctx.casefile,ctx.take)
    if stamp!=p.get('order_sha256'):raise ValueError('The order or inputs changed. Reopen the original work order and prepare again.')
    if order['language']!=p['language']:raise ValueError('Language or bilingual order differs from the work order')
    if p.get('required_ids')!=[x['id'] for x in rows]:raise ValueError('Occurrence list changed')
    if p.get('original') and ctx.take(p['original'])!=source:raise ValueError('Source image changed')
    if any(k in p for k in ('terms','locations','labels','protect','font_candidates','background','color','require_visual_checks')):
        raise ValueError('Plan cannot override confirmed contents, regions or styles. Update the brief after verification and prepare again.')
    return order,source,rows,stamp
