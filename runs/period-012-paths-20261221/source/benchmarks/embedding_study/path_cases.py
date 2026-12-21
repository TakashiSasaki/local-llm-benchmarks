"""Deterministic sets of ordered components. No host directory traversal at measurement time."""
from collections import Counter
import itertools
import json
from pathlib import Path
import random


def render(parts, kind="path"):
    if not parts or any(not isinstance(s, str) or not s.strip() for s in parts):
        raise ValueError("A sequence requires non-empty components")
    if kind == "path":
        if any("/" in s or s in (".", "..") for s in parts):
            raise ValueError("Use canonical POSIX path components")
        return "/" + "/".join(parts)
    if kind == "words":
        return " ".join(parts)
    raise ValueError(kind)


def clean(rows):
    if not rows or isinstance(rows, (str, bytes)) or any(isinstance(x, str) for x in rows):
        raise ValueError("Supply a nonempty collection of lists")
    return list(dict.fromkeys(tuple(x) for x in rows))


def rotate_files(paths, count):
    result = list(paths)
    for i in range(count):
        result[i] = (*paths[i][:-1], paths[(i+1) % count][-1])
    if len(clean(result)) != len(paths):
        raise ValueError("An edit produced an unintended duplicate")
    return result


def structural_variants(paths, rng):
    n = len(paths)
    variants = {"base": paths, "reverse": paths[::-1]}
    for rep in range(3 if n < 100 else 6):
        variants[f"shuffle{rep}"] = rng.sample(paths, n)
    variants["duplicate"] = paths + [paths[0]]
    for label, count in (("pair",2), ("fifth",max(2,n//5)), ("rotate",n)):
        variants[label] = rotate_files(paths,count)
    variants["inside"] = [(a,c,b,*tail) for a,b,c,*tail in paths]
    variants["rename"] = [(*paths[0][:-1],"transmission.txt"), *paths[1:]]
    variants["remove"] = paths[1:]
    return variants


def load_fixtures(folder):
    def read(name):
        return json.loads((Path(folder)/(name+".json")).read_text(encoding="utf-8"))
    return read("topics"), read("senses")["words"], read("binding"), read("package")["paths"]


def base_paths(table):
    return [("data",table["colors"][k],table["folders"][k],topic[1][j]+".txt")
            for j in range(10) for k,topic in enumerate(table["topics"])]


def build_index(folder, config):
    table, words, pairs, package = load_fixtures(folder)
    rng = random.Random(config["seed"])
    cases, elements, lookup = [], [], {}
    def add(suite, case, size, variant, rows, kind="path", target=None, panel=False):
        ids = []
        for row in rows:
            key = (kind,tuple(row))
            if key not in lookup:
                lookup[key] = len(elements)
                elements.append({"kind":kind,"parts":list(row),"text":render(row,kind)})
            ids.append(lookup[key])
        if len(set(ids)) != len(ids) - int(variant=="duplicate"):
            raise ValueError((case,variant,"unexpected duplicate"))
        cases.append({"suite":suite, "case":case, "n":size, "variant":variant,
                      "ids":ids, "target":target, "panel":panel})
    base = base_paths(table)
    for n in config["sizes"]:
        for k in range(3):
            group = list(base[:n])
            if k:
                stems = rng.sample([row[-1] for row in group],n)
                group = [(*path[:-1],leaf) for path,leaf in zip(group,stems,strict=True)]
            for label, rows in structural_variants(group,rng).items():
                add("tree",f"tree{k}",n,label,rows,panel=(n==10 and k==0 and label in ("base","reverse","pair","rotate","inside")))
    real = list(map(tuple,package))
    for label, rows in structural_variants(real,rng).items():
        add("tree","package",len(real),label,rows)
    # Disjoint roots keep unrelated files outside red and blue parent groups.
    noise = [("other",table["colors"][i%10],f"note{i}.txt") for i in range(100)]
    for word, sides in words.items():
        for scope in ("global","crossed"):
            for n in ((5,100) if scope=="global" else (10,100)):
                for i in range(2):
                    group = [("data","red",word+".txt")]
                    group += [("data","red",stem+".txt") for stem in sides[i][1]]
                    if scope=="crossed":
                        group += [("data","blue","sample.txt")]
                        group += [("data","blue",stem+".txt") for stem in sides[1-i][1]]
                    group.extend(noise[:n-len(group)])
                    add(scope,word,n,str(i),group,target=word,
                        panel=(word in ("jaguar","bass","palm") and n<100))
    for i,example in enumerate(pairs["paths"]):
        a,b,x,y,c,d,u,v,topic=example
        for n in (2,10,100):
            for label,(p,q,f,g) in zip(("A","B","P","Q"),
                                       [(a,b,x,y),(a,b,y,x),(c,d,u,v),(c,d,v,u)],strict=True):
                rows=[(topic,p,f+".txt"),(topic,q,g+".txt"),*noise[:n-2]]
                add("binding",f"paths{i:02}",n,label,rows,panel=(i<3 and n==10))
    # These are actual lists of words, with the roles expressed in the opposite voice in the query.
    for i,(a,b,c,d,verb,participle) in enumerate(pairs["roles"]):
        for n in (2,10,100):
            for label,text in (("A",f"the {a} {verb} the {b}"),("B",f"the {b} {verb} the {a}"),
                               ("P",f"the {d} was {participle} by the {c}"),("Q",f"the {c} was {participle} by the {d}")):
                rows=[text.split(),["a","gate","is","open"]]
                rows += [["the","record","number",str(j),"is","ready"] for j in range(n-2)]
                add("roles",f"roles{i:02}",n,label,rows,kind="words",panel=(i<3 and n==10))
    for topic,stems,description in table["topics"]:
        for n in (10,100):
            group=[("data","red",stem+".txt") for stem in stems]
            add("theme",topic,n,"base",group+noise[:n-len(group)])
    assert len({(c["suite"],c["case"],c["n"],c["variant"]) for c in cases}) == len(cases)
    return {"elements":elements, "cases":cases, "topics":table["topics"], "words":words}


def inventory(paths):
    return Counter(itertools.chain.from_iterable(paths))
