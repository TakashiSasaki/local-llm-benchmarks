"""Collect the registered path experiment in resumable, checksummed blocks on CPU."""
import argparse
from collections import Counter
from pathlib import Path
import platform
import sys
import time
from importlib import metadata

import numpy as np
import torch

from depth_encoder import DepthEncoder
from depth_sweep import digest, schedules, snapshot
from path_cases import build_index, inventory
from path_encoder import PathEncoder
from set_encoder import SetEncoder

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, load, now, resolve_run, save, validate_run


HERE = Path(__file__).resolve().parent
COLLECTORS = ["path_study.py","path_cases.py","path_encoder.py","depth_sweep.py","depth_encoder.py","set_encoder.py"]


def runtime(encoder):
    model = encoder.backbone
    return {"os":platform.platform(),"python":platform.python_version(),
            "packages":{k:metadata.version(k) for k in ("numpy","torch","transformers","tokenizers","safetensors")},
            "threads":torch.get_num_threads(),"weights_frozen":not any(p.requires_grad for p in model.parameters()),
            "device":str(next(model.parameters()).device),"dtype":str(next(model.parameters()).dtype),
            "attention":model.config._attn_implementation,"local_radius":model.config.sliding_window,
            "layer_types":model.config.layer_types,"embedding_dim":model.config.embedding_dim,
            "hidden_size":model.config.hidden_size}


def layout_audit(encoder, index):
    elements=index["elements"]
    pieces=[list(encoder.tokenize(x["text"])) for x in elements]
    fingerprints={}
    audit=[]
    for ci,case in enumerate(index["cases"]):
        ids=list(dict.fromkeys(case["ids"]))
        parts=[elements[j]["parts"] for j in ids]
        tokens=[t for j in ids for t in pieces[j]]
        encoder.encoder.check_length(len(tokens))
        positions=Counter((pos,t) for j in ids for pos,t in enumerate(pieces[j]))
        key=(case["suite"],case["case"],case["n"])
        current=(inventory(parts),Counter(tokens),positions)
        base=fingerprints.setdefault(key,current)
        same=[a==b for a,b in zip(base,current,strict=True)]
        if case["suite"]=="tree" and case["variant"] not in ("rename","remove"):
            if not same[0]:
                raise AssertionError((ci,case["variant"],"name inventory changed"))
        if case["suite"]=="crossed" and not all(same):
            raise AssertionError((ci,"uncontrolled crossed context"))
        audit.append({"id":ci,"tokens":len(tokens),"unique":len(ids),
                      "same_components":same[0],"same_tokens":same[1],"same_position_tokens":same[2]})
    return {"token_ids":pieces,"audit":audit}


def chunks(index, config):
    cases=index["cases"]
    # Baselines and the six- versus thirteen-block comparisons come first.
    for method in ["native",*config["methods"]]:
        for suite in ("tree","crossed","global","binding","roles","theme"):
            if method.startswith("parent-") and suite=="roles":
                continue
            ids=[i for i,c in enumerate(cases) if c["suite"]==suite]
            for start in range(0,len(ids),24):
                yield method, f"{method}-{suite}-{start:03}",ids[start:start+24]
    subset=[i for i,c in enumerate(cases) if c["panel"]]
    for method,_,_ in schedules():
        if method not in config["methods"]:
            yield method,method+"-panel",subset


def reference_vectors(encoder, index):
    layered=DepthEncoder(encoder)
    result={}
    for word,sides in index["words"].items():
        vectors=[]
        blocks=[]
        for label,cues,sentences in sides:
            pairs=[layered.anchor(text,word) for text in sentences]
            vectors.append(np.stack([v.numpy() for h,v in pairs]))
            blocks.append(np.stack([h.mean(dim=1).numpy() for h,v in pairs]))
        result["ref_"+word]=np.stack(vectors)
        result["layers_"+word]=np.stack(blocks)
    result["themes"]=np.stack([encoder.text(text,{}).vector.numpy() for _,_,text in index["topics"]])
    return result


def collect_chunk(encoder, index, method, ids):
    elements=index["elements"]
    vectors,targets,states,counts=[],[],[],[]
    for ci in ids:
        case=index["cases"][ci]
        records=[elements[j] for j in case["ids"]]
        kind=records[0]["kind"]
        target=case["target"]
        if method=="native":
            full="\n".join(dict.fromkeys(x["text"] for x in records))
            offset=records[0]["text"].rfind("/")+1
            spans={target:(offset,offset+len(target))} if target else {}
            output=encoder.encoder.text(full,spans)
            vectors.append(output.vector[None].numpy())
            counts.append(len(encoder.tokenize(full)))
            if target:
                targets.append(output.members[target].numpy())
            continue
        output=encoder.encode([x["parts"] for x in records],method,kind,(0,target) if target else None)
        vectors.append(output.vectors.numpy())
        counts.append(output.tokens)
        if target:
            targets.append(output.target.numpy())
            states.append(output.layers.numpy())
    result={"ids":np.array(ids),"sets":np.stack(vectors),"tokens":np.array(counts),
            "target_ids":np.array([ci for ci in ids if index["cases"][ci]["target"]],dtype=np.int64)}
    if targets:
        result["targets"]=np.stack(targets)
    if states:
        result["layers"]=np.stack(states)
    if not all(np.isfinite(v).all() for v in result.values()):
        raise ValueError("Non-finite values")
    return result


