"""Supplementary numeric-with-unit audit for saved synthetic retrieval outputs."""
import argparse,json,pathlib,re

def qty(v):
    if isinstance(v,bool):return None
    if isinstance(v,int):return v
    if isinstance(v,str) and re.fullmatch(r'\s*\d+\s*個?\s*',v):return int(re.search(r'\d+',v).group())
    return None

def audit(data,expected):
    rows={str(x.get('ID','')):x for x in data if isinstance(x,dict)} if isinstance(data,list) else {}
    scores={}
    for key,fields in expected.items():
        got=rows.get(key,{})
        scores[key]={field:(qty(got.get(field))==value if field=='数量' else got.get(field)==value) for field,value in fields.items()}
    return {'normalization':'Accept a JSON integer or a digit-only string with optional 個 and whitespace for 数量. No fuzzy matching for other fields.','ids_present':sum(k in rows for k in expected),'fields':scores,'fields_correct':sum(sum(x.values()) for x in scores.values()),'fields_total':sum(len(x) for x in expected.values()),'fully_correct_records':sum(all(x.values()) for x in scores.values()),'records_total':len(expected)}

def main():
    p=argparse.ArgumentParser();p.add_argument('--run',required=True);p.add_argument('--names',nargs='+',default=['32000','64000']);a=p.parse_args();run=pathlib.Path(a.run);results={}
    for name in a.names:
        response=json.loads((run/'raw'/f'{name}-response.json').read_text(encoding='utf-8'))['choices'][0]['message']['content']
        expected=json.loads((run/'configs'/f'{name}-fixture.json').read_text(encoding='utf-8'))['expected']
        code=re.search(r'```(?:json)?\s*([\s\S]*?)```',response)
        try:data=json.loads(code.group(1) if code else response)
        except json.JSONDecodeError:data=None
        results[name]=audit(data,expected)
    (run/'summaries/supplemental-quantity-audit.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(results,ensure_ascii=False,indent=2))
if __name__=='__main__':main()

