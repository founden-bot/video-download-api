"""What the server's image gives on a small host: python tests/hosted.py <processors> <memory>, with SUPRSONIC_API_KEY in the environment or not.

Starts the image with a host's limits, asks for the sixteen public videos one after another, as an app would, and says what came,
how long each took, and the most memory it used.
"""
import json, os, pathlib, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

cpus, memory = sys.argv[1], sys.argv[2]
key = os.environ.get("SUPRSONIC_API_KEY", "")
links = pathlib.Path(__file__).with_name("sixteen.txt").read_text().split()
run = lambda *a: subprocess.run(a, capture_output=True, text=True)

run("docker", "rm", "-f", "hosted")
started = time.time()
up = run("docker", "run", "-d", "--name", "hosted", "-p", "8000:8000", "--cpus", cpus, "--memory", memory, "--memory-swap", memory,
         "-e", "API_TOKEN=secret", "-e", "SUPRSONIC_API_KEY", "suprsonicai/yt-dlp-api")
if up.returncode:
    sys.exit(up.stderr)
while True:
    try:
        urllib.request.urlopen("http://localhost:8000/health", timeout=5).read()
        break
    except OSError:
        if time.time() - started > 300:
            sys.exit("the server did not start")
        time.sleep(1)
print(f"{cpus} processors, {memory}, {'with a key' if key else 'no key'}: ready after {time.time() - started:.0f} s", flush=True)

got = {"YouTube": [], "Other sites": []}
for link in links:
    kind = "YouTube" if "youtube.com" in link else "Other sites"
    ask = urllib.request.Request("http://localhost:8000/download?" + urllib.parse.urlencode({"url": link, "quality": "1080"}),
                                 headers={"Authorization": "Bearer secret"})
    t, size, first, why = time.time(), 0, None, ""
    try:
        with urllib.request.urlopen(ask, timeout=900) as answer:
            first = time.time() - t
            while piece := answer.read(1 << 20):
                size += len(piece)
    except urllib.error.HTTPError as e:
        why = f"{e.code} {e.read(300).decode(errors='replace')}"
    except OSError as e:
        why = f"{type(e).__name__} {e}"
    got[kind].append(size > 0 and not why)
    print(f"{'arrived' if got[kind][-1] else 'refused'} {link} {size / 1e6:.1f} MB, {time.time() - t:.0f} s {why[:200]}", flush=True)

peak = run("docker", "exec", "hosted", "cat", "/sys/fs/cgroup/memory.peak").stdout.strip()
events = run("docker", "exec", "hosted", "cat", "/sys/fs/cgroup/memory.events").stdout.split()
state = json.loads(run("docker", "inspect", "hosted").stdout)[0]["State"]
lines = [f"| {cpus} processors, {memory}, {'with a key' if key else 'no key'} | |", "|---|---|"]
lines += [f"| {kind} | {sum(x)} of {len(x)} |" for kind, x in got.items()]
lines += [f"| Most memory | {int(peak) / 1e6:.0f} MB |" if peak.isdigit() else f"| Server | {state['Status']}, out of memory: {state['OOMKilled']} |",
          f"| Stopped for memory | {events[events.index('oom_kill') + 1] if 'oom_kill' in events else '?'} times |"]
print("\n".join(lines))
if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
    open(summary, "a").write("\n".join(lines) + "\n\n")
run("docker", "rm", "-f", "hosted")
