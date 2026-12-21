"""Lossless image readback, region-level differences and review crops."""
from pathlib import Path
import hashlib, math
from PIL import Image,ImageChops,ImageDraw,ImageFont
from core import sha
def image(path):
    with Image.open(path)as a:
        if getattr(a,'n_frames',1)!=1 or a.getexif().get(274,1)!=1:
            raise ValueError('Confirm orientation and frame before setting pixel coordinates')
        if a.info.get('icc_profile') and a.mode not in ('RGB','RGBA'):
            raise ValueError('Require an approved RGB image with the corresponding profile')
        out=a.convert('RGBA')
        for k in ('dpi','icc_profile'):
            if a.info.get(k):out.info[k]=a.info[k]
        return out
def inspect(p):
    with Image.open(p) as a:return dict(size=list(a.size),mode=a.mode,format=a.format,dpi=a.info.get('dpi'),sha256=sha(p))
def crop_id(a,box):return hashlib.sha256(a.crop(box).tobytes()).hexdigest()
def delta(a,b):
    if a.size!=b.size:raise ValueError('Image size changed')
    r,g,bl,alpha=ImageChops.difference(a,b).split()
    return ImageChops.lighter(ImageChops.lighter(r,g),ImageChops.lighter(bl,alpha))
def compare(a,b,areas):
    d=delta(a,b);nums=[]
    for area in areas:
        nums.append(sum(d.crop(area).histogram()[1:]));d.paste(0,area)
    hist=d.histogram()
    return dict(target_changed_pixels=nums,outside_changed_pixels=sum(hist[1:]),outside_delta_gt_12=sum(hist[13:]),
                outside_peak_delta=max(i for i,n in enumerate(hist)if n) if d.getbbox() else 0)
def whole(a,b,boxes):
    if a.size!=b.size:return dict(usable=False,reason='Different canvas',original=list(a.size),candidate=list(b.size))
    return compare(a,b,boxes)
def save_png(a,b,path):
    if path.suffix.lower()!='.png':raise ValueError('Deliver a PNG file')
    options={k:a.info[k]for k in ('dpi','icc_profile')if a.info.get(k)}
    b.info.clear();b.save(path,**options)
    c=image(path)
    if delta(b,c).getbbox():raise ValueError('Saved pixels differ')
    if 'dpi'in options and ('dpi'not in c.info or any(abs(x-y)>.02 for x,y in zip(options['dpi'],c.info['dpi']))):
        raise ValueError('Output resolution changed')
    if options.get('icc_profile')!=c.info.get('icc_profile'):raise ValueError('Output ICC profile changed')
    return c
def previews(a,b,rows,dest):
    """Give neighboring context and show full unmagnified bounds when canvases differ."""
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True);files=[]
    if b is not None and b.size!=a.size:
        for name,im in [('source',a),('different-size-candidate',b)]:
            th=im.copy();th.thumbnail((1400,1000));th.save(dest/(name+'.png'));files.append(name+'.png')
        return files
    for num,r in enumerate(rows,1):
        l,t,x,y=r['box'];pad=max(5,min(18,(y-t)//4))
        frame=(max(0,l-pad),max(0,t-pad),min(a.width,x+pad),min(a.height,y+pad))
        samples=[im.crop(frame)for im in (a,b) if im is not None]
        w,h=samples[0].size
        z=min(3,max(1,2800//w),max(1,1250//h))
        result=Image.new('RGB',(w*z,h*z*len(samples)+6*(len(samples)-1)),'#7f929a')
        for j,tile in enumerate(samples):
            pos=(0,j*(h*z+6));resized=tile.resize((w*z,h*z),Image.Resampling.NEAREST)
            result.paste(resized,pos,resized.getchannel('A'))
        name=f'{num:03d}.png';result.save(dest/name);files.append(name)
    return files
