"""Shared execution contract. Only runtime files and the operator plan are inputs."""
from pathlib import Path
import datetime as dt, json, hashlib, os, re, shutil, sys, tempfile, math, csv, io, platform
from importlib import metadata
from contextlib import contextmanager

def read(p):
    def reject(v): raise ValueError("Nonfinite JSON token "+str(v))
    def unique(pairs):
        obj={}
        for k,v in pairs:
            if k in obj:raise ValueError("Duplicate key in JSON: "+k)
            obj[k]=v
        return obj
    return json.loads(Path(p).read_text(encoding="utf-8-sig"),parse_constant=reject,object_pairs_hook=unique)

def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False,default=convert)+"\n",encoding="utf-8")

def convert(v):
    if isinstance(v,(Path,dt.date,dt.datetime)):return str(v)
    if hasattr(v,"tolist"):return v.tolist()
    raise TypeError(type(v).__name__)

def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for buf in iter(lambda:f.read(1024*1024),b""):h.update(buf)
    return h.hexdigest()

def safe(base,name):
    root=Path(base).resolve()
    p=(root/str(name)).resolve()
    if p==root or root not in p.parents: raise ValueError("Path is not within output directory: "+str(name))
    return p

def table(path,rows,columns=None):
    columns=columns or list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=columns,lineterminator="\n",extrasaction="raise")
        w.writeheader()
        for row in rows:w.writerow({k:json.dumps(v,ensure_ascii=False,allow_nan=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})

def dictionaries(path):
    with Path(path).open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))

def relpaths(root):
    return {f.relative_to(root).as_posix():f for f in sorted(root.rglob("*")) if f.is_file() and not f.is_symlink() and "__pycache__" not in f.parts}

def where(p,root):
    p=Path(p).resolve()
    try:return p.relative_to(root.resolve()).as_posix()
    except ValueError:return p.name

def contract(case):
    c=case.get("output_contract") or {}
    if not isinstance(c,dict): c={"required_fields":c} if isinstance(c,list) else {}
    return c

def mandatory(item):
    return not isinstance(item,dict) or (item.get('required') is not False and item.get("optional") is not True)

def names(v):
    if isinstance(v,str):return [v]
    if isinstance(v,dict):return [k for k,q in v.items() if mandatory(q)]
    if not isinstance(v,list):return []
    return [str(x if isinstance(x,str) else (x.get("name") or x.get("key") or x.get("field") or x.get("path") or x.get("file_name") or "")) for x in v if isinstance(x,(str,dict)) and mandatory(x)]

def get_schema(c):
    for k in ["result_schema","result_json_schema","schema","result_json","result.json","result"]:
        if isinstance(c.get(k),dict):
            s=c[k]
            if 'schema' in s and isinstance(s["schema"],dict):return s["schema"]
            if any(k in s for k in ("fields","properties","required","required_keys","required_fields","oneOf","anyOf","allOf","additionalProperties")) or s.get("type") in ("object","dict") or "type" not in s:return s
    return c

def need_fields(c):
    s=get_schema(c);fields=[]
    for row in (s,c):
        for k in ["required","required_keys","required_fields","result_fields","required_result_fields","result_json_fields","mandatory_fields","required_result_keys","required_json_keys"]:
            fields.extend(names(row.get(k)))
    if isinstance(s.get("fields"),(dict,list)):
        if not fields:fields.extend(names(s['fields']))
        else:
            items=s['fields'].items() if isinstance(s['fields'],dict) else [(v.get('name') or v.get('key') or v.get('field'),v) for v in s['fields'] if isinstance(v,dict)]
            fields.extend(k for k,v in items if isinstance(v,dict) and v.get("required") is True)
    if not fields and 'properties' not in s and not any(k in s for k in ("fields","oneOf","anyOf","allOf")):
        types=('str','string','array','object','list','dict','integer','boolean','number','int','float','bool','path','file')
        meta={'type','items','result.json','result_json','schema','result_schema','required','properties','additionalProperties','description','title','required_fields','required_files','files','output_files','deliverables','result_json_schema'}
        fields=[k for k,v in s.items() if k not in meta and (str(v).lower() in types or (isinstance(v,dict) and v.get("type") in types and mandatory(v)))]
    fields.extend([k for k,v in c.items() if isinstance(v,dict) and "value" in v and mandatory(v)])
    return [k for k in dict.fromkeys(fields) if k]

