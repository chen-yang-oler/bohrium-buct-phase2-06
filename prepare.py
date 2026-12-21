"""1. Inspect the actual case. 2. Freeze the independently verified brief. 3. Review a real candidate."""
import sys, json, argparse
from pathlib import Path
from core import read, write, inspect_case, sha
from order import approved, validate_boxes
from picture import image, previews, whole
def emit(obj):print(json.dumps(obj,ensure_ascii=False,indent=2))
def prompt(rows,language,size,zones,notes):
    lang={'en':'English only','zh':'Chinese only except any explicitly retained terms',
          'bilingual_zh_en':'Chinese first, English second','bilingual_en_zh':'English first, Chinese second'}[language]
    lines=[f'Edit the supplied original on its native {size[0]} x {size[1]} canvas in PNG. Target labels: {lang}.',
           'Keep all graphics, colors, pointers, connections, positions, art, lettering outside the listed areas, scale and margins unchanged. No resizing, cropping, added legend or frame.',
           'Replace every listed occurrence locally. Use the exact text, including case, signs, indices, units and qualifiers. Use the box only to locate the text. Do not draw boxes or IDs.',
           'Fit within its existing clear space. Match original font rules. Keep subscripts and superscripts distinct. No invented words.',
           'Coordinates are original pixels [left,top,right,bottom]. Protected: '+str(zones)]
    if notes:lines.append('Additional confirmed style constraints: '+notes)
    for n,r in enumerate(rows,1):
        label=f"{n}. {r['id']} {r['box']} {r.get('location','')}: {json.dumps(r['old'],ensure_ascii=False)}"
        lines.append(label+(' → '+json.dumps(r['target'],ensure_ascii=False) if r['target'] else ' → DELETE only this inscription, restore the background, preserve nearby rules and arrows.'))
    return '\n'.join(lines)+'\n'
def planning(case,brief,out):
    order,src,rows,key=approved(brief,case);a=image(src)
    boxes,keep=validate_boxes(rows,order.get('protect',[]),a.size)
    if out.exists()and any(out.iterdir()):raise ValueError('Use an empty working directory')
    out.mkdir(exist_ok=True,parents=True)
    c=read(case);ids=[r['id']for r in rows]
    p=dict(brief=str(brief.resolve()),original=str(src),case_id=c['case_id'],language=order['language'],
           order_sha256=key,required_ids=ids,mode=order.get('mode','verbatim'))
    if order.get('model_required',True):
        p['candidate']='candidate.png';p['review']='review.json'
    cc=c.get('output_contract',{})
    if set(cc)=={'figure','labels_check'}and all(isinstance(cc[v],dict) and cc[v].get('type')=='path' for v in cc):
        p.update(strict_result=True,strict_files=True,output=cc['figure']['value'],check_output=cc['labels_check']['value'])
    options=order.get('contract_options',{})
    if set(options)-{'output','check_output','bind','strict_files','strict_result','file_map'}:raise ValueError('Unsupported contract option')
    p.update(options)
    write(out/'plan.json',p)
    write(out/'expected.json',dict(case_id=c['case_id'],order_sha256=key,occurrences=rows))
    (out/'request.txt').write_text(prompt(rows,p['language'],a.size,keep,order.get('style_note','')),'utf8')
    views=previews(a,None,rows,out/'original-crops')
    emit(dict(case_id=c['case_id'],size=a.size,language=p['language'],edits=len(ids),original_crops=list(zip(ids,views)),plan='plan.json',prompt='request.txt'))
def review(case,folder,candidate):
    p=read(folder/'plan.json')
    order,src,rows,key=approved(Path(p['brief']),case)
    if key!=p['order_sha256']:raise ValueError('Source or work order changed. Repeat planning.')
    source=image(src);trial=image(candidate);boxes,_=validate_boxes(rows,order.get('protect',[]),source.size)
    report=whole(source,trial,boxes);ref=sha(candidate)
    f=folder/'review.json'
    if f.exists():raise ValueError('Keep the last review. Prepare another working directory for a new trial.')
    crops=previews(source,trial,rows,folder/'candidate-crops')
    record=dict(sha256=ref,order_sha256=key,full_figure_intact=None,observed={r['id']:None for r in rows},
        checks={r['id']:dict(legible=None,no_clipping=None,graphics_intact=None,removed=None)for r in rows},rejection_reason='')
    write(f,record);p.update(candidate=str(candidate.resolve()),review='review.json')
    write(folder/'plan.json',p)
    hint='Inspect each upper original and lower candidate, then transcribe only observed text.'
    if source.size!=trial.size:
        hint='Unaligned canvases. Previews are whole-image thumbnails only. Inspect the full-resolution candidate. Re-edit the source, or use a permitted flat render and document rejection.'
    emit(dict(candidate=ref,comparison=report,views=crops,review=hint))
if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('case',type=Path);arg.add_argument('brief_or_folder',type=Path,nargs='?');arg.add_argument('out_or_candidate',type=Path,nargs='?')
    arg.add_argument('--review',action='store_true')
    a=arg.parse_args()
    if a.brief_or_folder is None and not a.review:emit(inspect_case(a.case))
    elif a.out_or_candidate is None:arg.error('Provide case brief draft, or --review case draft candidate')
    elif a.review:review(a.case,a.brief_or_folder,a.out_or_candidate)
    else:planning(a.case,a.brief_or_folder,a.out_or_candidate)
