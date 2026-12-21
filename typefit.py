"""Font coverage, line fitting and raster measurement for authorised flat labels."""
import math, os, re, shutil, subprocess, unicodedata
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageColor
from core import sha
from order import resolve

CJK=r'\u3400-\u9fff\uf900-\ufaff'
EXP=r'(?:[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+|\^[+\-−]?\d+)?'
NUM=r'(?:[<>≤≥≈~]\s*)?[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d+)?'+EXP
BASE=r'(?:[afpnumμµcdkMG]?(?:mol|Pa|Hz|m|L|l|s|g|V|A|W|M|J|N|F|T)|min|hr|h|rpm|°C|℃|K|%|‰|eV|Da|bar|mmHg|dB|kcal)'
UNIT=BASE+EXP+r'(?![A-Za-z])'
QTY=NUM+r'(?:[^\S\n]*[×±]\s*'+NUM+r')?(?:[^\S\n]*'+UNIT+r'(?:(?:[^\S\n]+|\s*[·/]\s*)'+UNIT+r')*)?'
def compact(s):return re.sub(r'\s+','',s)
def tokenize(s,keep=()):
    literals=[re.escape(x) for x in sorted(set(keep),key=len,reverse=True) if x and '\n' not in x]
    expr='|'.join(literals+[QTY+r'(?![A-Za-z0-9₀-₉])',r'['+CJK+r']',r'[^\s'+CJK+r']+',r'\s+'])
    return re.findall(expr,s)
def lin(rgb):
    c=[i/255 for i in rgb[:3]]
    a,b,d=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in c]
    return .2126*a+.7152*b+.0722*d
def contrast(x,y):
    a,b=sorted([lin(x),lin(y)])
    return (b+.05)/(a+.05)
def rgb(code):
    c=ImageColor.getcolor(code,'RGBA')
    if c[3]!=255:raise ValueError('Use an opaque flat patch or a reviewed model edit')
    return c
@lru_cache(maxsize=64)
def font_hash(p):return sha(p)
@lru_cache(maxsize=128)
def load_font(path,size):
    return ImageFont.truetype(path,size)
@lru_cache(maxsize=28)
def cmap(path):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:return None
    try:
        with TTFont(path,fontNumber=0,lazy=True)as face:
            codes=set(face.getBestCmap()or {})
            for tab in face['cmap'].tables:
                if tab.isUnicode():codes.update(tab.cmap)
        return codes or None
    except Exception:return None
@lru_cache(maxsize=16384)
def glyph(path,char):
    if char.isspace():return True
    mp=cmap(path)
    if mp is not None:return ord(char)in mp
    f=load_font(path,36)
    # Reject missing-glyph signatures if a cmap reader isn't installed.
    def signature(c):
        mask=f.getmask(c,mode='L')
        return mask.size,bytes(mask)
    s=signature(char)
    return any(s[1]) and s not in (signature('\u0378'),signature('\U0010ffff'))
@lru_cache(maxsize=72)
def find(name,weight):
    out=[]
    try:
        from matplotlib import font_manager as fm
        out.append(fm.findfont(fm.FontProperties(family=[name],weight=weight),fallback_to_default=False))
    except (ImportError,ValueError,RuntimeError,OSError):pass
    if not out and shutil.which('fc-match'):
        try:
            val=subprocess.check_output(['fc-match','-f','%{file}\n%{family}',name+(':style=Bold' if weight=='bold' else '')],text=True,timeout=5)
            path,_,family=val.strip().partition('\n')
            if name.casefold()in family.casefold() or name in ('sans-serif','serif','sans'):out.append(path)
        except (OSError,subprocess.SubprocessError):pass
    if not out:
        try:out.append(str(load_font(name,21).path))
        except (OSError,ValueError,AttributeError):pass
    return list(dict.fromkeys(str(Path(p).resolve())for p in out if Path(p).is_file()))
