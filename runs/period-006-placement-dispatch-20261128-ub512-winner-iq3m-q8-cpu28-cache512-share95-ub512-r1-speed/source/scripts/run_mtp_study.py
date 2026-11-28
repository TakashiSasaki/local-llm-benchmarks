"""Owned Windows server for a quantization/MTP cell; immutable child runs."""
import argparse, ctypes, hashlib, importlib.util, json, os, pathlib, re, signal, socket, subprocess, sys, threading, time, urllib.request
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'src'))
from local_llm_benchmarks.study import ROOT,create_run,load,save,sha,snapshot_sources,now
from local_llm_benchmarks import memory_windows as memory
from local_llm_benchmarks.execution_window import require,ExecutionWindowDeferred

def module(name,path):
    s=importlib.util.spec_from_file_location(name,path); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); return m

def capability_conditions(continuation=None,bfcl_continuation=None):
    if continuation and bfcl_continuation:raise ValueError("Choose only one continuation type")
    if continuation:return [("humaneval","on")]
    if bfcl_continuation:return [("bfcl","on"),("humaneval","off"),("humaneval","on")]
    return [(suite,thinking) for suite in ["bfcl","humaneval"] for thinking in ["off","on"]]

def stop_owned_server(server, graceful):
    if server is None:
        return {'method':'not-started'}
    if server.poll() is not None:
        return {'method':'already-exited','return_code':server.returncode}
    result = {'method':'terminate'}
    if graceful:
        try:
            server.send_signal(signal.CTRL_BREAK_EVENT)
            return {'method':'ctrl-break','return_code':server.wait(timeout=30)}
        except (OSError, subprocess.TimeoutExpired) as error:
            result['ctrl_break_error'] = type(error).__name__
    server.terminate()
    result['return_code'] = server.wait(timeout=30)
    return result

