"""Standalone typesetting unit test with a schematic fixture. No model call, account or network."""
import sys,json,subprocess
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
root=Path(__file__).resolve().parent
def write(p,a):p.write_text(json.dumps(a,ensure_ascii=False,indent=2),'utf8')
def main(d):
    d.mkdir(parents=True,exist_ok=False)
    im=Image.new('RGB',(640,260),'white');draw=ImageDraw.Draw(im)
    draw.line((42,65,596,65),fill='#00857f',width=8)
    for x in [88,320,552]:draw.ellipse((x-13,52,x+13,78),fill='#114261')
    try:font=ImageFont.truetype('DejaVuSans.ttf',26)
    except OSError:font=ImageFont.load_default()
    draw.text((74,123),'Pulse duraton',font=font,fill='#132e48')
    draw.text((420,123),'old note',font=font,fill='#132e48')
    im.save(d/'original.png')
    write(d/'case.json',dict(case_id='local-typography-demo',output_contract={
        'figure':dict(type='path',required=True,value='figure.png'),
        'labels_check':dict(type='path',required=True,value='labels_check.json')}))
    write(d/'brief.json',dict(original='original.png',language='en',expected_count=2,mode='typeset',allow_flat=True,
         model_required=False,background='#ffffff',min_px=16,max_px=27,protect=[[20,25,620,89]],labels=[
          dict(id='dur',old='Pulse duraton',box=[36,100,372,194],en='Pulse duration 15 μs',preserve=['15 μs']),
          dict(id='note',old='old note',op='delete',box=[390,100,605,194])]))
    def run(file,*args):
        subprocess.run([sys.executable,'-B',str(root/file),*args],cwd=d,check=True)
    run('prepare.py','case.json','brief.json','draft')
    run('run.py','run','draft/plan.json','out','--case','case.json')
    run('run.py','verify','out','--case','case.json','--plan','draft/plan.json')
    run('core.py','select','out','delivery','case.json')
    chk=json.loads((d/'delivery/labels_check.json').read_text('utf8'))
    if chk['pixel_audit']['outside_changed_pixels'] or chk['labels'][1]['target_text']!='':raise ValueError('Unexpected demo result')
    print('Verified local example in',d.name)
if __name__=='__main__':main(Path(sys.argv[1]if len(sys.argv)>1 else 'local-proof-example').resolve())