def fonts(row,config,root,ctx):
    params={**config,**row};t=params['target']
    weight=params.get('weight','normal')
    requested=params.get('font_candidates',[])
    if isinstance(requested,str):requested=[requested]
    names=list(requested)
    asian=bool(re.search('['+CJK+']',t))
    if not names and not params.get('font_file'):
        if asian:names+=['Noto Sans CJK SC','Source Han Sans SC','Microsoft YaHei','WenQuanYi Zen Hei','SimHei']
        names+=['Arial','Liberation Sans','DejaVu Sans','DejaVuSans.ttf','sans-serif']
    paths=[]
    if params.get('font_file'):paths.append(str(ctx.take(resolve(root,params['font_file']))))
    if params.get('font_files'):paths.extend(str(ctx.take(resolve(root,q)))for q in params['font_files'])
    for name in names:paths.extend(find(name,weight))
    chars=set(compact(t));suitable=[]
    for path in dict.fromkeys(paths):
        try:load_font(path,24)
        except (ValueError,OSError):continue
        suitable.append(path)
        if all(glyph(path,c)for c in chars):return (path,)
    if params.get('single_font') and suitable:
        raise ValueError('No single permitted font covers '+row['id'])
    bad=''.join(sorted(c for c in chars if not any(glyph(f,c)for f in suitable)))
    if bad or not suitable:raise ValueError('No permitted glyphs for '+row['id']+' '+bad+'. Supply font_file or font_candidates with complete coverage.')
    return tuple(suitable)
def split_runs(text,paths):
    result=[]
    for c in text:
        p=result[-1][0] if result and c.isspace() else next(f for f in paths if glyph(f,c))
        if result and p==result[-1][0]:result[-1][1]+=c
        else:result.append([p,c])
    return result
@lru_cache(maxsize=16000)
def measure(text,paths,size):
    x=0.;spans=[];boxes=[]
    for p,s in split_runs(text,paths):
        font=load_font(p,size)
        a,b,c,d=font.getbbox(s,anchor='ls')
        boxes.append((x+a,b,x+c,d));spans.append((p,s,x))
        x+=font.getlength(s)
    return max(x,max(g[2] for g in boxes))-min(0,min(g[0]for g in boxes)),(
      min(u[0]for u in boxes),min(u[1]for u in boxes),max(u[2]for u in boxes),max(u[3]for u in boxes)),spans
def wrap(text,paths,size,width,keep):
    out=[]
    for block in text.split('\n'):
        tokens=tokenize(block,keep)
        if not tokens or not block.strip():return None
        if len(tokens)>320:raise ValueError('Label is too long. Check the target region and line breaks.')
        # Minimum line count, then minimum imbalance. No orphan punctuation.
        n=len(tokens);dp={n:(0,0,[])}
        for i in range(n-1,-1,-1):
            if tokens[i].isspace():
                if i+1 in dp:dp[i]=dp[i+1]
                continue
            v=''
            for j in range(i,n):
                v+=tokens[j]
                if tokens[j].isspace():continue
                width_used=measure(v,paths,size)[0]
                if width_used>width:break
                if j+1 not in dp:continue
                if j+1<n and v[-1]in '（【《“([{':continue
                if i>0 and v[0]in '，。、：；！？）】》”％,.!?)]}':continue
                cnt,cost,after=dp[j+1]
                alt=(1+cnt,cost+(width-width_used)**2,[v]+after)
                if i not in dp or alt[:2]<dp[i][:2]:dp[i]=alt
        if 0 not in dp:return None
        out+=dp[0][2]
    if compact(''.join(out))!=compact(text):raise ValueError('Changed content during line breaking')
    return out
def solve(row,config,root,ctx,cap=None):
    o={**config,**row};l,t,r,b=row['box'];w,h=r-l,b-t
    pad=int(o.get('padding',max(2,min(5,int(h*.06)))))
    small=int(o.get('min_px',max(8,min(16,int(h*.38)))))
    large=min(int(o.get('max_px',min(h,40))),cap or h*2)
    if small<1 or pad<1 or large>1024:raise ValueError('Check minimum/maximum font and padding')
    align=o.get('align','center')
    if align not in ['left','center','right']:raise ValueError('Unknown alignment')
    paths=fonts(row,config,root,ctx)
    keep=list(o.get('nobreak',[]))+list(row.get('preserve',[]))
    for items in row.get('preserve_by_language',{}).values():keep+=list(items)
    for size in range(large,small-1,-1):
        lines=wrap(row['target'],paths,size,w-2*pad,keep)
        if not lines or len(lines)>o.get('max_lines',20):continue
        metrics=[measure(line,paths,size)for line in lines]
        gap=max(1,math.ceil(size*float(o.get('line_gap',.21))))
        total=sum(e[1][3]-e[1][1] for e in metrics)+gap*(len(lines)-1)
        if total>h-2*pad:continue
        y=round((h-total)/2);spans=[];usage={};linebox=[]
        for text,(_,box,rs)in zip(lines,metrics):
            x={'left':pad-box[0],'right':w-pad-box[2],'center':(w-box[2]-box[0])/2}[align]
            baseline=y-box[1]
            linebox.append([round(l+x+box[0]),t+y,round(l+x+box[2]),t+baseline+box[3]])
            for path,chunk,dx in rs:
                spans.append((path,chunk,round(x+dx),baseline))
                if path not in usage:
                    font=load_font(path,size)
                    usage[path]={'family':font.getname()[0],'style':font.getname()[1],'sha256':font_hash(path),
                                 'coverage':'cmap'if cmap(path)else 'missing-glyph bitmap test'}
            y+=box[3]-box[1]+gap
        baselines=[q[1]-m[1][1] for q,m in zip(linebox,metrics)]
        return spans,dict(size_px=size,lines=lines,boxes=linebox,baselines=baselines,fonts=list(usage.values()),line_gap_px=gap,align=align,minimum_px=small)
    raise ValueError('No safe fit at permitted sizes for '+row['id']+'. Recheck the approved space, line breaks or font. Keep all qualifiers.')