def recorded(run, journal, name, fn):
    path=run/"raw"/(name+".npz")
    if name in journal:
        if digest(path)!=journal[name]["sha256"]:
            raise ValueError(f"Checksum mismatch for {name}")
        return
    started=time.perf_counter()
    arrays=fn()
    tmp=path.with_suffix(".tmp")
    with tmp.open("wb") as file:
        np.savez_compressed(file,**arrays)
    tmp.replace(path)
    journal[name]={"sha256":digest(path),"elapsed_s":round(time.perf_counter()-started,3),
                   "finished_at":now(),"rows":len(arrays.get("ids",[]))}
    save(run/"configs/blocks.json",journal)
    print(f"{len(journal):03} {name} {journal[name]['elapsed_s']} s",flush=True)


def measure(run, model_dir, resume):
    manifest=validate_run(run)
    config=manifest["config"]
    if manifest["benchmark"]!="path-sets" or manifest["harness"]!="transformers":
        raise ValueError("Select the registered Transformers run")
    if manifest["status"] not in (("failed","running") if resume else ("planned",)):
        raise ValueError("Use a fresh run, or --resume with the original inputs and code")
    assert_run_writable(run)
    paths=[HERE/n for n in COLLECTORS]+[ROOT/"src/local_llm_benchmarks"/n for n in ("study.py","periods.py")]
    for name,sha in config["inputs_sha256"].items():
        if digest(ROOT/name)!=sha:
            raise ValueError(f"Input changed: {name}")
        paths.append(ROOT/name)
    for name,sha in config["assets_sha256"].items():
        if digest(model_dir/name)!=sha:
            raise ValueError(f"Checkpoint changed: {name}")
    snapshot(run,paths)
    index=build_index(ROOT/config["dataset"],config)
    index_path=run/"raw/inputs.json"
    if index_path.exists() and load(index_path)!=index:
        raise ValueError("Case ordering changed")
    if not index_path.exists():
        save(index_path,index)
    manifest.setdefault("started_at",now())
    manifest.update(status="running")
    manifest.pop("error",None)
    save(run/"manifest.json",manifest)
    torch.set_num_threads(config["threads"])
    base=SetEncoder(model_dir)
    base.backbone.requires_grad_(False)
    encoder=PathEncoder(base)
    for fname,value in (("runtime",runtime(encoder)),("token-audit",layout_audit(encoder,index))):
        out=run/"configs"/(fname+".json")
        if out.exists() and load(out)!=value:
            raise ValueError(f"{fname} changed on resume")
        if not out.exists():
            save(out,value)
    journal_path=run/"configs/blocks.json"
    journal=load(journal_path) if journal_path.exists() else {}
    recorded(run,journal,"references",lambda:reference_vectors(base,index))
    # Keep individually embedded paths available as a distinct baseline for the all-closed control.
    def singles(ids):
        return {"ids":np.array(ids),"sets":np.stack([base.text(index["elements"][j]["text"],{}).vector.numpy() for j in ids])}
    for start in range(0,len(index["elements"]),128):
        ids=list(range(start,min(start+128,len(index["elements"]))))
        recorded(run,journal,f"single-{start:04}",lambda:singles(ids))
    for method,name,ids in chunks(index,config):
        recorded(run,journal,name,lambda:collect_chunk(encoder,index,method,ids))
    save(run/"configs/collected.json",{"finished_at":now(),"blocks":len(journal),
           "cases":len(index["cases"]),"unique_elements":len(index["elements"]),
           "block_manifest_sha256":digest(journal_path),"input_sha256":digest(index_path)})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",required=True)
    parser.add_argument("--model-dir",required=True,type=Path)
    parser.add_argument("--resume",action="store_true")
    args=parser.parse_args()
    run=resolve_run(args.run)
    # Windows byte-range lock is released by the OS on interruptions.
    import msvcrt
    if load(run/"manifest.json")["status"]=="complete":
        parser.error("A completed run is immutable")
    with (run/"logs/collector.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        try:
            measure(run,args.model_dir,args.resume)
        except BaseException as exc:
            manifest=load(run/"manifest.json")
            if manifest["status"]=="running":
                manifest.update(status="failed",error=type(exc).__name__)
                save(run/"manifest.json",manifest)
            raise
