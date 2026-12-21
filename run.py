"""Render only approved labels; compare all other channels including alpha, then re-open the result."""
from pathlib import Path
import sys, hashlib, tempfile, shutil
from core import Case, cli, read, write, sha
from order import from_plan, validate_boxes, target
from picture import image, compare, crop_id, whole, previews, inspect, save_png
from typefit import plan_all, flat_tile, compact

def method(row,plan):
    default=plan.get('mode','verbatim')
    if default=='verbatim':return 'model'
    if default not in ('model','typeset','hybrid'):raise ValueError('Unknown mode')
    action=plan.get('methods',{}).get(row['id'],row.get('mode',default))
    if action not in ('model','typeset'):raise ValueError("Assign model or typeset to "+row['id'])
    return action
def text_matches(observed,expected):
    if not isinstance(observed,str):return False
    return ' '.join(observed.split())==' '.join(expected.split())
def source_review(ctx,source,rows,boxes,order,stamp,adopted):
    p=ctx.plan;trial=None;rec={};report=None
    if not p.get('candidate'):
        if order.get('model_required',True) or adopted:raise ValueError('Attach the original image-model candidate and its review')
        return trial,rec,report
    f=ctx.take(p['candidate']);trial=image(f)
    if not p.get('review'):raise ValueError('Missing visual review')
    rec=read(ctx.take(p['review']))
    if rec.get('sha256')!=sha(f) or rec.get('order_sha256')!=stamp:raise ValueError('Review is not bound to this candidate and these exact approved boxes')
    report=whole(source,trial,boxes)
    report.update(candidate_sha256=sha(f),size=list(trial.size),adopted=adopted)
    if not adopted:
        reason=rec.get('rejection_reason','')
        if not isinstance(reason,str)or not reason.strip():raise ValueError('Explain why this candidate must not be used')
        report['rejection_reason']=reason
        ctx.warn('Candidate not composited. '+reason)
    if adopted:
        if source.size!=trial.size:raise ValueError('Use an aligned candidate with the original canvas dimensions')
        if source.info.get('icc_profile')!=trial.info.get('icc_profile'):raise ValueError('Review color-profile mismatch before compositing')
    return trial,rec,report
def reviewed_crop(row,rect,trial,rec):
    k=row['id'];obs=rec.get('observed',{}).get(k);flags=rec.get('checks',{}).get(k,{})
    needed=('legible'if row['target'] else 'removed','no_clipping','graphics_intact')
    if not all(flags.get(v)is True for v in needed):
        raise ValueError('Failed or absent visual confirmation: '+k+' '+str(needed))
    if not text_matches(obs,row['target']):raise ValueError('Visual transcription differs at '+k)
    return trial.crop(rect),dict(observed=obs,visual_checks={v:True for v in needed},candidate_tile_digest=crop_id(trial,rect))
