"""Local driver. Model turns go through pod_proxy.py; every shell command runs in a no-network container.
usage: drive.py <pod> <out.jsonl> <runs> <budget_usd> <task,task|puzzles> model=in,cached,out(USD per 1M) ..."""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import puzzles
import tasks as T

HERE = Path(__file__).parent
pod, out_path, runs, budget, which = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4]), sys.argv[5].split(",")
prices = {a.split("=")[0]: [float(x) for x in a.split("=")[1].split(",")] for a in sys.argv[6:]}
TOOLS = [{"type": "function", "name": "shell", "description": "Run a bash command in /work. 30 s limit; output is truncated.",
          "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"], "additionalProperties": False}, "strict": True}]
MAX_STEPS, SPENT = 40, [0.0]
waiting: dict = {}


async def sh(*cmd, data=None, timeout=60):
    p = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        o, _ = await asyncio.wait_for(p.communicate(data), timeout)
    except TimeoutError:
        p.kill()
        return 124, "driver timeout"
    return p.returncode, o.decode(errors="replace")


async def ask(proxy, model, body, stats):
    if SPENT[0] >= budget:
        raise RuntimeError("budget")
    for attempt in range(3):
        i = f"{time.monotonic_ns()}"
        f = waiting[i] = asyncio.get_running_loop().create_future()
        proxy.stdin.write((json.dumps({"id": i, "model": model, "body": body}) + "\n").encode())
        await proxy.stdin.drain()
        r = await asyncio.wait_for(f, 300)
        if "error" not in r:
            break
        await asyncio.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError(r["error"] + " " + r["detail"])
    u = r["usage"] or {}
    n, c, o = u.get("input_tokens") or 0, (u.get("input_tokens_details") or {}).get("cached_tokens") or 0, u.get("output_tokens") or 0
    a = prices[model]
    cost = ((n - c) * a[0] + c * a[1] + o * a[2]) / 1e6
    SPENT[0] += cost
    for k, v in (("steps", 1), ("in", n), ("cached", c), ("out", o), ("cost", cost)):
        stats[k] = stats.get(k, 0) + v
    return r


def clean(items):
    keep = []
    for x in items:
        x = {k: v for k, v in x.items() if v is not None and k not in ("status",)}
        keep.append(x)
    return keep


async def project(proxy, sem, task, model, run):
    async with sem:
        st, t0, res, end = {}, time.time(), None, "done"
        name = f"meval-{task}-{model.split('/')[-1].replace('.', '')}-{run}-{time.time_ns() % 10**6}"
        await sh("docker", "run", "-d", "--rm", "--name", name, "--network", "none", "--memory", "1g", "--cpus", "1", "--pids-limit", "200", "--cap-drop", "ALL", "model-eval:local", "sleep", "3000")
        try:
            for f, c in (T.library_files() if task == "library" else {}).items():
                await sh("docker", "exec", "-i", name, "sh", "-c", f"cat > /work/{f}", data=c.encode())
            conv = [{"role": "user", "content": T.PROMPT[task]}]
            try:
                for _ in range(MAX_STEPS):
                    r = await ask(proxy, model, {"input": conv, "tools": TOOLS, "max_output_tokens": 30000, "prompt_cache_key": name}, st)
                    conv += clean(r["output"])
                    calls = [x for x in r["output"] if x.get("type") == "function_call"]
                    if not calls:
                        break
                    for x in calls:
                        try:
                            cmd = json.loads(x["arguments"])["command"]
                        except (ValueError, KeyError):
                            cmd = "echo invalid arguments"
                        rc, o = await sh("docker", "exec", "-i", name, "timeout", "30", "bash", "-c", cmd, timeout=45)
                        o = o if len(o) < 8000 else o[:4000] + "\n...[truncated]...\n" + o[-4000:]
                        conv.append({"type": "function_call_output", "call_id": x["call_id"], "output": f"exit {rc}\n{o}"})
                else:
                    end = "step limit"
            except Exception as e:
                end = f"{type(e).__name__}: {e}"[:200]
            await sh("docker", "exec", "-u", "0", name, "mkdir", "-p", "/hidden")
            await sh("docker", "cp", f"{HERE}/.", f"{name}:/hidden/")
            _, o = await sh("docker", "exec", name, "timeout", "200", "python", "/hidden/check.py", task, timeout=220)
            try:
                res = json.loads(o.strip().splitlines()[-1])
            except (ValueError, IndexError):
                res = {"passed": 0, "total": None, "failed": [o[-300:]]}
        finally:
            await sh("docker", "kill", name)
        return {"task": task, "model": model, "run": run, "end": end, "sec": round(time.time() - t0), **st, "result": res}


async def puzzle(proxy, sem, q, model, run):
    async with sem:
        st, end, t0, got = {}, "done", time.time(), None
        try:
            r = await ask(proxy, model, {"input": q["prompt"], "max_output_tokens": 30000}, st)
            text = "".join(p.get("text") or "" for x in r["output"] if x.get("type") == "message" for p in x["content"])
            m = re.findall(r"答案[：:]\D*?([\d,]+)", text)
            got = int(m[-1].replace(",", "")) if m else None
        except Exception as e:
            end = f"{type(e).__name__}: {e}"[:200]
        return {"task": q["id"], "model": model, "run": run, "end": end, "sec": round(time.time() - t0), **st, "result": {"passed": int(got == q["answer"]), "total": 1, "got": got}}


async def main():
    proxy = await asyncio.create_subprocess_exec("kubectl", "--context", "ccsh", "-n", "ai-ccsh", "exec", "-i", pod, "--", "python3", "-c", (HERE / "pod_proxy.py").read_text(),
                                                 stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=2**26)

    async def pump():
        while line := await proxy.stdout.readline():
            if line.startswith(b"{"):
                r = json.loads(line)
                if (f := waiting.pop(r["id"], None)) and not f.done():
                    f.set_result(r)
        for f in waiting.values():
            if not f.done():
                f.set_result({"error": "ProxyClosed", "detail": ""})
    pumping = asyncio.create_task(pump())
    sem = asyncio.Semaphore(8)
    qs = [{"id": i, "prompt": q + puzzles.END, "answer": f()} for i, q, f in puzzles.Q] if "puzzles" in which else []
    jobs = [project(proxy, sem, t, m, n) for n in range(runs) for t in which if t in T.PROMPT for m in prices]
    jobs += [puzzle(proxy, sem, q, m, n) for n in range(runs) for q in qs for m in prices]
    with open(out_path, "a") as out:
        for j in asyncio.as_completed(jobs):
            r = await j
            out.write(json.dumps(r, ensure_ascii=False) + "\n")
            out.flush()
            print(r["task"], r["model"], r["run"], r["end"], f"{r['result']['passed']}/{r['result']['total']}", r.get("steps"), f"${r.get('cost', 0):.3f}", f"{r['sec']}s", flush=True)
    print(f"spent ${SPENT[0]:.2f}")
    proxy.stdin.close()
    await pumping


asyncio.run(main())
