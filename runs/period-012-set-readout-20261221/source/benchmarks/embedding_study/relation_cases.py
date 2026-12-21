"""Controlled long-range bindings. Encoders receive only the lists, never a label or pair ID."""
from collections import Counter
from pathlib import Path

from path_metrics import read


def specifications(root):
    old = read(root/"datasets/path-sets/v1/binding.json")["paths"]
    extra = read(root/"datasets/path-sets/binding-v2/aliases.json")
    for split, samples in (("original",old),("english",extra["english"]),("japanese",extra["japanese"])):
        for i, (a,b,x,y,c,d,u,v,topic) in enumerate(samples):
            for depth in extra["depths"]:
                bridge = extra["bridge"][:depth]
                for layout in ("only","separate","crowded"):
                    noise = []
                    if layout != "only":
                        parent = "other" if layout=="separate" else "files"
                        noise = [(parent,f"zone{j%10:02}",f"note{j:02}.txt") for j in range(98)]
                    variants = {}
                    for name, (p,q,f,g) in zip("ABPQ",[(a,b,x,y),(a,b,y,x),(c,d,u,v),(c,d,v,u)],strict=True):
                        paths = [("files",p,*bridge,f+".txt"),("files",q,*bridge,g+".txt"),*noise]
                        if len(set(paths))!=len(paths):
                            raise ValueError("Conflicting distractor")
                        variants[name] = paths
                    yield {"split":split,"pair":i,"domain":topic,"depth":depth,"layout":layout}, variants


def full_name(row):
    return "/" + "/".join(row)


def stem(name):
    return name.rsplit(".",1)[0]


def texts(rows):
    ordered = list(dict.fromkeys(rows))
    full = [full_name(x) for x in ordered]
    components = [part for x in ordered for part in (*x[:-1],stem(x[-1]))]
    return list(dict.fromkeys(full+components))


def inventory(root):
    names = {}
    for meta, variants in specifications(root):
        for name, rows in variants.items():
            names.update(dict.fromkeys(texts(rows)))
    return list(names)


def ngrams(paths,k):
    return Counter(row[i:i+k] for row in paths for i in range(len(row)-k+1))


def audit_grams(variants,d):
    for first,second in (("A","B"),("P","Q")):
        a,b=variants[first],variants[second]
        if not all(ngrams(a,k)==ngrams(b,k) for k in range(1,d+2)):
            raise ValueError("The short ordered fragments should agree")
        if ngrams(a,d+2)==ngrams(b,d+2):
            raise ValueError("The distinguishing span was lost")
