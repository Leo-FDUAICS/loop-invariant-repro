"""Collect a fixed bank of candidate loop-invariant conjuncts on the GPU.
One independently seeded batch of five completions per Code2Inv program.
The model only sees the C text and the names of in-scope variables.
"""
import argparse, hashlib, json, os, platform, re, time
from pathlib import Path

os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                  HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
import torch
import transformers
from transformers import AutoModelForCausalLM, AutoTokenizer, GenerationConfig

SYSTEM = """You are inferring inductive loop invariants for a single while loop.
All variables are mathematical integers, without overflow. Uninitialized values are arbitrary. A nondeterministic choice can take either branch each time. Treat assume as restricting the input states.
Return ONLY a JSON array with 1 to 8 strings. Each string is one Boolean predicate. Their CONJUNCTION is the proposed loop invariant at the loop head, before the guard is tested.
Use Python expression syntax, integer constants, the listed variables, +, -, multiplication by an integer constant, ==, !=, <=, >=, <, >, and, or, not, and parentheses. No functions, assignment, division, comments or Markdown. Put independent conjuncts into separate strings. Keep an entire disjunction together in one string.
For example, the format for two hypothetical variables a and b might be ["a >= 0", "a + b == 12"]."""
INSTRUCTION = """Find a small set of useful predicates that hold on entry, are preserved together by each iteration, and suffice to prove the assertion after exit. Consider bounds and relationships between variables, including equalities that are preserved by updates. Include the final loop-head state when the guard is false. Do not assume the assertion as a premise.
Allowed variable names: {names}
Program:
{code}
Return the JSON array only."""
PARAMS = dict(do_sample=True, temperature=0.7, top_k=20, top_p=0.8, max_new_tokens=256,
              num_return_sequences=5, repetition_penalty=1.0, use_cache=True)
SEED = 20261217

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def program(i):
    code = Path(f"data/c/{i}.c").read_text()
    spec = Path(f"data/c_smt2/{i}.c.smt").read_text()
    header = spec.split('inv-f', 1)[1].split('SPLIT_HERE', 1)[0]
    names = re.findall(r"\(\s*([A-Za-z_]\w*)\s+Int\s*\)", header)
    assert names and len(names) == len(set(names)), (i, names)
    return code, names

def write_new(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")

def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("--model", type=Path, required=True)
    arg.add_argument("--out", type=Path, required=True)
    arg.add_argument("--cases", default="all", help="all or comma-separated integer IDs")
    arg.add_argument("--seed", type=int, default=SEED)
    args = arg.parse_args()
    ids = list(range(1,134)) if args.cases == "all" else [int(i) for i in args.cases.split(",")]
    assert ids and len(set(ids)) == len(ids) and set(ids) <= set(range(1,134))
    assert args.model.is_dir() and torch.cuda.is_available()
    gpu = torch.cuda.get_device_name(0)
    free = torch.cuda.mem_get_info()[0] / 2**30
    if free < 19:
        raise SystemExit(f"Selected GPU has only {free:.1f} GiB free. Choose an idle GPU.")
    inputs = {i:program(i) for i in ids}
    args.out.mkdir(parents=True, exist_ok=False)
    raw = args.out / "raw"
    raw.mkdir()
    t0 = time.monotonic()
    tok = AutoTokenizer.from_pretrained(str(args.model), local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(str(args.model), dtype=torch.bfloat16,
                  device_map={"": 0}, local_files_only=True, trust_remote_code=False, attn_implementation="sdpa").eval()
    eos = model.generation_config.eos_token_id
    generation = GenerationConfig(**PARAMS, pad_token_id=tok.pad_token_id, eos_token_id=eos)
    meta = dict(model=args.model.name, gpu=gpu, device=os.environ.get("CUDA_VISIBLE_DEVICES"),
                python=platform.python_version(), torch=torch.__version__, transformers=transformers.__version__,
                cuda=torch.version.cuda, dtype="bfloat16", thinking=False, decoding=PARAMS,
                base_seed=args.seed, ids=ids, time=time.strftime("%Y-%m-%dT%H:%M:%S%z"), system=SYSTEM,
                user_template=INSTRUCTION, eos=eos,
                src_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    write_new(args.out / "generation.json", meta)
    print(f"{gpu} / model loaded in {time.monotonic()-t0:.2f}s", flush=True)
    eos_set = {eos} if isinstance(eos,int) else set(eos)
    with torch.inference_mode():
        for i,(code,names) in inputs.items():
            start = time.monotonic()
            msg = [{"role":"system","content":SYSTEM},
                   {"role":"user","content":INSTRUCTION.format(code=code.strip(),names=", ".join(names))}]
            prompt = tok.apply_chat_template(msg, tokenize=False, add_generation_prompt=True,enable_thinking=False)
            batch = tok(prompt, return_tensors="pt",add_special_tokens=False).to("cuda:0")
            n = batch["input_ids"].shape[1]
            torch.manual_seed(args.seed+i)
            sequences = model.generate(**batch, generation_config=generation)[:,n:].tolist()
            samples = []
            for seq in sequences:
                end = next((k for k,token in enumerate(seq) if token in eos_set),len(seq))
                samples.append(dict(text=tok.decode(seq[:end],skip_special_tokens=True),
                                    tokens=end, end="eos" if end < len(seq) else "length",
                                    ids=seq[:end+1]))
            elapsed = time.monotonic()-start
            write_new(raw/f"{i:03}.json",dict(id=i,code_sha256=digest(code), seed=args.seed+i, prompt=prompt,
                     input_tokens=n,elapsed_seconds=round(elapsed,5),samples=samples))
            print(f"{i:03d} / {len(samples)} outputs / {[s['tokens'] for s in samples]} / {elapsed:.2f}s", flush=True)
    end = dict(seconds=round(time.monotonic()-t0,4),case_count=len(ids),
               max_cuda_allocated_bytes=torch.cuda.max_memory_allocated(), time=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    write_new(args.out/"generation_end.json",end)
    print(end)
if __name__ == "__main__":
    main()