def align_band(group,layouts):
    """Use shared typographic baselines when the same band has equal line counts."""
    if len(group)<2:return
    entries=[layouts[r['id']]for r in group]
    if len({(r['box'][1],r['box'][3],len(fmt['lines']))for r,(_,fmt)in zip(group,entries)})!=1:return
    top=group[0]['box'][1];height=group[0]['box'][3]-top
    n=len(entries[0][1]['lines']);gap=max(z['line_gap_px']for _,z in entries)
    ascent=[max(z['baselines'][i]-z['boxes'][i][1]for _,z in entries)for i in range(n)]
    descent=[max(z['boxes'][i][3]-z['baselines'][i]for _,z in entries)for i in range(n)]
    total=sum(ascent)+sum(descent)+(n-1)*gap
    if total>height-4:return
    new=[];y=top+(height-total)//2
    for up,down in zip(ascent,descent):
        new.append(y+up);y+=up+down+gap
    for spans,z in entries:
        offsets={old-top:new[i]-old for i,old in enumerate(z['baselines'])}
        spans[:]=[(p,s,x,y+offsets[y]) for p,s,x,y in spans]
        for old,box in zip(z['baselines'],z['boxes']):
            diff=offsets[old-top];box[1]+=diff;box[3]+=diff
        z['baselines']=new[:]
def plan_all(ctx,root,config,rows):
    layouts={};groups={}
    for row in rows:
        if row['target']:
            layouts[row['id']]=solve(row,config,root,ctx)
            if row.get('group'):groups.setdefault(row['group'],[]).append(row)
    for group in groups.values():
        size=min(layouts[r['id']][1]['size_px']for r in group)
        for r in group:
            if layouts[r['id']][1]['size_px']!=size:layouts[r['id']]=solve(r,config,root,ctx,size)
        align_band(group,layouts)
    return layouts
def flat_tile(src,row,config,layout):
    args={**config,**row};key=row['id']
    if 'background' not in args:raise ValueError('Confirm a flat background for '+key)
    bg=rgb(args['background']);fg=rgb(args.get('color','#142d45'))
    w,h=src.size;base=Image.new('RGBA',src.size,bg)
    diff=ImageChops.difference(src.convert('RGBA'),base)
    tol=int(args.get('background_tolerance',8))
    if not 0<=tol<=25:raise ValueError('Review background tolerance')
    for side in ((0,0,w,1),(0,0,1,h),(w-1,0,w,h),(0,h-1,w,h)):
        if max(hi for lo,hi in diff.crop(side).getextrema())>tol:
            raise ValueError('Foreground at the edge of '+key+'. Inspect clipping, lines and background.')
    if not row['target']:
        return base,dict(erased=True,background=args['background'],remaining_ink_px=0)
    spans,fmt=layout
    rate=contrast(bg,fg)
    if rate<3:raise ValueError('Low text contrast for '+key+' (%.2f). Recheck approved foreground/background or a reviewed candidate.'%rate)
    tile=base.copy();pen=ImageDraw.Draw(tile)
    for path,chunk,x,y in spans:pen.text((x,y),chunk,font=load_font(path,fmt['size_px']),anchor='ls',fill=fg)
    ink=ImageChops.difference(tile.convert('RGB'),base.convert('RGB')).getbbox()
    if not ink or min(ink[0],ink[1],w-ink[2],h-ink[3])<1:raise ValueError('Ink clipped in '+key)
    return tile,dict(layout=fmt,ink_bbox=list(ink),contrast_ratio=round(rate,3),background=args['background'],color=args.get('color','#142d45'))
