"""Fresh synthetic Japanese retrieval trials at 32K and 64K input tokens."""
import argparse, json, pathlib, re, shutil, subprocess, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'benchmarks'));sys.path.insert(0,str(ROOT/'src'))
import gemma4_longtext_diagnostic as common
from local_llm_benchmarks.study import load,save,now,sha,assert_run_writable

def build(target):
    n=round(target/64.5)
    for attempt in range(4):
        lines,targets=common.make_document(n);ids=list(targets)
        task='以下は架空の在庫業務日誌です。指定された4つのIDについて、本文から拠点、数量、保管箱を正確に抜き出してください。推測しないでください。回答は各要素に "ID", "拠点", "数量", "保管箱" を持つJSON配列のみとしてください。\n\n'
        prompt=task+'\n'.join(lines)+'\n\n対象ID: '+', '.join(ids)+'\n回答:'
        count=common.num_tokens(prompt)
        if abs(count-target)<=1000:break
        n=round(n*target/count)
    if abs(count-target)>1000:raise RuntimeError(f'Could not obtain {target} tokens: {count}')
    expected={k:{field:v[field] for field in ('拠点','数量','保管箱')} for k,v in targets.items()}
    return prompt,count,n,targets,expected

def main():
    p=argparse.ArgumentParser();p.add_argument('--run',required=True);p.add_argument('--targets',type=int,nargs='+',default=[32000,64000]);a=p.parse_args();run=ROOT/'runs'/a.run
    assert_run_writable(run);manifest=load(run/'manifest.json')
    if manifest['status']!='planned':raise RuntimeError('Only a fresh planned run is accepted')
    manifest.update(status='running',started_at=now(),owner_pid=__import__('os').getpid());save(run/'manifest.json',manifest)
    sourcefiles={}
    for f in (pathlib.Path(__file__),pathlib.Path(common.__file__)):
        dest=run/'source'/'benchmarks'/f.name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,dest);sourcefiles['benchmarks/'+f.name]=sha(dest)
    save(run/'source-manifest.json',{'files':sourcefiles,'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'git_dirty':True})
    results=[]
    try:
        props=common.api('/props',timeout=5);slots=common.api('/slots',timeout=5)
        if isinstance(slots,dict):slots=[slots]
        if props['default_generation_settings']['n_ctx']!=131072 or len(slots)!=1 or not slots[0]['speculative']:raise RuntimeError('Unexpected server configuration')
        save(run/'configs'/'served-configuration.json',{'n_ctx':131072,'slots':1,'mtp':True,'model_alias':'gemma-4-e4b-mtp','placement_expected':'per_layer_token_embd.weight CPU; remaining target and assistant weights CUDA0','kv':'f16','build':'b11960','note':'Existing server, previous artifact hashes recorded in companion run; no restart.'})
        for target in a.targets:
            name=str(target);prompt,count,n,targets,expected=build(target)
            save(run/'configs'/f'{name}-fixture.json',{'record_count':n,'prompt_tokens_before_chat_template':count,'targets_with_approximate_positions':targets,'expected':expected})
            print(f'{name} starting: {n} records, {count} tokens before chat template',flush=True)
            response,resources=common.monitored_completion(run,name,prompt,512)
            content=response['choices'][0]['message'].get('content') or ''
            code=re.search(r'```(?:json)?\s*([\s\S]*?)```',content)
            try: data=json.loads(code.group(1) if code else content)
            except json.JSONDecodeError:data=None
            by_id={str(row.get('ID','')):row for row in data if isinstance(row,dict)} if isinstance(data,list) else {}
            scores={key:{field:str(by_id.get(key,{}).get(field,''))==str(value) for field,value in fields.items()} for key,fields in expected.items()}
            correct=sum(sum(fields.values()) for fields in scores.values());ids_present=sum(k in by_id for k in expected)
            result={'target_tokens':target,'record_count':n,'fields_correct':correct,'fields_total':12,'ids_present':ids_present,'ids_total':4,'field_results':scores,'finish_reason':response['choices'][0]['finish_reason'],'usage':response.get('usage'),'timings':response.get('timings'),'resources':resources,'response_text':content}
            save(run/'summaries'/f'{name}.json',result);results.append(result)
            print(f'{name}: {correct}/12 fields, {ids_present}/4 IDs',flush=True)
        outcome='passed' if all(x['fields_correct']==12 and x['ids_present']==4 and x['finish_reason']=='stop' for x in results) else 'partial'
        save(run/'summary.json',{'outcome':outcome,'cases':results,'limits':'One fresh request per length, synthetic Japanese records; prompt format differs from companion 120K test, so differences cannot be attributed solely to context length.'})
        manifest.update(status='complete',completed_at=now());save(run/'manifest.json',manifest)
        print(f'Finished: {outcome}',flush=True)
    except BaseException as ex:
        manifest.update(status='failed',failed_at=now(),error=repr(ex));save(run/'manifest.json',manifest);print(f'FAILED: {ex!r}',file=sys.stderr,flush=True);raise
if __name__=='__main__':main()

