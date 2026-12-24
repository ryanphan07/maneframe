"""Checks a built package zip from start to finish with the real 9B model and the real voice service.

    backend\\venv\\Scripts\\python scripts\\check_package.py <zip> --models <folder> [--clip <file>]

Extracts the zip into a temp folder (with a space and an accent in its name), runs the packaged launcher with a new data
folder there and prints one PASS, WARN or FAIL line per check; exit code 1 when one fails. Stops only processes it started,
removes only that folder, only reads the model files and never prints the text of a commentary line.
"""
import argparse
import collections
import ctypes
import json
import locale
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from ctypes import wintypes

import httpx

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READY_TIMEOUT = 7 * 60
JOB_TIMEOUT = 10 * 60
GONE_TIMEOUT = 15
RUNNING_LINE = re.compile(r"Maneframe is running at (\S+)")

K32 = ctypes.WinDLL("kernel32", use_last_error=True)
K32.OpenProcess.restype = wintypes.HANDLE
K32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
K32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
K32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
K32.CloseHandle.argtypes = [wintypes.HANDLE]


class Failed(Exception):
    """A check did not pass; the message says why."""


class Child:
    """A process the launcher started. The open handle keeps its pid from being reused, so only it is ever stopped."""

    def __init__(self, pid, name):
        self.pid, self.name = pid, name
        self.handle = K32.OpenProcess(0x00100000 | 0x0001, False, pid)  # SYNCHRONIZE | PROCESS_TERMINATE

    def alive(self):
        return bool(self.handle) and K32.WaitForSingleObject(self.handle, 0) == 0x102  # WAIT_TIMEOUT

    def kill(self):
        if self.alive():
            K32.TerminateProcess(self.handle, 1)
            K32.WaitForSingleObject(self.handle, 10000)


def child_processes(pid):
    """{(pid, name)} of the direct children of `pid`."""
    command = f'Get-CimInstance Win32_Process -Filter "ParentProcessId={int(pid)}" | ForEach-Object {{ "$($_.ProcessId) $($_.Name)" }}'
    out = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=60, check=True).stdout
    return {(int(p), name.lower()) for p, name in (line.split(" ", 1) for line in out.splitlines() if line.strip())}


