"""Synthetic long-context and long-output diagnostics against an existing llama-server."""
import argparse, ctypes, datetime, hashlib, json, pathlib, random, re, shutil, subprocess, sys, threading, time, urllib.request
ROOT=pathlib.Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:18081'

def save(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.tmp'); tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); tmp.replace(path)

def api(path, data=None, timeout=600):
    body=None if data is None else json.dumps(data,ensure_ascii=False).encode('utf-8')
    req=urllib.request.Request(BASE+path,data=body,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=timeout) as r: return json.load(r)

class MEMORYSTATUS(ctypes.Structure):
    _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),('total_phys',ctypes.c_ulonglong),('avail_phys',ctypes.c_ulonglong),('total_page',ctypes.c_ulonglong),('avail_page',ctypes.c_ulonglong),('total_virtual',ctypes.c_ulonglong),('avail_virtual',ctypes.c_ulonglong),('extended',ctypes.c_ulonglong)]

def ram_mib():
    status=MEMORYSTATUS();status.length=ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)): raise OSError('GlobalMemoryStatusEx failed')
    return round(status.avail_phys/1048576)

def make_document(n):
    rng=random.Random(20261119)
    areas=['青葉','白浜','中央','北川','南丘','緑町','桜台','港南','新川','東森','西原','朝日']
    items=['ケーブル','端末','電池','センサー','部品箱','基板','梱包材','作業手袋','保守用品','表示器','工具','印刷用紙']
    statuses=['受入済','検品待ち','発送済','保管中','再点検','処理完了']
    notes=['数量を台帳と照合した','担当者が外装を確認した','次回便の予定を共有した','保管場所を登録した','受領時刻を記録した','集計表を更新した']
    lines=[]; targets={}; positions=[int(n*x) for x in (.06,.34,.66,.94)]
    for i in range(n):
        region=rng.choice(areas); item=rng.choice(items); qty=rng.randint(101,9876); box=rng.randint(10,99); day=rng.randint(1,28); status=rng.choice(statuses); note=rng.choice(notes)
        ident=f'R{i+1:05d}'
        lines.append(f'記録 {ident}｜拠点: {region}｜品目: {item}｜数量: {qty}個｜保管箱: B{box}｜記録日: 2025年9月{day}日｜状態: {status}。{note}。')
        if i in positions: targets[ident]={'拠点':region,'数量':qty,'保管箱':f'B{box}','record_number':i+1,'record_fraction':round((i+1)/n,4)}
    return lines,targets

def num_tokens(text):return len(api('/tokenize',{'content':text,'add_special':False},120)['tokens'])

def make_retrieval():
    target_tokens=120000;n=1300
    for attempt in range(4):
        lines,targets=make_document(n)
        ids=list(targets)
        task='以下は架空の在庫業務日誌です。各指定IDの「拠点」「数量」「保管箱」を本文から正確に抜き出してください。推測せず、指定IDをキーとし、各値を {"拠点":"...","数量":数値,"保管箱":"..."} とするJSONオブジェクトだけを返してください。\n\n'
        prompt=task+'\n'.join(lines)+'\n\n対象ID: '+', '.join(ids)+'\n回答:'
        count=num_tokens(prompt)
        if 115000<=count<=123000: break
        n=max(100,round(n*target_tokens/count))
    if not 115000<=count<=123000: raise RuntimeError(f'Could not create target token length: n={n} tokens={count}')
    expected={k:{field:v[field] for field in ('拠点','数量','保管箱')} for k,v in targets.items()}
    return prompt,count,n,targets,expected