def filename(v):
    if not isinstance(v,str):return None
    f=v.strip().replace(chr(92),"/").removeprefix("/app/output/").removeprefix("./")
    if not f or f.startswith("/") or ".." in f.split("/") or any(k in f for k in "*{}[]<>:") or any(ord(x)<32 for x in f):return None
    if not re.fullmatch(r"[.][A-Za-z0-9_-]{1,14}",Path(f).suffix):return None
    return f

def file_entries(v):
    if isinstance(v,str):
        f=filename(v)
        if f:yield f
    elif isinstance(v,list):
        for entry in v:yield from file_entries(entry)
    elif isinstance(v,dict):
        if not mandatory(v):return
        for k in ("path","relative_path","output_path","file_name","filename","file","value","name"):
            f=filename(v.get(k))
            if f:
                yield f
                return
        for k,item in v.items():
            if k in ("description","purpose","type","format","media_type","required","optional","title","comment") or not mandatory(item):continue
            f=filename(k)
            if f:yield f
            elif isinstance(item,(str,list,dict)):yield from file_entries(item)

def need_files(c):
    files=[]
    for key in ['required_files','mandatory_files','required_artifacts','output_files','deliverables','files']:
        files.extend(file_entries(c.get(key)))
    for k,v in c.items():
        if isinstance(v,dict) and mandatory(v):
            f=filename(v.get("value"))
            if f and (v.get("type") in ("path","file","filepath") or re.search(r"[.](png|jpg|svg|pdf|pptx|txt|csv|json|md|tiff?|eps|xlsx)$",f,re.I)):files.append(f)
    return list(dict.fromkeys(files))

def json_equal(a,b):
    if isinstance(a,bool) or isinstance(b,bool):return type(a) is type(b) and a==b
    if isinstance(a,dict) and isinstance(b,dict):return a.keys()==b.keys() and all(json_equal(a[k],b[k]) for k in a)
    if isinstance(a,list) and isinstance(b,list):return len(a)==len(b) and all(json_equal(x,y) for x,y in zip(a,b))
    return a==b

def explicit_null(schema):
    if isinstance(schema,str):return schema=="null"
    if not isinstance(schema,dict):return False
    t=schema.get('type')
    return (t=='null' or isinstance(t,list) and 'null' in t or schema.get('const',1) is None or None in (schema.get('enum') or []) or
            any(explicit_null(x) for k in ('oneOf','anyOf','allOf') for x in schema.get(k,[])))

def validate(obj,s,path='result'):
    errors=[]
    if isinstance(s,str):s={'type':s}
    if not isinstance(s,dict):return errors
    types={'number':(int,float),'integer':int,'string':str,'boolean':bool,'object':dict,'array':list,'null':type(None),
           'int':int,'float':(int,float),'str':str,'bool':bool,'dict':dict,'list':list}
    kind=s.get("type")
    if isinstance(kind,list):
        if not any(not validate(obj,{'type':item},path) for item in kind):return [path+" type mismatch"]
    for key in ('anyOf','oneOf','allOf'):
        if key in s and isinstance(s[key],list):
            ok=sum(not validate(obj,x,path) for x in s[key])
            if (key=='anyOf' and not ok) or (key=='oneOf' and ok!=1) or (key=='allOf' and ok!=len(s[key])):errors.append(path+" failed "+key)
    if isinstance(kind,str) and kind in types:
        if not isinstance(obj,types[kind]) or (kind in ['integer','number','int','float'] and isinstance(obj,bool)):
            return [path+" expected "+kind]
    if 'enum' in s and not any(json_equal(obj,option) for option in s['enum']):errors.append(path+" not in enum")
    if 'const' in s and not json_equal(obj,s['const']):errors.append(path+" violates constant")
    if isinstance(obj,(int,float)) and not isinstance(obj,bool):
        if isinstance(obj,float) and not math.isfinite(obj):errors.append(path+" nonfinite")
        if 'minimum' in s and obj<s['minimum']:errors.append(path+" below minimum")
        if 'maximum' in s and obj>s['maximum']:errors.append(path+" above maximum")
        if 'exclusiveMinimum' in s and obj<=s['exclusiveMinimum']:errors.append(path+" not above exclusiveMinimum")
        if 'exclusiveMaximum' in s and obj>=s['exclusiveMaximum']:errors.append(path+" not below exclusiveMaximum")
    if isinstance(obj,dict):
        props=s.get('properties',s.get('fields',s))
        if isinstance(props,list):props={(x.get('name') or x.get('key') or x.get('field')):x for x in props if isinstance(x,dict)}
        if not isinstance(props,dict):props={}
        for k in names(s.get('required')):
            if k and k not in obj:errors.append(path+"."+k+" missing")
        if s.get("additionalProperties") is False:
            errors.extend(path+"."+k+" unexpected" for k in set(obj)-set(props))
        for k,v in obj.items():
            if k in props:errors+=validate(v,props[k],path+"."+k)
            elif isinstance(s.get("additionalProperties"),dict):errors+=validate(v,s["additionalProperties"],path+"."+k)
    if isinstance(obj,list):
        if len(obj)<s.get("minItems",0):errors.append(path+" too few items")
        if "maxItems" in s and len(obj)>s["maxItems"]:errors.append(path+" too many items")
        if s.get("uniqueItems") and len({json.dumps(v,sort_keys=True,default=convert) for v in obj})!=len(obj):errors.append(path+" duplicate items")
        if "items" in s:
            for i,v in enumerate(obj):errors+=validate(v,s["items"],path+f"[{i}]")
    if isinstance(obj,str):
        if len(obj)<s.get("minLength",0):errors.append(path+" too short")
        if "maxLength" in s and len(obj)>s["maxLength"]:errors.append(path+" too long")
        if "pattern" in s and not re.search(s["pattern"],obj):errors.append(path+" pattern mismatch")
    return errors