def run(a):
    metadata=load(ROOT/a.model_manifest); profile=load(ROOT/a.profile)
    continuation=getattr(a,'continuation_plan',None)
    bfcl_continuation=getattr(a,'bfcl_continuation_plan',None)
    placement=getattr(a,'placement',None)
    quality_only=getattr(a,'quality_only',False)
    if placement and not a.speed_only:
        raise ValueError('Placement workloads require --speed-only')
    if quality_only and (a.speed_only or a.pilot or continuation or bfcl_continuation):
        raise ValueError('A fresh quality-only run is separate from speed and continuation modes')
    capability_conditions(continuation,bfcl_continuation)
    if bfcl_continuation and (a.pilot or a.speed_only or a.mtp!='off'):
        raise ValueError('BFCL continuation requires an MTP OFF capability run')
    if continuation and (a.pilot or a.speed_only or a.mtp!='off'):
        raise ValueError('HumanEval continuation requires an MTP OFF capability run')
    model=pathlib.Path(r'C:\LocalLLM\models')/metadata['filename']; binary=pathlib.Path(profile['runtime_executable'])
    alias='mtp-study-'+re.sub('[^a-z0-9]+','-',metadata['model'].lower()).strip('-')+'-'+metadata['quantization'].lower().replace('_','-')+'-'+a.mtp
    args=list(profile['server_args']); args[args.index('--n-cpu-moe')+1]=str(a.cpu_moe)
    if a.load_mode:args+=['--load-mode',a.load_mode]
    args += ['--spec-type','draft-mtp' if a.mtp=='on' else 'none']
    if a.mtp=='on': args += ['--spec-draft-n-max','3','--spec-draft-p-min','0','--spec-draft-ngl','all','--spec-draft-n-ubatch','128','--spec-draft-type-k','f16','--spec-draft-type-v','f16']
    dispatch = placement == 'dispatch'
    if dispatch:
        if '-lv' in args:
            args[args.index('-lv') + 1] = '5'
        else:
            args.extend(['-lv','5'])
    cache_requested = '--moe-cache-mib' in args and int(args[args.index('--moe-cache-mib')+1]) > 0
    cache_graceful_stop = bool((placement or quality_only) and cache_requested and ctypes.windll.kernel32.GetConsoleCP())
    profile.update(profile_id=alias,model=str(model),model_hash=metadata['sha256'],server_args=args,status='Isolated matched placement quantization/MTP experiment',mtp=a.mtp)
    title=metadata['model']+' '+metadata['quantization']+' MTP '+a.mtp+(' preflight' if a.pilot else ' speed only 64K' if a.speed_only else ' quality 64K' if quality_only else ' 64K')
    parent=create_run(title,'mtp-preflight' if a.pilot else 'mtp-speed-only' if a.speed_only else 'quantization-mtp',config={'model':metadata,'profile':profile,'pilot':a.pilot,'speed_only':a.speed_only,'historical_comparison':'Fresh placement at '+str(a.cpu_moe)+' CPU MoE layers. Prior runs have several placements; compare their recorded CPU count and load-mode. Matched controls are required to attribute paired timing differences.'},run_id=a.id,experiment_type='capacity' if a.pilot else 'benchmark',period=getattr(a,'period',None))
    snapshot_sources(parent); manifest=load(parent/'manifest.json'); manifest.update(status='running',started_at=now()); save(parent/'manifest.json',manifest)
    period=manifest.get('period')
    server=None; mon=None; stop=threading.Event(); guard_hits=[]; children=[]
    try:
        require(parent,a.id,'model-preflight' if a.pilot else 'speed' if a.speed_only else 'model-benchmark')
        assert model.exists() and model.stat().st_size==metadata['bytes'],'Model absent or size differs'
        h=hashlib.sha256()
        with model.open('rb') as f:
            for block in iter(lambda:f.read(8*1024*1024),b''): h.update(block)
        assert h.hexdigest()==metadata['sha256'],'Model hash differs'
        save(parent/'configs/model-file-verification.json',{'filename':model.name,'bytes':model.stat().st_size,'sha256':h.hexdigest(),'verified':True})
        runtime_sha=sha(binary)
        save(parent/'configs/runtime-file-verification.json',{'filename':binary.name,'bytes':binary.stat().st_size,'sha256':runtime_sha,'scope':'Actual server executable before launch; served build/commit and dependent runtime identity are recorded separately'})
        header=module('gguf_inspector',ROOT/'tools/inspect_gguf_header.py').inspect(model,include_template=True)
        save(parent/'configs/gguf-header.json',header)
        with socket.socket() as sock: assert sock.connect_ex(('127.0.0.1',8089))!=0,'Port occupied; existing server will not be replaced'
        save(parent/'configs/baseline-memory.json',memory.snapshot(os.getpid()))
        require(parent,'start owned server','model-preflight' if a.pilot else 'speed' if a.speed_only else 'model-benchmark')
        command=[str(binary),'-m',str(model),'--host','127.0.0.1','--port','8089','--alias',alias]+args
        if continuation or bfcl_continuation:
            plan=load(continuation or bfcl_continuation)
            if bfcl_continuation:
                from local_llm_benchmarks.bfcl_subset import select as select_bfcl
                select_bfcl(load(ROOT/'datasets/bfcl/6ea5797/selected-80.json'),plan)
            from local_llm_benchmarks.study import resolve_run
            original=resolve_run(load(resolve_run(plan['source_run'])/'manifest.json')['config']['parent_run'])
            assert command==load(original/'configs/server-command.json')['args'],'Original server configuration changed'
            assert runtime_sha==load(original/'configs/runtime-file-verification.json')['sha256'],'Original server executable changed'
            assert metadata['sha256']==plan['model_sha256']
            if continuation:assert profile.get('humaneval_grader_policy')==plan['grader_policy']
            save(parent/'configs'/('continuation-plan.json' if continuation else 'bfcl-continuation-plan.json'),plan)
        save(parent/'configs/server-command.json',{'args':command})
        started=time.monotonic()
        launch_flags = subprocess.CREATE_NEW_PROCESS_GROUP if cache_graceful_stop else subprocess.CREATE_NO_WINDOW
        env = None
        if dispatch:
            diagnostic = {'GGML_SCHED_DEBUG':'2'}
            if cache_requested:
                diagnostic['LLAMA_MOE_CACHE_TRACE'] = str(parent/'logs/moe-routing.trace')
            save(parent/'configs/diagnostic-environment.json',diagnostic)
            env = dict(os.environ,**diagnostic)
        with (parent/'logs/llama-server.log').open('wb') as log: server=subprocess.Popen(command,cwd=binary.parent,stdout=log,stderr=subprocess.STDOUT,creationflags=launch_flags,env=env)
        mon=memory.Monitor(server.pid,parent/'logs/memory.jsonl',detailed=profile.get('detailed_memory',False)).start()
        def guard():
            low=0; high_gpu=0
            while not stop.wait(3):
                minimum=profile.get('minimum_available_ram_bytes',1024**3)
                snap=memory.snapshot(server.pid); low=low+1 if snap['available_ram_bytes']<minimum else 0
                gpu=snap['gpu_used_mib']; ceiling=profile.get('maximum_gpu_used_mib')
                high_gpu=high_gpu+1 if profile.get('continuous_gpu_guard') and ceiling is not None and gpu is not None and gpu>ceiling else 0
                if low>=3: guard_hits.append({'at':now(),'reason':'Physical available RAM under configured reserve for three samples','minimum_available_ram_bytes':minimum}); server.terminate(); return
                if high_gpu>=3: guard_hits.append({'at':now(),'reason':'Dedicated GPU usage above configured ceiling for three samples','maximum_gpu_used_mib':ceiling}); server.terminate(); return
        threading.Thread(target=guard,daemon=True).start()
        def api(route,payload=None,timeout=15):
            req=urllib.request.Request('http://127.0.0.1:8089'+route,data=json.dumps(payload).encode() if payload is not None else None,headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(req,timeout=timeout) as f:return json.load(f)
        for _ in range(600):
            if server.poll() is not None: raise RuntimeError('Owned server exited while loading: '+str(server.returncode))
            try:
                if api('/health')['status']=='ok':break
            except OSError: pass
            time.sleep(1)
        else: raise TimeoutError('Server load timeout')
        props=api('/props'); bf=module('bfcl_driver',ROOT/'benchmarks/bfcl.py')
        expected_build=profile.get('runtime_build','b11960')
        assert props['build_info'].startswith(expected_build+'-') and props['model_alias']==alias
        if profile.get('runtime_commit'):
            assert props['build_info']==expected_build+'-'+profile['runtime_commit']
        assert props['default_generation_settings']['n_ctx']==65536 and props['total_slots']==1
        spec=props['default_generation_settings']['params']['speculative.types']
        if 'maximum_gpu_used_mib' in profile:
            admitted=memory.snapshot(server.pid)
            save(parent/'configs/collection-memory.json',admitted)
            assert admitted['available_ram_bytes']>=profile['minimum_available_ram_bytes'],'RAM reserve not met after loading'
            assert admitted['gpu_used_mib'] is not None and admitted['gpu_used_mib']<=profile['maximum_gpu_used_mib'],'GPU reserve not met after loading'
        save(parent/'configs/server-props.json',bf.public_props(props)); save(parent/'configs/server-load.json',{'seconds':time.monotonic()-started,'pid':server.pid,'speculative.types':spec})
        print(json.dumps({'event':'ready','run':parent.name,'load_seconds':round(time.monotonic()-started,2),'speculative.types':spec}),flush=True)
        if not continuation and not bfcl_continuation and not quality_only:
            speed=create_run(title+' fixed length speed','placement64k' if placement else 'fixed-length-speed',config={'parent_run':parent.name,'model':metadata,'profile':profile,**({'stage':placement,'repeat':a.repeat} if placement else {})},run_id=parent.name+'-speed',period=period); children.append(speed.name)
            sm=load(speed/'manifest.json'); snapshot_sources(speed); sm.update(status='running',started_at=now());save(speed/'manifest.json',sm)
            try:
                if placement:
                    summary=module('placement64k',ROOT/'benchmarks/placement64k.py').collect(speed,'http://127.0.0.1:8089',alias,placement,a.repeat)
                else:
                    summary=module('mtp_speed',ROOT/'benchmarks/mtp_speed.py').collect(speed,'http://127.0.0.1:8089',alias,count=128 if a.pilot else 256,repeats=1 if a.pilot else 3)
                if a.mtp=='on': assert summary['draft_tokens']>0,'MTP requested but no draft tokens observed'
                else: assert summary['draft_tokens']==0,'Unexpected draft tokens in MTP OFF control'
                sm.update(status='complete',completed_at=now()); save(speed/'manifest.json',sm)
            except BaseException as e: sm.update(status='failed',error=repr(e));save(speed/'manifest.json',sm);raise
            print(json.dumps({'event':'speed_complete','run':parent.name,**summary}),flush=True)
        if profile.get('tool_smoke'):
            result=module('tool_smoke',ROOT/'benchmarks/tool_smoke.py').collect(parent,api,alias)
            save(parent/'summaries/tool-smoke.json',result)
            assert result['transport_and_mode_checks_passed'],'Tool/mode smoke incomplete; inspect raw responses'
        if not a.pilot and not a.speed_only:
            conditions=capability_conditions(continuation,bfcl_continuation)
            for suite,thinking in conditions:
                require(parent,suite+' thinking '+thinking,'condition')
                child=create_run(title+' '+suite+' thinking '+thinking,suite,config={'parent_run':parent.name,'model':metadata,'profile':profile},run_id=parent.name+'-'+suite+'-'+thinking,period=period); children.append(child.name)
                command=[str(a.benchmark_python),'-B','-X','utf8',str(ROOT/'benchmarks'/(suite+'.py')),'--run',child.name,'--model',alias,'--thinking',thinking]
                command+=profile.get('benchmark_extra_args',[])
                command+=profile.get('benchmark_suite_args',{}).get(suite,[])
                if suite=='humaneval' and profile.get('humaneval_grader_policy'):command+=['--grader-policy',profile['humaneval_grader_policy']]
                if continuation:command+=['--subset-plan',str(parent/'configs/continuation-plan.json')]
                if bfcl_continuation and suite=='bfcl':command+=['--subset-plan',str(parent/'configs/bfcl-continuation-plan.json')]
                print(json.dumps({'event':'condition_start','run':child.name}),flush=True)
                with (parent/'logs'/(suite+'-'+thinking+'.log')).open('w',encoding='utf-8') as log:result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf-8'))
                if result.returncode:
                    if load(child/'manifest.json').get('stop_reason')=='execution_window_deferred':raise ExecutionWindowDeferred('Child condition deferred by finish-by admission: '+child.name)
                    raise RuntimeError('Condition failed: '+child.name)
                print(json.dumps({'event':'condition_complete','run':child.name,**load(child/'summary.json')}),flush=True)
        save(parent/'summary.json',{'outcome':'passed','headline':title,'child_runs':children,'mtp':a.mtp,'quantization':metadata['quantization'],'cpu_moe_layers':a.cpu_moe,'pilot':a.pilot,'summaries':{name:load(ROOT/'runs'/name/'summary.json') for name in children},'scope':'Collection complete; capability scores are recorded separately from throughput.'})
        manifest.update(status='complete',completed_at=now())
    except BaseException as e:
        manifest.update(status='failed',error=repr(e))
        if isinstance(e,ExecutionWindowDeferred):
            manifest.update(stop_reason='execution_window_deferred',model_failure=False)
            save(parent/'summary.json',{'outcome':'deferred','child_runs':children,'scope':'Deadline admission; partial evidence preserved, not a completed model score'})
        raise
    finally:
        stop.set()
        shutdown = stop_owned_server(server,cache_graceful_stop and manifest['status']=='complete' and not guard_hits)
        if mon:save(parent/'summaries/memory.json',mon.stop())
        save(parent/'configs/cleanup.json',{'server_stopped':server is None or server.poll() is not None,'resource_guard':guard_hits,'child_runs':children,'shutdown':shutdown})
        save(parent/'manifest.json',manifest)
    print(json.dumps({'event':'cell_complete','run':parent.name}),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--id',required=True);p.add_argument('--model-manifest',required=True);p.add_argument('--profile',default='configs/qwen38-35b-distill-iq3m-64k.json');p.add_argument('--mtp',choices=['off','on'],required=True);p.add_argument('--cpu-moe',type=int,default=34);p.add_argument('--load-mode',choices=['none','mmap']);p.add_argument('--pilot',action='store_true');p.add_argument('--speed-only',action='store_true');p.add_argument('--quality-only',action='store_true');p.add_argument('--benchmark-python',type=pathlib.Path,default=sys.executable);p.add_argument('--continuation-plan',type=pathlib.Path);p.add_argument('--bfcl-continuation-plan',type=pathlib.Path);p.add_argument('--period');p.add_argument('--placement',choices=['screen','triage','longscreen','capacity','confirmation','dispatch']);p.add_argument('--repeat',type=int,default=0);run(p.parse_args())
