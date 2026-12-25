#!/usr/bin/env python3
"""Drive the Ampero One MCP server with a local model (LM Studio's OpenAI-compatible API)
and log every tool call, to see where small models go wrong.

Edits are live only: save_preset is never offered, and the starting preset is selected again
after each prompt, which discards the edits.

    python3 tests/llm_eval.py --model qwen/qwen3-14b [--prompt "add a delay"] [--log out.jsonl]
"""
import argparse, json, os, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPTS = [
    "Add a delay to the current preset.",
    "Make the current sound cleaner: less gain.",
    "Turn off the reverb.",
    "Set up a clean funk tone.",
    "Make a tone like the Comfortably Numb solo by Pink Floyd.",
    "Make a heavy metal rhythm tone.",
    "Change the amp to a Marshall-style one.",
    "Добавь хорус и немного ревера.",
]
SYSTEM = ("You control a Hotone Ampero One guitar pedal through tools. Read the current preset "
          "first, use only algorithm names and parameter ranges that the tools return, then make "
          "the changes. Changes are live and not saved. Answer briefly when done.")


class MCP:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, os.path.join(HERE, "mcp_server.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                       "params": params}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())["result"]

    def call(self, name, args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        return bool(r.get("isError")), r["content"][0]["text"]


def chat(base, model, messages, tools):
    body = json.dumps({"model": model, "messages": messages, "tools": tools,
                       "temperature": 0.2}).encode()
    req = urllib.request.Request(base + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["choices"][0]["message"]


def run(prompt, mcp, tools, base, model, max_steps, log):
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
    stats = {"prompt": prompt, "calls": 0, "errors": 0, "steps": 0}
    t0 = time.time()
    for step in range(max_steps):
        msg = chat(base, model, messages, tools)
        stats["steps"] = step + 1
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        calls = msg.get("tool_calls") or []
        if not calls:
            stats["answer"] = (msg.get("content") or "").split("</think>")[-1].strip()
            break
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
                err, text = mcp.call(name, args)
            except json.JSONDecodeError:
                args, err, text = c["function"]["arguments"], True, "invalid JSON arguments"
            stats["calls"] += 1
            stats["errors"] += err
            print(f"   {'✗' if err else '→'} {name} {json.dumps(args, ensure_ascii=False)[:110]}"
                  + (f"\n       {text[:160]}" if err else ""))
            log.write(json.dumps({"prompt": prompt, "tool": name, "args": args, "error": err,
                                  "result": text[:2000]}, ensure_ascii=False) + "\n")
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": text[:6000]})
    else:
        stats["answer"] = "(gave up: step limit)"
    stats["secs"] = round(time.time() - t0, 1)
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen/qwen3-14b")
    ap.add_argument("--base", default="http://localhost:1234")
    ap.add_argument("--prompt", action="append")
    ap.add_argument("--max-steps", type=int, default=15)
    ap.add_argument("--log", default=os.path.join(HERE, "tests", "llm_eval.jsonl"))
    a = ap.parse_args()
    mcp = MCP()
    tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                               "parameters": t["inputSchema"]}}
             for t in mcp.rpc("tools/list", {})["tools"] if t["name"] != "save_preset"]
    start = json.loads(mcp.call("read_current_preset", {})[1])
    home = {"bank": start["bank"], "label": start["label"]}
    print(f"model {a.model}, {len(tools)} tools, home preset {home}")
    results = []
    with open(a.log, "a") as log:
        for prompt in a.prompt or PROMPTS:
            print(f"\n## {prompt}")
            try:
                s = run(prompt, mcp, tools, a.base, a.model, a.max_steps, log)
            except Exception as e:  # keep going with the next prompt
                s = {"prompt": prompt, "answer": f"(harness error: {e})", "calls": 0, "errors": 0,
                     "steps": 0, "secs": 0}
            diff = mcp.call("diff_with_saved", {})[1]
            s["changed"] = "0x" in diff
            print(f"   = {s['calls']} calls, {s['errors']} errors, {s['secs']} s, "
                  f"pedal changed: {s['changed']}\n   answer: {s['answer'][:200]}")
            results.append(s)
            mcp.call("select_preset", home)  # discard the edits
            time.sleep(0.3)
    print("\nprompt | calls | errors | secs | changed")
    for s in results:
        print(f"{s['prompt'][:50]:50} | {s['calls']:5} | {s['errors']:6} | {s['secs']:5} | {s['changed']}")


if __name__ == "__main__":
    main()