def sample():
    raw=subprocess.check_output(['nvidia-smi.exe','--query-gpu=memory.used,memory.free,temperature.gpu','--format=csv,noheader,nounits'],text=True,timeout=6,creationflags=subprocess.CREATE_NO_WINDOW).strip().splitlines()[0]
    used,free,temp=(int(x.strip()) for x in raw.split(','))
    return {'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'gpu_used_mib':used,'gpu_free_mib':free,'gpu_temperature_c':temp,'ram_available_mib':ram_mib()}

def monitored_completion(run,name,prompt,max_tokens,thinking=False):
    slots=api('/slots',timeout=5)
    if isinstance(slots,dict):slots=[slots]
    if len(slots)!=1 or slots[0]['is_processing']:raise RuntimeError('Expected one idle slot before test')
    body={'model':'gemma-4-e4b-mtp','messages':[{'role':'user','content':prompt}],'temperature':0,'seed':42,'max_tokens':max_tokens,'cache_prompt':False,'chat_template_kwargs':{'enable_thinking':thinking}}
    save(run/'raw'/f'{name}-request.json',body)
    result={}
    def do_request():
        try: result['response']=api('/v1/chat/completions',body,timeout=600)
        except Exception as ex:result['error']=repr(ex)
    worker=threading.Thread(target=do_request,daemon=True);worker.start();start=time.monotonic();samples=[];abort=None
    with (run/'logs'/f'{name}-resources.jsonl').open('w',encoding='utf-8',buffering=1) as f:
        while worker.is_alive():
            try:
                item=sample();item['elapsed_seconds']=round(time.monotonic()-start,2);samples.append(item);f.write(json.dumps(item)+'\n')
                if item['ram_available_mib']<3072:abort='available RAM below 3072 MiB'
                elif item['gpu_free_mib']<350:abort='free VRAM below 350 MiB'
                elif item['gpu_temperature_c']>=88:abort='GPU temperature reached 88 C'
                elif time.monotonic()-start>600:abort='diagnostic exceeded 600 seconds'
            except Exception as ex:abort='monitor error: '+repr(ex)
            if abort:break
            time.sleep(1)
    stats={'elapsed_seconds':round(time.monotonic()-start,2),'samples':len(samples),'gpu_max_used_mib':max((x['gpu_used_mib'] for x in samples),default=None),'gpu_min_free_mib':min((x['gpu_free_mib'] for x in samples),default=None),'gpu_max_temperature_c':max((x['gpu_temperature_c'] for x in samples),default=None),'ram_min_available_mib':min((x['ram_available_mib'] for x in samples),default=None),'abort':abort}
    save(run/'summaries'/f'{name}-resources.json',stats)
    if abort:raise RuntimeError(f'{abort}; client stops, existing server was not terminated')
    if 'error' in result:raise RuntimeError(result['error'])
    save(run/'raw'/f'{name}-response.json',result['response'])
    return result['response'],stats

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run',required=True);args=parser.parse_args()
    run=ROOT/'runs'/args.run
    sys.path.insert(0,str(ROOT/'src'))
    from local_llm_benchmarks.study import load,save as study_save,now,assert_run_writable,sha
    assert_run_writable(run); manifest=load(run/'manifest.json')
    if manifest['status']!='planned':raise RuntimeError('Only a fresh planned run is accepted')
    manifest.update(status='running',started_at=now(),owner_pid=__import__('os').getpid());study_save(run/'manifest.json',manifest)
    (run/'source'/'benchmarks').mkdir(parents=True,exist_ok=True);shutil.copy2(__file__,run/'source'/'benchmarks'/pathlib.Path(__file__).name)
    source=run/'source'/'benchmarks'/pathlib.Path(__file__).name
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    save(run/'source-manifest.json',{'files':{f'benchmarks/{source.name}':sha(source)},'git_commit':commit,'git_dirty':True})
    try:
        props=api('/props',timeout=5); slots=api('/slots',timeout=5)
        if isinstance(slots,dict):slots=[slots]
        if props['default_generation_settings']['n_ctx']!=131072 or len(slots)!=1 or slots[0]['is_processing'] or not slots[0]['speculative']:
            raise RuntimeError('Server context, slots, speculative state or idleness does not match expected configuration')
        save(run/'configs'/'served-configuration.json',{'model_alias':'gemma-4-e4b-mtp','n_ctx':131072,'slots':1,'speculative':slots[0]['speculative'],'placement_expected':'per_layer_token_embd.weight CPU; remaining target and assistant weights CUDA0','kv':'f16','build':'b11960','model_sha256_previously_recorded':'85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87','assistant_sha256_previously_recorded':'5fe3a6c5ebd2f241d9f27d2529fbf023564a6ac4c3db501fa7837887f37ece77','note':'Existing server, no restart; prior file hashes not rehashed here.'})
        prompt,count,n,targets,expected=make_retrieval()
        save(run/'configs'/'retrieval-fixture.json',{'record_count':n,'prompt_tokens_before_chat_template':count,'random_seed':20261119,'targets_with_approximate_positions':targets,'expected':expected})
        print(f'Retrieval starting: {n} Japanese records, {count} tokens before chat template',flush=True)
        response,res=monitored_completion(run,'retrieval',prompt,512)
        content=response['choices'][0]['message'].get('content') or ''
        try:
            match=re.search(r'\{[\s\S]*\}',content); parsed=json.loads(match.group(0) if match else content)
        except (ValueError,AttributeError):parsed={}
        per_field={}
        for key,fields in expected.items():
            got=parsed.get(key,{}) if isinstance(parsed,dict) else {}
            per_field[key]={field:str(got.get(field,''))==str(value) for field,value in fields.items()}
        correct=sum(sum(fields.values()) for fields in per_field.values())
        retrieval={'case':'retrieval','record_count':n,'expected':expected,'field_results':per_field,'fields_correct':correct,'fields_total':12,'finish_reason':response['choices'][0]['finish_reason'],'usage':response.get('usage'),'timings':response.get('timings'),'resources':res,'response_text':content}
        save(run/'summaries'/'retrieval.json',retrieval)
        print(f'Retrieval: {correct}/12 fields, finish={retrieval["finish_reason"]}',flush=True)
        long_prompt=('日本語で、架空の小さな図書館が資料の整理と利用者対応を改善するための実行計画を書いてください。'
          '読みやすい文章で、導入と以下の8見出しをこの順番で必ず設け、それぞれ具体的に説明してください。'
          '見出し: 1. 現状把握、2. 利用者への聞き取り、3. 資料の分類、4. 検索の改善、5. 職員の役割、6. 段階的な導入、7. 効果の測定、8. 今後の見直し。'
          '箇条書きだけにせず文章を交え、最後に短い結びを付けてください。全体で日本語1800字以上を目標としてください。')
        print('Long Japanese output starting',flush=True)
        response2,res2=monitored_completion(run,'long-output',long_prompt,4096)
        content2=response2['choices'][0]['message'].get('content') or ''
        labels=['現状把握','利用者への聞き取り','資料の分類','検索の改善','職員の役割','段階的な導入','効果の測定','今後の見直し']
        present={x:x in content2 for x in labels};indices=[content2.find(x) for x in labels];ordered=all(i>=0 for i in indices) and indices==sorted(indices)
        output={'case':'long-output','characters':len(content2),'target_characters':1800,'heading_presence':present,'headings_in_order':ordered,'finish_reason':response2['choices'][0]['finish_reason'],'usage':response2.get('usage'),'timings':response2.get('timings'),'resources':res2}
        save(run/'summaries'/'long-output.json',output)
        passed=retrieval['fields_correct']==12 and retrieval['finish_reason']=='stop' and output['characters']>=1800 and output['headings_in_order'] and output['finish_reason']=='stop'
        summary={'outcome':'passed' if passed else 'partial','retrieval':retrieval,'long_output':output,'limits':'Synthetic diagnostic: single request per case, not a general long-context benchmark or independent quality evaluation.'}
        save(run/'summary.json',summary);manifest.update(status='complete',completed_at=now());study_save(run/'manifest.json',manifest)
        print(json.dumps({'outcome':summary['outcome'],'retrieval_correct':correct,'long_output_characters':output['characters'],'long_output_finish':output['finish_reason']},ensure_ascii=False),flush=True)
    except BaseException as ex:
        manifest.update(status='failed',failed_at=now(),error=repr(ex));study_save(run/'manifest.json',manifest)
        print(f'FAILED: {ex!r}',file=sys.stderr,flush=True);raise
if __name__=='__main__':main()