def label_job(ctx):
    p=ctx.plan;order,src,rows,stamp=from_plan(ctx)
    root=ctx.take(p['brief']).parent;source=image(src)
    boxes,keep=validate_boxes(rows,order.get('protect',[]),source.size)
    if set(p.get('methods',{}))-set(p['required_ids']):raise ValueError('Unknown occurrence in methods')
    methods=[method(r,p)for r in rows]
    exact=p.get('mode','verbatim')=='verbatim'
    if exact and (p.get('methods') or any(r.get('mode') not in (None,'model') for r in rows)):
        raise ValueError('Verbatim delivery must use all reviewed model labels')
    if 'model' in methods and not exact and order.get('allow_composite')is not True:
        raise ValueError('Adopting model crops needs permission. Use verbatim when only original model files are allowed.')
    flat=[r for r,m in zip(rows,methods) if m=='typeset']
    if flat and order.get('allow_flat')is not True:
        raise ValueError('Local typesetting needs explicit permission and approved flat backgrounds')
    adopted=[r['id']for r,m in zip(rows,methods)if m=='model']
    trial,rec,report=source_review(ctx,source,rows,boxes,order,stamp,adopted)
    if exact:
        if rec.get('full_figure_intact')is not True:raise ValueError('Inspect the entire model image with all objects, edges and non-target text')
        if report['outside_changed_pixels'] and order.get('outside_policy','exact')!='visual':
            raise ValueError('This work order requires exact background pixels. Revise the candidate.')
        report['outside_policy']=order.get('outside_policy','exact')
        report['full_figure_intact']=True
    layouts=plan_all(ctx,root,order,flat)
    ctx.log('order',labels=len(rows),language=order['language'],adopted_model_crops=len(adopted))
    result=source.copy();evidence=[]
    for r,box,m in zip(rows,boxes,methods):
        idx=r['id'];expected=target(r,order['language'])
        if expected!=r['target']:raise ValueError('Text changed during planning: '+idx)
        if m=='model':
            tile,detail=reviewed_crop(r,box,trial,rec)
        else:
            tile,detail=flat_tile(source.crop(box),r,order,layouts.get(idx))
            if expected:
                lines=detail['layout']['lines']
                if compact(''.join(lines))!=compact(expected):raise ValueError('Incomplete rendered text: '+idx)
                for term in r.get('nobreak',[]):
                    if term in expected and not any(term in s for s in lines):raise ValueError('Split protected expression: '+term)
        if not exact:result.paste(tile,box)
        else:result=trial
        if m=='model' and crop_id(result,box)!=detail['candidate_tile_digest']:raise ValueError('Unreviewed crop: '+idx)
        row=dict(id=idx,region=list(box),operation=r.get('op','replace'),source_text=r['old'],target_text=expected,
                 mode=m,language=order['language'],protected_terms=r.get('preserve',[]),ref=r.get('ref',{}),
                 verified_by='reviewed_candidate' if m=='model' else 'authorized_flat_render',
                 input_tile_digest=crop_id(source,box),tile_digest=crop_id(result,box),**detail)
        evidence.append(row)
    final=p.get('output','figure.png');qc_name=p.get('check_output','labels_check.json')
    if qc_name in ('result.json','runlog.json','manifest.json',final)or not qc_name.endswith('.json'):raise ValueError('Specify distinct output paths')
    dst=ctx.out(final)
    if exact:
        original=ctx.take(p['candidate'])
        if final.lower().endswith('.png') and inspect(original)['format']!='PNG':raise ValueError('Request genuine PNG output for a .png contract')
        shutil.copyfile(original,dst)
        if sha(original)!=sha(dst):raise ValueError('Candidate bytes changed during delivery')
        checked=image(dst)
    else:checked=save_png(source,result,dst)
    audit=compare(source,checked,boxes)
    if audit['outside_changed_pixels']:
        if not exact or order.get('outside_policy')!='visual':raise ValueError('Pixels outside the approved regions changed')
        ctx.warn('Verbatim candidate has differences outside target boxes. Visual preservation reviewed, pixel identity not claimed.')
    protected=[]
    for box in keep:
        u=crop_id(source,box);v=crop_id(checked,box)
        if u!=v:raise ValueError('Protected area changed')
        protected.append(dict(box=list(box),input_sha256=u,output_sha256=v,unchanged=True))
    previews(source,checked,rows,ctx.out('audit'))
    for i,(r,box,item) in enumerate(zip(rows,boxes,evidence)):
        n=audit['target_changed_pixels'][i]
        if n==0 and item['source_text']!=item['target_text']:raise ValueError('Target unchanged: '+r['id'])
        if crop_id(checked,box)!=item['tile_digest']:raise ValueError('File readback mismatch: '+r['id'])
        item.update(changed_pixels=n,verified=True,review_index=i+1)
    check={'case_id':ctx.id,'order_sha256':stamp,'source_image':src.name,'source_sha256':sha(src),
           'output_image':final,'output_sha256':sha(dst),'size':list(checked.size),'target_language':order['language'],
           'input_dpi':source.info.get('dpi'),'output_dpi':checked.info.get('dpi'),
           'icc_sha256':hashlib.sha256(source.info['icc_profile']).hexdigest()if source.info.get('icc_profile')else None,
           'delivery_mode':p.get('mode','verbatim'),'verbatim_candidate':exact,'total':len(rows),'verified_labels':len(evidence),'labels':evidence,'pixel_audit':audit,
           'protected_regions':protected,'candidate_audit':report,'pass':True,
           'basis':'Source-to-plan checks, exact localized rendering or human/model review transcription, saved PNG readback. No OCR assertion. Boxes are half-open pixel coordinates.'}
    write(ctx.out(qc_name),check)
    # Keep check data JSON-equivalent when DPI tuples are reloaded.
    ctx.log('readback',**audit)
    return dict(figure=final,labels_check=qc_name,checks=check,changes=evidence,target_language=order['language'])
def check_job(out,plan,case):
    if not plan:return ['Use verify --plan to re-read the independent brief and rebuild all edits.']
    log=read(out/'runlog.json');qc=read(out/log['labels_check']);png=out/log['figure']
    if not qc.get('pass') or qc!=log['checks'] or sha(png)!=qc['output_sha256']:return ['Mismatched image or label audit']
    c=Case(plan,case,out)
    o,f,expected,order_key=from_plan(c)
    a=image(f);b=image(png);boxes,keep=validate_boxes(expected,o.get('protect',[]),a.size)
    if order_key!=qc['order_sha256'] or len(expected)!=len(qc['labels']) or o['language']!=qc['target_language']:
        return ['Approved language, label count or source changed']
    for row,rec,box in zip(expected,qc['labels'],boxes):
        if not rec.get('verified') or row['id']!=rec['id'] or row['target']!=rec['target_text'] or tuple(rec['region'])!=box:
            return ['Unexpected or missing text or region '+row['id']]
        if crop_id(b,box)!=rec['tile_digest']:return ['Region readback failed: '+row['id']]
    diff=compare(a,b,boxes)
    if diff!=qc['pixel_audit']:return ['Outside-region measurements differ']
    if diff['outside_changed_pixels'] and not (qc.get('verbatim_candidate') and o.get('outside_policy')=='visual'):
        return ['Outside-region mismatch']
    if qc.get('verbatim_candidate') and sha(c.take(c.plan['candidate']))!=sha(png):return ['Raw model bytes changed']
    with tempfile.TemporaryDirectory()as tmp:
        repeat=Case(plan,case,tmp);files=label_job(repeat)
        if repeat.issues or read(repeat.out(files['labels_check']))!=qc or sha(repeat.out(files['figure']))!=sha(png):
            return ['Independent replay differs from the delivery']
    return []
if __name__=='__main__':sys.exit(cli(label_job,check_job,inspect))