def get(v,expr):
    for item in expr.lstrip("$.").split("."):
        if item:v=v[int(item)] if isinstance(v,list) else v[item]
    return v

def project_rows(spec,stage):
    f=safe(stage,spec['$table']);columns=spec['columns']
    if not columns:raise ValueError("Specify the requested row fields")
    with f.open("r",encoding="utf-8-sig",newline="") as fp:
        source=csv.DictReader(fp)
        if not source.fieldnames or len(source.fieldnames)!=len(set(source.fieldnames)):raise ValueError("Missing or ambiguous projection header")
        def project(row,n):
            out={}
            for k,option in columns.items():
                opt={"source":option} if isinstance(option,str) else option
                name=opt.get("source",k);v=row[name];typ=opt.get('type','string')
                if v is None:raise ValueError(f"{f.name} record {n} missing column {name}")
                if v=="" and opt.get("nullable"):v=None
                elif typ in ('string','str'):pass
                elif typ in ('number','float'):
                    v=float(v)
                    if not math.isfinite(v):raise ValueError("Nonfinite projection at "+k)
                elif typ in ('integer','int'):
                    if not re.fullmatch(r"[+-]?\d+",v):raise ValueError(f"{f.name} record {n} invalid integer {name}")
                    v=int(v)
                elif typ in ('boolean','bool'):
                    if v.lower() not in ('true','false','0','1'):raise ValueError("Boolean required for "+k)
                    v=v.lower() in ('true','1')
                else:raise ValueError("Unknown projection "+typ)
                out[k]=v
            return out
        return [project(row,n) for n,row in enumerate(source,1)]

def bind(v,data,stage):
    if isinstance(v,dict) and '$table' in v:return project_rows(v,stage)
    if isinstance(v,dict):return {k:bind(x,data,stage) for k,x in v.items()}
    if isinstance(v,list):return [bind(x,data,stage) for x in v]
    if isinstance(v,str):
        if v.startswith("$."):return get(data,v)
        if v.startswith("@json:"):return read(safe(stage,v[6:]))
        if v.startswith("@csv:"):return dictionaries(safe(stage,v[5:]))
        if v.startswith("@text:"):return safe(stage,v[6:]).read_text("utf-8-sig")
        if v.startswith("@file:"):
            name=v[6:];p=safe(stage,name)
            if not p.is_file():raise FileNotFoundError(name)
            return name
    return v

