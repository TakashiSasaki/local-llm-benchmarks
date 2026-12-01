"""Render standalone figures from the scored tables; no model loading."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np


COLORS={"upper":"#125d93","lower":"#ba5026","focused":"#505060"}
STYLES={"phrase":"-","all_tokens":"--"}


def read(folder,name):
    with (folder/(name+".csv")).open(encoding="utf-8",newline="") as f:
        return list(csv.DictReader(f))


def sweep(ax,rows,metric,pools=("phrase","all_tokens"),focus=True):
    for pool in pools:
        selected={r["condition"]:float(r[metric]) for r in rows if r.get("pool",pool)==pool and r["condition"]!="focused"}
        for edge in ("upper","lower"):
            keys=["closed",*(f"{edge}-{m:02}" for m in range(1,24)),"open"]
            ax.plot(range(25),[selected[k] for k in keys],color=COLORS[edge],ls=STYLES[pool],lw=1.7)
    if focus:
        value=next(float(r[metric]) for r in rows if r["condition"]=="focused")
        ax.axhline(value,color=COLORS["focused"],ls=":",lw=1.4)
    ax.set_xticks([0,6,12,18,24])
    ax.set_xlabel("Number of open blocks")
    ax.grid(alpha=.2)


def handles(pooled=True):
    items=[Line2D([],[],color=COLORS[k],label=k.title()+" blocks open") for k in ("upper","lower")]
    if pooled:
        items.extend(Line2D([],[],color="black",ls=v,label=k.replace("_"," ").capitalize()+" pooling") for k,v in STYLES.items())
    return items+[Line2D([],[],color=COLORS["focused"],ls=":",label="Focused comparator")]


def finish(fig,title,filename,out,legend):
    fig.suptitle(title,fontsize=15,y=.99)
    fig.legend(handles=legend,loc="lower center",bbox_to_anchor=(.5,.005),ncol=min(5,len(legend)),frameon=False,fontsize=9)
    fig.tight_layout(rect=(0,.065,1,.955),h_pad=1.4)
    fig.savefig(out/filename,dpi=155,bbox_inches="tight")
    plt.close(fig)


def draw(run,out):
    out.mkdir(parents=True,exist_ok=True)
    folder=run/"summaries"
    rows=read(folder,"conditions")
    binding=read(folder,"binding")
    sense=read(folder,"senses")
    traces=read(folder,"layers")
    refs=[r for r in read(folder,"references") if r["group"]=="0"]
    fig,axes=plt.subplots(2,2,figsize=(10,7))
    for ax,key,title in zip(axes.flat,["outer_max_colors","regroup_min","regroup_median","specific_swap"],
         ["Largest outer-order error (6 assignments)","Closest pair of different assignments",
          "Median distance across assignments","White dog / black cat vs white cat / black dog"]):
        sweep(ax,rows,key)
        ax.set_title(title,fontsize=11)
        ax.set_ylabel("Euclidean distance")
        ax.set_yscale("log")
        values=[float(r[key]) for r in rows]
        ax.set_ylim(.8*min(values),1.25*max(values))
    finish(fig,"Order invariance and color–animal regrouping","structure.png",out,handles())

    fig,axes=plt.subplots(4,2,figsize=(11,12))
    for i,(pair,label) in enumerate([("color","Animal colors"),("roles","Dog / cat roles"),
                                    ("metal","Metal / object (new)"),("rescue","Rescue roles (new)")]):
        for j,ax in enumerate(axes[i]):
            selected=[r for r in binding if r["pair"]==pair and int(r["direction"])==j]
            sweep(ax,selected,"margin")
            ax.axhline(0,color="black",lw=.6)
            ax.set_title(f"{label} · {'original' if j==0 else 'swapped'} source",fontsize=11)
            ax.set_ylabel("Correct − foil cosine")
    finish(fig,"Paraphrase retrieval in both directions","binding.png",out,handles())

    fig,axes=plt.subplots(3,2,figsize=(10,9))
    for i,(word,labels) in enumerate([("jaguar",("car","animal")),("bass",("fish","music")),("palm",("tree","hand"))]):
        for ax,label in zip(axes[i],labels):
            selected=[r for r in sense if r["word"]==word and r["sense"]==label]
            sweep(ax,selected,"min_margin",("phrase",))
            ax.axhline(0,color="black",lw=.6)
            ax.set_ylabel("Worst correct − foil cosine")
            ax.set_title(f"{word} · {label}")
    finish(fig,"Projected target-word sense margin across all six orders","senses.png",out,handles(False))

    fig,axes=plt.subplots(5,2,figsize=(10,15))
    for pair,(key,title) in zip(axes,[("native","Ordinary comma-joined text, original order"),
                   ("order_mean_raw","Raw mean of six ordinary orders"),
                   ("order_mean_unit","Normalized mean of six ordinary orders"),
                   ("centroid_unit","Normalized centroid of singleton embeddings"),("centroid_raw","Raw centroid of singleton embeddings")]):
        for ax,metric in zip(pair,("cos","l2")):
            sweep(ax,refs,key+"_"+metric)
            ax.set_ylabel("Cosine similarity" if metric=="cos" else "Euclidean distance")
            ax.set_title(title,fontsize=10)
    finish(fig,"Reference geometry · white dog / black cat / yellow jaguar","references.png",out,handles())

    fig,axes=plt.subplots(1,2,figsize=(11,4.7))
    target_min={}
    for row in sense:
        if row["word"]=="jaguar":
            name=row["condition"]
            target_min[name]=min(target_min.get(name,1.0),float(row["min_margin"]))
    for row in rows:
        row["jaguar_min"]=target_min[row["condition"]]
    for ax,key,title in zip(axes,("jaguar_min","color_worst_margin"),
                            ("Jaguar · weaker of the two senses","Color paraphrase · weaker direction")):
        sweep(ax,rows,key,("phrase",) if key=="jaguar_min" else ("phrase","all_tokens"))
        ax.axhline(1e-5,color="#555555",lw=.7)
        ax.set_title(title)
        ax.set_ylabel("Worst correct − foil cosine")
        if key=="color_worst_margin":
            ax.set_yscale("symlog",linthresh=1e-4)
        for row in rows:
            if row["pool"]=="phrase" and row["joint"]=="1":
                point=(int(row["m"]),float(row[key]))
                ax.scatter(*point,edgecolor="#3c275c",facecolor="white",zorder=5,s=40)
                ax.annotate(row["condition"],point,xytext=(4,6),textcoords="offset points",fontsize=8)
    finish(fig,"One-pass sense and paraphrase discrimination","tradeoff.png",out,handles())

    fig,axes=plt.subplots(4,3,figsize=(13,10),sharex=True)
    for col,m in enumerate((6,12,18)):
        for i,edge in enumerate(("upper","lower")):
            name=f"{edge}-{m:02}"
            data=[r for r in traces if r["condition"]==name and r["word"]=="jaguar"]
            x=[int(r["layer"]) for r in data]
            axes_pair=axes[2*i:2*i+2,col]
            for ax in axes_pair:
                first,last=(25-m,24) if edge=="upper" else (1,m)
                ax.axvspan(first-.5,last+.5,color="#d7eade",alpha=.8)
                ax.set_xlim(.5,24.5)
                ax.set_xticks([1,6,12,18,24])
                ax.grid(alpha=.2)
            ax,sub=axes_pair
            ax.set_title(f"{edge.title()} {m} open")
            ax.plot(x,[float(r["target_unit_l2"]) for r in data],color="#32355a")
            ax.set_ylabel("Target state L2")
            sub.plot(x,[float(r["margin0"]) for r in data],color="#9a461d")
            sub.plot(x,[float(r["margin1"]) for r in data],color="#116979")
            sub.axhline(0,color="black",lw=.6)
            sub.set_ylabel("Correct − foil cosine")
            sub.set_xlabel("Block output (before final projection)")
    for panel_rows in ((0,2),(1,3)):
        panels=[ax for i in panel_rows for ax in axes[i]]
        lows,highs=zip(*(ax.get_ylim() for ax in panels))
        for ax in panels:
            ax.set_ylim(min(lows),max(highs))
    from matplotlib.patches import Patch
    legend=[Patch(color="#d7eade",label="Open blocks"),Line2D([],[],color="#32355a",label="Between-context L2"),
            Line2D([],[],color="#9a461d",label="Car margin"),Line2D([],[],color="#116979",label="Animal margin")]
    finish(fig,"Jaguar at matching block depths in probes and references","jaguar-layers.png",out,legend)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    draw(args.run_dir,args.output)
