"""Supplemental format-sensitive audit; never changes the original trial."""
import argparse, json, pathlib, re

def audit(retrieval, output, expected):
    code=re.search(r'```(?:json)?\s*([\s\S]*?)```',retrieval)
    try: data=json.loads(code.group(1) if code else retrieval)
    except json.JSONDecodeError: data=None
    keys=list(expected); results={}
    if isinstance(data,list) and len(data)==len(keys):
        for key,got in zip(keys,data):
            if not isinstance(got,dict):got={}
            results[key]={field:str(got.get(field,''))==str(value) for field,value in expected[key].items()}
    correct=sum(sum(fields.values()) for fields in results.values())
    headings=re.findall(r'^#{1,6}\s+\d+\.\s*(.+?)\s*$',output,re.MULTILINE)
    labels=['現状把握','利用者への聞き取り','資料の分類','検索の改善','職員の役割','段階的な導入','効果の測定','今後の見直し']
    return {'positional_array_interpretation_only':True,'retrieval_expected_ids_omitted_in_answer':isinstance(data,list),'retrieval_fields':results,'retrieval_fields_correct':correct,'retrieval_fields_total':sum(len(x) for x in expected.values()),'retrieval_fully_correct_records':sum(all(x.values()) for x in results.values()),'retrieval_total_records':len(expected),'actual_numbered_headings':headings,'headings_exactly_match_requested_order':headings==labels,'note':'Positional array scoring assumes output order corresponds to requested IDs; the model omitted the required ID keys. Headings are assessed on actual Markdown heading lines rather than first mentions within prose. The original strict results remain unchanged.'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args();run=pathlib.Path(a.run)
    retrieval=json.loads((run/'raw/retrieval-response.json').read_text(encoding='utf-8'))['choices'][0]['message']['content']
    output=json.loads((run/'raw/long-output-response.json').read_text(encoding='utf-8'))['choices'][0]['message']['content']
    expected=json.loads((run/'configs/retrieval-fixture.json').read_text(encoding='utf-8'))['expected']
    result=audit(retrieval,output,expected)
    dest=run/'summaries/supplemental-format-audit.json';dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