class Case:
    def __init__(self,plan,case,stage):
        self.planfile=Path(plan).resolve()
        self.plan=read(plan)
        self.stage=Path(stage)
        self.src=self.planfile.parent
        self.casefile=Path(case).resolve() if case else None
        self.case=read(case) if case else {}
        self.c=contract(self.case)
        self.id=self.case.get("case_id",self.plan.get("case_id"))
        if self.id is None:raise ValueError("Provide case_id in case.json or plan")
        if self.plan.get('case_id',self.id)!=self.id:raise ValueError("plan and case_id disagree")
        self.used={}; self.warnings=[]; self.issues=[];self.events=[]
        self.english=str(self.plan.get("language",self.case.get("language","zh"))).lower().startswith(("en","英文","英语"))
        self.take(self.planfile)
        if self.casefile:
            self.take(self.casefile)
            if (self.casefile.parent/"task.md").is_file():self.take(self.casefile.parent/"task.md")
        for s in self.plan.get("evidence_files",[]):self.take(s)
    def take(self,name):
        p=Path(name)
        if not p.is_absolute():p=self.src/p
        if not p.is_file():raise FileNotFoundError(str(name))
        p=p.resolve()
        if p not in self.used:self.used[p]={"file":where(p,self.src),"sha256":sha(p),"bytes":p.stat().st_size}
        return p
    def out(self,name):
        f=safe(self.stage,name)
        f.parent.mkdir(exist_ok=True,parents=True)
        return f
    def log(self,what,**kw):self.events.append({"step":what,**kw})
    def warn(self,msg):
        if msg not in self.warnings:self.warnings.append(msg)
    def fail(self,msg):
        if msg not in self.issues:self.issues.append(msg)
    def finish(self,data):
        s=self.stage
        for target,orig in self.plan.get("file_map",{}).items():
            if target in ("result.json","manifest.json"):raise ValueError("reserved file "+target)
            a,b=safe(s,orig),self.out(target)
            if a!=b:
                if b.exists():raise ValueError("file_map would overwrite "+target)
                shutil.copyfile(a,b)
        for k,v in self.used.items():
            if sha(k)!=v["sha256"]:self.fail("Input changed while executing: "+v['file'])
        for name in need_files(self.c):
            if name not in ("result.json","manifest.json") and not safe(s,name).is_file():self.fail("Required file missing: "+name)
        versions={"python":platform.python_version()}
        imports={"matplotlib":"matplotlib","numpy":"numpy","scipy":"scipy","PIL":"pillow","fitz":"pymupdf","pymupdf":"pymupdf","lxml":"lxml","openpyxl":"openpyxl","pypdf":"pypdf","resvg_py":"resvg-py"}
        for key,pkg in imports.items():
            if key in sys.modules:
                try:versions[pkg]=metadata.version(pkg)
                except metadata.PackageNotFoundError:pass
        data.update(case_id=self.id,sources=list(self.used.values()),uncertainty=self.warnings,issues=self.issues,
                    status="partial" if self.issues else "complete",software=versions,steps=self.events)
        data.setdefault("changes",[])
        data.setdefault("artifacts",sorted(relpaths(s)))
        props=get_schema(self.c).get("properties",{})
        strict=get_schema(self.c).get("additionalProperties") is False or self.plan.get("strict_result",False)
        result={k:v for k,v in data.items() if not strict or k in set(need_fields(self.c)+list(props)+["case_id"])}
        for k,v in self.c.items():
            if isinstance(v,dict) and mandatory(v) and isinstance(v.get("value"),str):
                name=filename(v["value"])
                if name in need_files(self.c) and safe(s,name).is_file():result[k]=name
        for k,v in self.plan.get("bind",{}).items():
            if k in ("case_id","issues","status","software","steps"):raise ValueError("Reserved binding "+k)
            if k in ("sources","uncertainty","changes") and isinstance(v,str) and not v.startswith(('$.','@csv:','@json:','@text:','@file:')):raise ValueError("Link evidence fields to actual output")
            try:result[k]=bind(v,data,s)
            except (KeyError,IndexError,TypeError,FileNotFoundError) as e:self.fail(f"Unresolved {k}: {e}")
        if self.plan.get("strict_files",False):
            allowed=set(need_files(self.c))
            if not allowed:self.fail("strict_files requires an explicit file inventory")
            elif "artifacts" in result:result["artifacts"]=[n for n in result["artifacts"] if n in allowed]
        for msg in check_contract(self.case,result):self.fail(msg)
        if self.issues:
            data["status"]="partial"
            if "status" in result:result["status"]="partial"
        write(self.out("runlog.json"),data)
        write(self.out("result.json"),result)
        files=relpaths(s)
        digest={k:sha(f) for k,f in files.items() if k!="manifest.json"}
        write(self.out("manifest.json"),{"case_id":self.id,"files":digest,"source_files":list(self.used.values()),"status":data["status"]})
        return data['status']