class Check:
    def __init__(self, args, temp):
        self.args, self.temp = args, temp
        self.data = os.path.join(temp, "data")
        self.package = None
        self.launcher = None
        self.output = collections.deque(maxlen=15)
        self.url = self.job_id = self.client = None
        self.children = []
        self.env = dict(os.environ, MANEFRAME_DATA_DIR=self.data, BROWSER=r"C:\Windows\System32\attrib.exe")  # no browser tab

    def prepare(self):
        with zipfile.ZipFile(self.args.zip) as z:
            z.extractall(os.path.join(self.temp, "package"))
        root = os.path.join(self.temp, "package")
        self.package = next(os.path.join(root, d) for d in os.listdir(root) if os.path.isfile(os.path.join(root, d, "launcher.py")))
        with open(os.path.join(self.package, "models.json"), encoding="utf-8") as f:
            entry = next(m for m in json.load(f)["models"] if m["key"] == "9")
        models = os.path.join(self.data, "models")
        os.makedirs(models)
        for part in ("model", "mmproj"):
            name = entry[part]["file"]
            source = os.path.join(self.args.models, name)
            if not os.path.isfile(source):
                raise Failed(f"{source} is missing")
            try:
                os.link(source, os.path.join(models, name))
            except OSError:
                shutil.copy2(source, os.path.join(models, name))

    def start(self):
        self.prepare()
        t0 = time.time()
        self.command = [os.path.join(self.package, "python", "python.exe"), "-u", "launcher.py"]
        self.launcher = subprocess.Popen(
            self.command, cwd=self.package, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding=locale.getpreferredencoding(False), errors="replace")
        found = threading.Event()

        def read():
            for line in self.launcher.stdout:
                self.output.append(line.rstrip())
                match = RUNNING_LINE.search(line)
                if match:
                    self.url = match[1]
                    found.set()

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            self.launcher.stdin.write("9\n")
            self.launcher.stdin.close()
        except OSError:
            pass  # it already exited; reported below
        while not found.wait(1):
            if self.launcher.poll() is not None or time.time() - t0 > READY_TIMEOUT:
                why = "the launcher exited" if self.launcher.poll() is not None else f"not running after {READY_TIMEOUT} s"
                reader.join(5)
                lines = list(self.output)
                try:
                    with open(os.path.join(self.data, "logs", "backend.log"), encoding="utf-8", errors="replace") as f:
                        lines += ["--- backend.log ---"] + f.read().splitlines()[-8:]
                except OSError:
                    pass
                raise Failed(why + "; last lines:\n    " + "\n    ".join(lines))
        self.children = [Child(pid, name) for pid, name in child_processes(self.launcher.pid) if name in ("llama-server.exe", "python.exe")]
        self.client = httpx.Client(base_url=self.url, trust_env=False, timeout=60)
        return "PASS", f"running at {self.url} after {time.time() - t0:.0f} s"

    def web(self):
        page = self.client.get("/")
        styles = self.client.get("/api/styles")
        foreign = self.client.get("/api/styles", headers={"Host": "example.com"})
        got = f"page {page.status_code}, styles {styles.status_code}, foreign Host {foreign.status_code}"
        if page.status_code != 200 or "<html" not in page.text.lower() or styles.status_code != 200 or foreign.status_code != 403:
            raise Failed(got)
        return "PASS", got

    def second_start(self):
        before = child_processes(self.launcher.pid)
        second = subprocess.run(self.command, cwd=self.package, env=self.env, input="", capture_output=True,
                                text=True, errors="replace", timeout=60)
        after = child_processes(self.launcher.pid)
        if second.returncode != 0 or "already running" not in second.stdout:
            raise Failed(f"exit {second.returncode}: {(second.stdout + second.stderr).strip()[-500:]}")
        if before != after or not all(c.alive() for c in self.children):
            raise Failed(f"the first copy's processes changed: {sorted(before)} then {sorted(after)}")
        return "PASS", "second start exited 0 and said it is already running; first copy unchanged"

    def ffmpeg(self, *args):
        folder = os.path.join(self.data, "tools", "ffmpeg")
        exe = os.path.join(folder, next(n for n in os.listdir(folder) if n.lower().endswith(".exe")))
        return subprocess.run([exe, "-hide_banner", "-nostdin", *args], capture_output=True, timeout=300)

    def job(self):
        cut = os.path.join(self.temp, "cut.mp4")
        made = self.ffmpeg("-i", self.args.clip, "-filter_complex",
                           "[0:v]trim=0:10,setpts=PTS-STARTPTS[v];[0:a]atrim=0:4,asetpts=PTS-STARTPTS[a]",
                           "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", cut)
        if made.returncode != 0:
            raise Failed("could not cut the clip: " + made.stderr.decode("utf-8", "replace")[-500:])
        t0 = time.time()
        with open(cut, "rb") as f:
            upload = self.client.post("/api/upload", files={"file": ("cut.mp4", f, "video/mp4")})
        if upload.status_code != 200:
            raise Failed(f"upload answered {upload.status_code}: {upload.text[:300]}")
        job_id = upload.json()["job_id"]
        while True:
            job = self.client.get(f"/api/jobs/{job_id}").json()
            if job["status"] == "completed":
                break
            if job["status"] == "error":
                raise Failed(f"the job failed: {job['message']}")
            if time.time() - t0 > JOB_TIMEOUT:
                raise Failed(f"the job was still {job['status']} after {JOB_TIMEOUT} s")
            time.sleep(2)
        self.job_id = job_id
        result = job["result"]
        spoken = sum(1 for q in result["quips"] if q.get("audio_url"))
        detail = (f"job completed in {time.time() - t0:.0f} s: {len(result['quips'])} lines, {spoken} with audio, "
                  f"{len(result['dropped'])} listed as skipped, audio {'yes' if result['audio_available'] else 'NO'}")
        return ("PASS" if result["audio_available"] else "WARN"), detail

    def export(self):
        if self.job_id is None:
            raise Failed("not run: there is no completed job")
        started = self.client.post(f"/api/jobs/{self.job_id}/export", params={"aspect": "9:16", "captions": "true"}, timeout=600)
        if started.status_code != 200:
            raise Failed(f"export answered {started.status_code}: {started.text[:300]}")
        video = self.client.get(started.json()["url"], timeout=600)
        if video.status_code != 200:
            raise Failed(f"download answered {video.status_code}")
        path = os.path.join(self.temp, "export.mp4")
        with open(path, "wb") as f:
            f.write(video.content)
        match = re.search(r"Duration: (\d+):(\d+):([\d.]+)", self.ffmpeg("-i", path).stderr.decode("utf-8", "replace"))
        length = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3]) if match else 0.0
        decoded = self.ffmpeg("-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "-")
        sound = len(decoded.stdout) / (48000 * 2)
        detail = f"9:16 export with captions: {length:.2f} s long, {sound:.2f} s of sound"
        if abs(length - 10) > 0.3 or sound < 9.5:
            raise Failed(detail)
        return "PASS", detail

    def shutdown(self):
        names = [c.name for c in self.children]
        if not {"llama-server.exe", "python.exe"} <= set(names) or not all(c.alive() for c in self.children):
            raise Failed(f"llama-server and the backend were not both running before the launcher was stopped ({names})")
        t0 = time.time()
        self.launcher.kill()  # this process only, as closing the window would
        while any(c.alive() for c in self.children):
            if time.time() - t0 > GONE_TIMEOUT:
                left = ", ".join(f"{c.name} {c.pid}" for c in self.children if c.alive())
                raise Failed(f"still running {GONE_TIMEOUT} s after the launcher was stopped: {left}")
            time.sleep(0.2)
        return "PASS", f"llama-server and the backend gone {time.time() - t0:.1f} s after the launcher was stopped"

    def cleanup(self):
        if self.client:
            self.client.close()
        if self.launcher and self.launcher.poll() is None:
            if not self.children:  # stopped before it was ready: note what it had started
                try:
                    self.children = [Child(pid, name) for pid, name in child_processes(self.launcher.pid)]
                except (OSError, subprocess.SubprocessError):
                    pass  # the launcher's job object still stops them
            self.launcher.kill()
            self.launcher.wait(30)
        for child in self.children:
            child.kill()
            if child.handle:
                K32.CloseHandle(child.handle)


def run_checks(check):
    """Runs checks 1 to 6, printing a line for each; True when one failed."""
    failed = False
    for number, step in enumerate((check.start, check.web, check.second_start, check.job, check.export, check.shutdown), start=1):
        try:
            status, detail = step()
        except Exception as e:  # every check reports, whatever broke in it
            status, detail, failed = "FAIL", str(e) if isinstance(e, Failed) else f"{type(e).__name__}: {e}", True
        print(f"{status} {number}. {detail}", flush=True)
        if status == "FAIL" and number == 1:
            print("Checks 2 to 6 need a running app and were not run.")
            break
    return failed


def main():
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Check a built Maneframe zip from start to finish.")
    parser.add_argument("zip")
    parser.add_argument("--models", required=True, help="folder that holds the two 9B files")
    parser.add_argument("--clip", default=os.path.join(REPO, "docs", "demo.mp4"))
    args = parser.parse_args()
    args.zip, args.models, args.clip = map(os.path.abspath, (args.zip, args.models, args.clip))
    for path in (args.zip, args.clip):
        if not os.path.isfile(path):
            parser.error(f"{path} does not exist")
    t0 = time.time()
    temp = tempfile.mkdtemp(prefix="maneframe check é ")
    check = Check(args, temp)
    try:
        failed = run_checks(check)
    finally:
        check.cleanup()
        for _ in range(20):  # Windows can hold a stopped process's files for a moment
            shutil.rmtree(temp, ignore_errors=True)
            if not os.path.exists(temp):
                break
            time.sleep(1)
        if os.path.exists(temp):
            print(f"WARN cleanup: could not remove all of {temp}")
    print(f"{'FAILED' if failed else 'OK'} in {time.time() - t0:.0f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
