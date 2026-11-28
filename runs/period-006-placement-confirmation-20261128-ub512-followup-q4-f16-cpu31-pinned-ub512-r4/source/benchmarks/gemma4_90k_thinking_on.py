"""Fresh thinking-on run with the identical saved 90K prompt and fixture."""
import argparse, hashlib, json, pathlib, re, shutil, subprocess, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'benchmarks'));sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'tools'))
import gemma4_longtext_diagnostic as common
from local_llm_benchmarks.study import load,save,now,sha,assert_run_writable
from audit_gemma4_quantity_units import audit

def main():
    p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args();run=ROOT/'runs'/a.run
    baseline=ROOT/'runs/period-004-gemma4-90k-diverse-longtext-20261119'; assert_run_writable(run);manifest=load(run/'manifest.json')
    if manifest['status']!='planned':raise RuntimeError('Only a fresh planned run is accepted')
    manifest.update(status='running',started_at=now(),owner_pid=__import__('os').getpid());save(run/'manifest.json',manifest)
    sourcefiles={}
    for f in (pathlib.Path(__file__),pathlib.Path(common.__file__),ROOT/'tools/audit_gemma4_quantity_units.py'):
        sub='tools' if f.parent.name=='tools' else 'benchmarks';dest=run/'source'/sub/f.name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,dest);sourcefiles[sub+'/'+f.name]=sha(dest)
    save(run/'source-manifest.json',{'files':sourcefiles,'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'git_dirty':True})
    try:
        original=load(baseline/'raw/90000-request.json');fixture=load(baseline/'configs/90000-fixture.json');expected=fixture['expected'];prompt=original['messages'][0]['content']
        if original['chat_template_kwargs']['enable_thinking'] is not False:raise RuntimeError('Baseline is not thinking off')
        save(run/'configs/fixture.json',fixture)
        off=common.api('/apply-template',{'messages':[{'role':'user','content':'テスト'}],'chat_template_kwargs':{'enable_thinking':False}},timeout=10)['prompt']
        on=common.api('/apply-template',{'messages':[{'role':'user','content':'テスト'}],'chat_template_kwargs':{'enable_thinking':True}},timeout=10)['prompt']
        if on==off:raise RuntimeError('Native template did not distinguish ON and OFF')
        save(run/'configs/comparison.json',{'baseline':'period-004-gemma4-90k-diverse-longtext-20261119','prompt_sha256':hashlib.sha256(prompt.encode('utf-8')).hexdigest(),'same_prompt':True,'thinking_off_max_tokens':original['max_tokens'],'thinking_on_max_tokens':4096,'small_template_on_off_differ':True,'template_on_example':on,'template_off_example':off,'controls':'Same prompt, model, placement, temperature, seed, KV and context. ON changes thinking and output limit; single trial per condition.'})
        print('Thinking ON starting: identical 90K prompt, max 4096 output tokens including reasoning',flush=True)
        response,resources=common.monitored_completion(run,'90000-thinking-on',prompt,4096,thinking=True)
        message=response['choices'][0]['message'];content=message.get('content') or '';reasoning=message.get('reasoning_content') or ''
        code=re.search(r'```(?:json)?\s*([\s\S]*?)```',content)
        try:data=json.loads(code.group(1) if code else content)
        except json.JSONDecodeError:data=None
        scores=audit(data,expected)
        result={'outcome':'passed' if scores['fields_correct']==12 and response['choices'][0]['finish_reason']=='stop' else 'partial','case':'thinking-on-90000','same_prompt_as_baseline':True,'thinking_requested':True,'reasoning_content_characters':len(reasoning),'reasoning_observed':bool(reasoning),'finish_reason':response['choices'][0]['finish_reason'],'usage':response.get('usage'),'timings':response.get('timings'),'resources':resources,'supplemental_quantity_audit':scores,'response_text':content,'limitation':'Single case per condition; ON output budget 4096 vs OFF 512; no general accuracy claim.'}
        save(run/'summary.json',result);manifest.update(status='complete',completed_at=now());save(run/'manifest.json',manifest)
        print(json.dumps({'outcome':result['outcome'],'fields':scores['fields_correct'],'total':scores['fields_total'],'reasoning_chars':len(reasoning),'finish':result['finish_reason']},ensure_ascii=False),flush=True)
    except BaseException as ex:
        manifest.update(status='failed',failed_at=now(),error=repr(ex));save(run/'manifest.json',manifest);print(f'FAILED: {ex!r}',file=sys.stderr,flush=True);raise
if __name__=='__main__':main()