def check_contract(case,result):
    errors=[];c=contract(case)
    if "case_id" in case and case["case_id"]!=result.get('case_id'):errors.append("case_id mismatch")
    for key in need_fields(c):
        try:
            obj=result[key] if key in result else get(result,key)
            schema=get_schema(c)
            props=schema.get("properties",schema.get("fields",schema))
            if isinstance(props,list):props={(v.get("name") or v.get("key") or v.get("field")):v for v in props if isinstance(v,dict)}
            if obj is None and not explicit_null(props.get(key) if isinstance(props,dict) else None):errors.append("Missing data: "+key)
        except (KeyError,TypeError,IndexError,ValueError):errors.append("Required key missing: "+key)
    for k,v in c.items():
        if isinstance(v,dict) and mandatory(v) and isinstance(v.get("value"),str):
            name=filename(v["value"])
            if name in need_files(c) and result.get(k)!=name:errors.append(k+" must point to "+name)
    errors+=validate(result,get_schema(c))
    return errors

def verify(out,case=None):
    d=Path(out);errors=[];c=read(case) if case else {}
    files=relpaths(d)
    for key in ["manifest.json","runlog.json","result.json"]+need_files(contract(c)):
        if key not in files or files[key].stat().st_size==0:errors.append("Missing or empty: "+key)
    if "manifest.json" in files:
        man=read(files["manifest.json"]);di=man.get("files",{})
        for name in sorted((set(files)-{"manifest.json"})^set(di)):errors.append("Inventory differs: "+name)
        for name,h in di.items():
            if name in files and sha(files[name])!=h:errors.append("SHA256 mismatch: "+name)
        if man['status']!="complete":errors.append("Status "+man['status'])
    if "result.json" in files:
        result=read(files['result.json']);errors+=check_contract(c,result)
        if "runlog.json" in files:
            data=read(files["runlog.json"])
            if data['case_id']!=result.get('case_id'):errors.append("runlog.case_id mismatch")
            if data.get("status")!="complete" or data.get("issues"):errors.append("Run record has unresolved issues")
            if "manifest.json" in files:
                if man.get("source_files")!=data.get("sources"):errors.append("Source list mismatch")
                if man.get("case_id")!=data.get("case_id"):errors.append("Inventory case_id differs")
            for name in data.get("artifacts",[]):
                if isinstance(name,str) and name not in files:errors.append("Missing artifact "+name)
    return errors

def verify_bindings(out,plan,case):
    """Rebuild the actual delivered fields even if someone recomputes the inventory hashes."""
    if not plan:return []
    out=Path(out);data=read(out/'runlog.json');delivered=read(out/'result.json');cfg=read(plan)
    c=contract(read(case)) if case else {}
    errors=[];rule=cfg.get('bind',{});refs={}
    ctx=Case(plan,case,out)
    for asset in ctx.used.values():
        if asset not in data.get("sources",[]):errors.append("Source input has changed: "+asset["file"])
    for record in data.get("sources",[]):
        path=(ctx.src/record["file"]).resolve()
        if path in ctx.used or ctx.src not in path.parents or not path.is_file():continue
        if sha(path)!=record["sha256"]:errors.append("Source content changed "+record["file"])
    for k,v in c.items():
        if isinstance(v,dict) and mandatory(v) and isinstance(v.get("value"),str):
            name=filename(v["value"])
            if name in need_files(c):refs[k]=name
    for target,src in cfg.get("file_map",{}).items():
        if sha(safe(out,target))!=sha(safe(out,src)):errors.append("Alias "+target+" differs from "+src)
    expected={k:v for k,v in data.items() if k in delivered}
    expected.update(refs)
    for k,v in rule.items():expected[k]=bind(v,data,out)
    if cfg.get('strict_files') and 'artifacts' in expected:expected['artifacts']=[k for k in expected['artifacts'] if k in set(need_files(c))]
    for k,real in expected.items():
        if k not in delivered or not json_equal(real,delivered[k]):
            if isinstance(real,list) and isinstance(delivered.get(k),list):
                got=delivered[k]
                if len(real)!=len(got):errors.append(f"{k} row count expected {len(real)}, got {len(got)}")
                for i,(a,b) in enumerate(zip(real,got),1):
                    if not json_equal(a,b):
                        fields=[c for c in a if not isinstance(b,dict) or c not in b or not json_equal(a[c],b[c])] if isinstance(a,dict) else []
                        errors.append(f"{k} item {i} mismatch "+", ".join(fields))
                        break
            else:errors.append("Delivered value differs for "+k)
    if not cfg.get("strict_result") and get_schema(c).get("additionalProperties") is not False:
        errors.extend("Missing published field "+k for k in data if k not in delivered)
    return errors

