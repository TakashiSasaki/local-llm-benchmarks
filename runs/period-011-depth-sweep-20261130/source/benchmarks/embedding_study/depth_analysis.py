"""Score all saved layer sweeps and export tables. --verify reproduces tables without inference."""
import argparse
import csv
import io
import json
from pathlib import Path

import numpy as np

from depth_sweep import digest, schedules, snapshot
from family_geometry import dispersion, unit
from local_llm_benchmarks.study import ROOT, assert_run_writable, load, now, resolve_run, save


def centers(vectors):
    return unit(unit(vectors).mean(axis=1))


def dist(a, b):
    return np.linalg.norm(a - b, axis=-1)


def scalar_pair(row, key, a, b):
    row[key + "_cos"] = float(np.clip(unit(a) @ unit(b), -1, 1))
    row[key + "_l2"] = float(dist(a,b))


def reference_row(vectors, native, centroid):
    v = vectors[0]
    row = {"centroid_norm": float(np.linalg.norm(centroid)),
           "order_mean_norm": float(np.linalg.norm(native.mean(axis=0)))}
    for key, ref in (("native", native[0]), ("order_mean_raw",native.mean(axis=0)),
                     ("order_mean_unit",unit(native.mean(axis=0))), ("centroid_raw",centroid),
                     ("centroid_unit",unit(centroid))):
        scalar_pair(row, key, v, ref)
    distances = dist(vectors,native)
    cosines = (unit(vectors)*unit(native)).sum(axis=-1)
    row.update(native_paired_l2_min=float(distances.min()),native_paired_l2_max=float(distances.max()),
               native_paired_cos_min=float(cosines.min()),native_paired_cos_max=float(cosines.max()),
               centroid_unit_l2_max=float(dist(vectors,unit(centroid)).max()))
    return row


def binding_scores(sets, variants, epsilon):
    a,b,p,q = variants
    rows = []
    for base,correct,foil in ((a,p,q),(b,q,p)):
        matched = unit(sets[base]) @ unit(sets[correct]).T
        swapped = unit(sets[base]) @ unit(sets[foil]).T
        worst = float(np.min(matched.min(axis=1)-swapped.max(axis=1)))
        rows.append({"matched_cos": float(matched[0,0]), "foil_cos": float(swapped[0,0]),
                     "margin": float(matched[0,0]-swapped[0,0]),"min_margin": worst,
                     "pass": int(worst > epsilon)})
    return rows


