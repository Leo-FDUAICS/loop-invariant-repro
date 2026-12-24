"""Paired follow-up. Reuse the exact first answer. Give two groups the same
revision request, with or without a witness from the first failed proof.
"""
from generate import (argparse, Path, os, time, json, hashlib, torch, transformers, GenerationConfig,
                      AutoModelForCausalLM, AutoTokenizer, write_new, program, SYSTEM, INSTRUCTION, SEED, PARAMS)
RETRY = """The proposed conjunction did not establish the assertion. Try a different invariant. Review entry conditions, a full loop step and the implication on exit. Consider conditional predicates using 'or' if a bound does not always apply. The verifier uses mathematical integers. Keep any useful predicates. Return only a JSON array of 1 to 8 Python predicate strings."""
def diagnosis(rec):
    stage=rec['fail']
    if stage=='syntax':return "The verifier could not parse this candidate in the required grammar."
    def fmt(v):return ", ".join(f"{k}={val}" for k,val in v.items())
    s=fmt(rec["before"])
    if stage=="entry":return f"The conjunction is false at this permitted initial loop-head state: {s}."
    if stage=="step":return ("The conjunction holds before a possible step but fails after it. Before: "+s+
                             ". After: "+fmt(rec["after"])+". The before-state need not be reachable.")
    assert stage=="exit"
    return ("This loop-exit state satisfies your proposed conjunction but violates the goal: "+s+
            ". It need not be reachable; exclude it while preserving induction.")
def main():
    a=argparse.ArgumentParser()
    a.add_argument('--model',required=True,type=Path)
    a.add_argument('--main',required=True,type=Path)
    a.add_argument('--evaluation',required=True,type=Path)
    a.add_argument('--out',type=Path,required=True)
    args=a.parse_args()
    assert torch.cuda.is_available()
    if torch.cuda.mem_get_info()[0]<19*2**30:raise SystemExit("Choose an idle GPU")
    todo=[]
    for f in sorted((args.evaluation/"proofs").glob("*.json")):
        r=json.loads(f.read_text())
        if not r['prefix'][0]['pool']:todo.append(r)
    assert todo
    args.out.mkdir(parents=True,exist_ok=False)
    modes=['review','feedback']
    for arm in modes: (args.out/arm/"raw").mkdir(parents=True)
    t0=time.monotonic()
    tok=AutoTokenizer.from_pretrained(str(args.model),local_files_only=True,trust_remote_code=False)
    model=AutoModelForCausalLM.from_pretrained(str(args.model),dtype=torch.bfloat16,device_map={"":0},
                    local_files_only=True,trust_remote_code=False,attn_implementation="sdpa").eval()
    eos=model.generation_config.eos_token_id
    parameter={**PARAMS,"num_return_sequences":4}
    config=GenerationConfig(**parameter,pad_token_id=tok.pad_token_id,eos_token_id=eos)
    ends={eos} if isinstance(eos,int) else set(eos)
    write_new(args.out/'generation.json',dict(ids=[r["id"] for r in todo],model=args.model.name,torch=torch.__version__,
          gpu=torch.cuda.get_device_name(0),transformers=transformers.__version__,base_seed=SEED+1000,
          params=parameter,thinking=False,request=RETRY,sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
    with torch.inference_mode():
        for r in todo:
            i=r['id']
            orig=json.loads((args.main/'raw'/f'{i:03}.json').read_text())
            first=orig['samples'][0]
            msg=diagnosis(r['raw'][0])
            code,names=program(i)
            assert hashlib.sha256(code.encode()).hexdigest()==orig['code_sha256']
            seed=SEED+1000+i
            for mode in modes:
                start=time.monotonic()
                ask=RETRY if mode=="review" else msg+"\n"+RETRY
                chat=[dict(role="system",content=SYSTEM),
                      dict(role="user",content=INSTRUCTION.format(code=code.strip(),names=", ".join(names))),
                      dict(role="assistant",content=first['text']),dict(role="user",content=ask)]
                prompt=tok.apply_chat_template(chat,tokenize=False,add_generation_prompt=True,enable_thinking=False)
                batch=tok(prompt,return_tensors="pt",add_special_tokens=False).to("cuda:0")
                n=batch["input_ids"].shape[1]
                torch.manual_seed(seed)
                seqs=model.generate(**batch,generation_config=config)[:,n:].tolist()
                samples=[first]
                for seq in seqs:
                    j=next((k for k,token in enumerate(seq) if token in ends),len(seq))
                    samples.append(dict(text=tok.decode(seq[:j],skip_special_tokens=True),
                                  tokens=j,end='eos' if j<len(seq) else 'length',ids=seq[:j+1]))
                write_new(args.out/mode/'raw'/f"{i:03}.json",dict(id=i,arm=mode,seed=seed,
                          code_sha256=orig["code_sha256"],prompt=prompt,input_tokens=n,
                          first_sample_reused=True,elapsed_seconds=round(time.monotonic()-start,5),samples=samples))
            print(i,r['raw'][0]['fail'],round(time.monotonic()-t0,2),flush=True)
    elapsed=time.monotonic()-t0
    write_new(args.out/'generation_end.json',dict(elapsed_seconds=round(elapsed,5),cases=len(todo),
              new_samples=len(todo)*8,max_cuda_allocated_bytes=torch.cuda.max_memory_allocated()))
    print(len(todo),round(elapsed,2))
if __name__=="__main__":main()