def run(plan,out,case,worker):
    out=Path(out).resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):raise ValueError("Use a fresh output directory. Prior results remain intact.")
    out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent,prefix=".stage-") as d:
        stage=Path(d);ctx=None
        try:
            ctx=Case(plan,case,stage)
            data=worker(ctx)
            status=ctx.finish(data)
        except Exception as exc:
            if os.getenv("SKILL_DEBUG"):import traceback;traceback.print_exc()
            status="failed"
            ident=getattr(ctx,"id",None)
            if ident is None:
                try:ident=read(case if case else plan).get("case_id")
                except Exception:pass
            write(stage/"result.json",{"case_id":ident,"status":status,"error":type(exc).__name__,"detail":str(exc),"uncertainty":["No validated final result. Inspect the input and retry in a new directory."]})
            print(type(exc).__name__,str(exc),file=sys.stderr)
        out.mkdir(exist_ok=True)
        for f in sorted(stage.iterdir(),key=lambda f:f.name=="result.json"):os.replace(f,out/f.name)
    print(json.dumps({"status":status,"result":str(out/"result.json"),"issues":getattr(ctx,"issues",[])},ensure_ascii=False))
    return {"complete":0,"partial":2,"failed":1}[status]

def inspect_case(p):
    case=read(p);c=contract(case)
    return {"case_id":case.get("case_id"),"fields":need_fields(c),"files":need_files(c),"case_keys":list(case),"output_contract":c,"inventory":[{"file":k,"bytes":f.stat().st_size} for k,f in relpaths(Path(p).parent).items()][:160]}

def cli(worker,extra=None,inspect_input=None):
    import argparse
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="cmd",required=True)
    parser_r=sub.add_parser("run");parser_r.add_argument("plan");parser_r.add_argument("out");parser_r.add_argument("--case")
    parser_v=sub.add_parser("verify");parser_v.add_argument("out");parser_v.add_argument("--case");parser_v.add_argument("--plan")
    parser_i=sub.add_parser("inspect");parser_i.add_argument("file");parser_i.add_argument("--case",action="store_true")
    a=parser.parse_args()
    if a.cmd=="run":return run(a.plan,a.out,a.case,worker)
    if a.cmd=="inspect":
        ans=inspect_case(a.file) if a.case or not inspect_input else inspect_input(Path(a.file))
        print(json.dumps(ans,ensure_ascii=False,indent=2,default=convert));return 0
    errors=verify(a.out,a.case)
    if a.plan and (Path(a.out)/"runlog.json").is_file():
        try:errors+=verify_bindings(a.out,a.plan,a.case)
        except Exception as exc:errors.append("Binding verification: "+str(exc))
    if extra and (Path(a.out)/"runlog.json").is_file():
        try:errors+=extra(Path(a.out),a.plan,a.case)
        except Exception as exc:errors.append(type(exc).__name__+": "+str(exc))
    print(json.dumps({"pass":not errors,"errors":errors},ensure_ascii=False))
    return 1 if errors else 0


def select_files(stage,output,case):
    """Copy approved deliverables only, after validating the staged run. Never delete or upload."""
    stage=Path(stage);output=Path(output)
    errors=verify(stage,case)
    if errors:raise ValueError(errors)
    c=read(case);required=need_files(contract(c))
    if not required:raise ValueError("No explicit artifact inventory in this case. Keep the complete run.")
    selected=list(dict.fromkeys(["result.json"]+required))
    result=read(stage/"result.json")
    if result.get('status','complete')!='complete':raise ValueError("Address partial results before strict selection")
    if output.exists() and any(output.iterdir()):raise ValueError("Use empty destination")
    for name in selected:
        src=safe(stage,name);dst=safe(output,name)
        if not src.is_file() or src.is_symlink():raise ValueError(name)
    for name in selected:
        src=safe(stage,name);dst=safe(output,name)
        dst.parent.mkdir(exist_ok=True,parents=True);shutil.copyfile(src,dst)
        if sha(dst)!=sha(src):raise ValueError("Copy digest mismatch "+name)
    print(json.dumps({"selected":selected,"case_id":c.get('case_id')},ensure_ascii=False))
if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=="select":select_files(*sys.argv[2:])
    elif len(sys.argv)==4 and sys.argv[1]=="check":
        errors=check_contract(read(sys.argv[2]),read(sys.argv[3]));print(json.dumps(errors,ensure_ascii=False));sys.exit(int(bool(errors)))
    else:sys.exit("Use core.py select STAGE DEST CASE or core.py check CASE RESULT")