def csv_bytes(rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def score(run):
    config = load(run/"manifest.json")["config"]
    index = load(run/"raw/inputs.json")
    inputs = run/"source"/config["dataset"]
    if digest(inputs) != config["dataset_sha256"]:
        raise ValueError("Dataset hash mismatch")
    data=load(inputs)
    plans=load(run/"configs/layers.json")
    cap,eps=config["controls_l2"],config["semantic_margin"]
    conditions, trajectories, senses, bindings, references, closure = [], [], [], [], [], []
    with np.load(run/"raw/references.npz") as archive:
        native=archive["native"].astype(np.float64)
        single=dict(zip(index["singleton_names"],archive["singletons"].astype(np.float64),strict=True))
        centroid=np.stack([np.mean([single[x] for x in xs],axis=0) for xs in index["groups"]])
        refs={w:(centers(archive["tokens_"+w].astype(np.float64).mean(axis=-2)),
                 centers(archive["projected_"+w])) for w in data["senses"]}
    leakage, leakage_abs, closed_centroid = [], [], []
    leakage_by_word = {w:0.0 for w in data["senses"]}
    pairs = []
    for name in ["focused",*(n for n,_,_ in schedules())]:
        with np.load(run/"raw"/(name+".npz")) as raw:
            plan=plans.get(name,{"edge":"focused","m":-1,"open_local":-1,"open_global":-1})
            tag={"condition":name,"edge":plan["edge"],"m":plan["m"]}
            all_sets=raw["sets"].astype(np.float64)
            word_wins={}
            for w, sides in data["senses"].items():
                layer_refs, final_refs = refs[w]
                tokens=np.stack([raw[f"tokens_{w}_{i}"] for i in range(2)]).astype(np.float64)
                mean=unit(tokens.mean(axis=-2))
                separation=dist(mean[0],mean[1])
                absolute=np.max(np.abs(tokens[0]-tokens[1]),axis=(1,2))
                relative=np.linalg.norm(tokens[0]-tokens[1],axis=(1,2))/np.linalg.norm(tokens[0],axis=(1,2))
                prefix=24-plan["m"] if plan["edge"]=="upper" else 0
                if prefix:
                    leakage.append(float(relative[:prefix].max()))
                    leakage_abs.append(float(absolute[:prefix].max()))
                    leakage_by_word[w]=max(leakage_by_word[w],leakage_abs[-1])
                sims=np.einsum("ald,bld->abl",mean,layer_refs)
                if plan["edge"]=="lower":
                    boundary=plan["m"]-1
                    closure.append({**tag,"word":w,"l2_last_open":separation[boundary],
                        "l2_layer24":separation[-1],"change_after_closing":separation[-1]-separation[boundary],
                        "ratio_after_closing":separation[-1]/separation[boundary] if separation[boundary]>0 else "",
                        "min_l2_through_closed":separation[boundary:].min(),
                        "max_l2_through_closed":separation[boundary:].max(),
                        "margin0_last_open":sims[0,0,boundary]-sims[0,1,boundary],
                        "margin1_last_open":sims[1,1,boundary]-sims[1,0,boundary],
                        "margin0_layer24":sims[0,0,-1]-sims[0,1,-1],
                        "margin1_layer24":sims[1,1,-1]-sims[1,0,-1]})
                for depth in range(24):
                    trajectories.append({**tag,"word":w,"layer":depth+1,
                        "open":int(depth+1 in plan.get("open_1based",[])) if name!="focused" else "",
                        "target_unit_l2":separation[depth],"target_token_relative_l2":relative[depth],
                        "target_token_max_abs":absolute[depth],
                        "s0_ref0":sims[0,0,depth],"s0_ref1":sims[0,1,depth],
                        "s1_ref0":sims[1,0,depth],"s1_ref1":sims[1,1,depth],
                        "margin0":sims[0,0,depth]-sims[0,1,depth],
                        "margin1":sims[1,1,depth]-sims[1,0,depth]})
                passes = []
                for i,side in enumerate(sides):
                    scores=unit(raw[f"projected_{w}_{i}"]) @ final_refs.T
                    margins=scores[:,i]-scores[:,1-i]
                    passes.append(int(margins.min()>eps))
                    senses.append({**tag,"word":w,"sense":side["label"],"correct_cos":scores[:,i].mean(),
                        "other_cos":scores[:,1-i].mean(),"margin":margins.mean(),"min_margin":margins.min(),
                        "correct_orders":int(np.sum(margins>eps))})
                word_wins[w]=sum(passes)
            for pi,pool in enumerate(["focused"] if name=="focused" else ["phrase","all_tokens"]):
                sets=all_sets[:,:,pi]
                geometry=dispersion(sets[index["grid"]])
                for ia,ga in enumerate(index["grid"]):
                    for gb in index["grid"][ia:]:
                        delta=dist(sets[ga,:,None],sets[gb,None,:])
                        if ga==gb:
                            delta=delta[np.triu_indices(6,k=1)]
                        pairs.append({**tag,"pool":pool,"group_a":ga,"group_b":gb,
                                      "min_l2":delta.min(),"median_l2":np.median(delta),"max_l2":delta.max()})
                outer=float(dist(sets[:,:,None,:],sets[:,None,:,:]).max())
                row={**tag,"pool":pool,"open_local":plan["open_local"],"open_global":plan["open_global"],
                     "outer_max_all":outer,"outer_max_colors":geometry["order_l2"]["max"],
                     "regroup_min":geometry["regroup_l2"]["min"],"regroup_median":geometry["regroup_l2"]["median"],
                     "regroup_max":geometry["regroup_l2"]["max"],
                     "specific_swap":float(dist(sets[index["binding"]["color"][0],0],sets[index["binding"]["color"][1],0]))}
                for pair,variants in index["binding"].items():
                    results=binding_scores(sets,variants,eps)
                    for i,result in enumerate(results):
                        bindings.append({**tag,"pool":pool,"pair":pair,"direction":i,**result})
                    row[pair+"_wins"]=sum(result["pass"] for result in results)
                    row[pair+"_worst_margin"]=min(result["min_margin"] for result in results)
                for gi,vectors in enumerate(sets):
                    metrics=reference_row(vectors,native[gi],centroid[gi])
                    references.append({**tag,"pool":pool,"group":gi,**metrics})
                    if gi == index["grid"][0]:
                        row.update({k:metrics[k] for k in ("native_cos","native_l2","order_mean_unit_cos",
                                   "order_mean_unit_l2","centroid_unit_cos","centroid_unit_l2","centroid_raw_l2")})
                    if name=="closed" and pool=="phrase":
                        closed_centroid.append(metrics["centroid_unit_l2_max"])
                row.update({w+"_wins":n for w,n in word_wins.items()})
                row["novel_sense_wins"]=word_wins["bass"]+word_wins["palm"]
                row["novel_binding_wins"]=row["metal_wins"]+row["rescue_wins"]
                row["joint"]=int(outer<=cap and row["regroup_min"]>cap and row["color_wins"]==2 and word_wins["jaguar"]==2)
                row["novel_pass"]=int(row["novel_sense_wins"]==4 and row["novel_binding_wins"]==4)
                conditions.append(row)
    main=[r for r in conditions if r["pool"]=="phrase"]
    checks={"conditions":len(main),"max_closed_prefix_token_relative_l2":max(leakage),
            "max_closed_prefix_token_abs":max(leakage_abs),"closed_prefix_max_abs_by_word":leakage_by_word,
            "max_all_closed_centroid_l2":max(closed_centroid),
            "max_outer_l2_both_pools":max(r["outer_max_all"] for r in conditions if r["pool"]!="focused")}
    for m in (6,12,18):
        lower,upper=(plans[f"{edge}-{m:02}"] for edge in ("lower","upper"))
        assert (lower["open_local"],lower["open_global"])==(upper["open_local"],upper["open_global"])==(5*m//6,m//6)
    if len(main)!=48 or max(checks[k] for k in ("max_closed_prefix_token_relative_l2",
                                        "max_all_closed_centroid_l2","max_outer_l2_both_pools"))>cap:
        raise ValueError(f"Implementation control failed: {checks}")
    joint=[r["condition"] for r in main if r["joint"]]
    general=[r["condition"] for r in main if r["joint"] and r["novel_pass"]]
    summary={"outcome":"passed" if general else "partial","headline":f"48 schedules; {len(joint)} original joint passes; {len(general)} also pass all novel probes",
             "controls":checks,"original_joint":joint,"joint_and_novel":general,
             "groups":len(index["groups"]),"orders_per_group":6,"raw_layer_readout":"unprojected",
             "final_sense_readout":"projected; every outer order must pass"}
    return summary,{"conditions":conditions,"layers":trajectories,"senses":senses,"binding":bindings,
                    "references":references,"after-closing":closure,"pairwise-geometry":pairs}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",required=True)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--verify",action="store_true")
    mode.add_argument("--finalize",action="store_true",help="Verify saved tables then close the running measurement")
    args=parser.parse_args()
    run=resolve_run(args.run)
    manifest=load(run/"manifest.json")
    if manifest["benchmark"]!="set-depth-sweep" or not (run/"configs/collection.json").is_file():
        parser.error("Requires a collected layer sweep")
    summary,tables=score(run)
    if args.verify or args.finalize:
        assert summary==load(run/"summary.json")
        for key,rows in tables.items():
            assert csv_bytes(rows)==(run/"summaries"/(key+".csv")).read_bytes(),key
        if args.finalize:
            if manifest["status"]!="running":
                parser.error("Only a running measurement may be finalized")
            assert_run_writable(run)
            manifest.update(status="complete",finished_at=now())
            save(run/"manifest.json",manifest)
    else:
        if manifest["status"]!="running":
            parser.error("Finalize a collected, unfinished run once")
        assert_run_writable(run)
        here=Path(__file__).resolve().parent
        snapshot(run,[Path(__file__),here/"family_geometry.py",here/"depth_plot.py"])
        for key,rows in tables.items():
            (run/"summaries"/(key+".csv")).write_bytes(csv_bytes(rows))
        save(run/"summary.json",summary)
    print(json.dumps(summary))
