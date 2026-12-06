"""M5 Ubuntu validation experiment: run real processes on the Linux kernel and
measure them through /proc (Lecture 3, 4 and 7). Run with: python3 -m minios probe"""
import csv
import os
import shutil
import subprocess
import sys
import tempfile
import time

NICE_VALUES = [0, 5, 10]
RUNS = 5
CLK_TCK = os.sysconf("SC_CLK_TCK")        # kernel clock ticks per second
COLUMNS = ["run", "group", "nice", "pid", "wall_s", "user_s", "sys_s",
           "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"]

# The two kinds of child program, run with "python3 -c".
CPU_WORK = "x = 0\nfor i in range(6_000_000):\n    x += i * i\n"
IO_WORK = ("import os, sys, time\n"
           "with open(sys.argv[1], 'wb') as f:\n"
           "    for i in range(60):\n"
           "        f.write(b'x' * 4096); f.flush(); os.fsync(f.fileno())\n"
           "        time.sleep(0.01)\n")


def child_command(group, nice, tmpdir, index):
    """taskset -c 0 nice -n N python3 -c WORK. taskset and nice replace themselves
    with the next program (exec), so the PID we get is the Python child itself."""
    cmd = ["taskset", "-c", "0",                     # pin to CPU core 0
           "nice", "-n", str(nice), sys.executable, "-c"]
    if group == "cpu":
        return cmd + [CPU_WORK]
    return cmd + [IO_WORK, os.path.join(tmpdir, f"io_{index}.dat")]


def read_status(pid):
    """voluntary / non-voluntary context switches from /proc/<pid>/status."""
    result = {}
    with open(f"/proc/{pid}/status") as f:
        for line in f:
            name, _, value = line.partition(":")
            if name in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"):
                result[name] = int(value)
    return result


def parse_stat(text):
    """user and system CPU seconds from the text of /proc/<pid>/stat.
    Field 2 (the name) may contain spaces, so split after the last ')'.
    After it, utime and stime are the 12th and 13th fields (fields 14 and 15)."""
    fields = text[text.rfind(")") + 2:].split()
    return {"user_s": int(fields[11]) / CLK_TCK, "sys_s": int(fields[12]) / CLK_TCK}


def save_system_info(path, parent_pid):
    """uname -r, ps and pstree while the children are running."""
    with open(path, "w") as f:
        for title, cmd in [("uname -r", ["uname", "-r"]),
                           ("ps -eo pid,ni,pri,stat,comm", ["ps", "-eo", "pid,ni,pri,stat,comm"]),
                           (f"pstree -p {parent_pid}", ["pstree", "-p", str(parent_pid)])]:
            f.write(f"$ {title}\n")
            try:
                f.write(subprocess.run(cmd, capture_output=True, text=True).stdout)
            except FileNotFoundError:
                f.write(f"({cmd[0]} is not installed)\n")
            f.write("\n")


def run_once(run, system_path=None):
    # Lecture 4 and 7: start 3 CPU-bound and 3 I/O-bound children at the same time,
    # all on core 0, with nice 0, 5 and 10. When a child exits it becomes a zombie:
    # waitid(..., WNOWAIT) tells us it has finished WITHOUT reaping it, so
    # /proc/<pid> still exists and we can read its final counters. Then we reap it.
    rows, children = [], {}
    with tempfile.TemporaryDirectory() as tmpdir:
        start = time.perf_counter()
        for group in ("cpu", "io"):
            for index, nice in enumerate(NICE_VALUES):
                proc = subprocess.Popen(child_command(group, nice, tmpdir, index))
                children[proc.pid] = (proc, group, nice)
        if system_path:
            time.sleep(0.2)                           # let the children start
            save_system_info(system_path, os.getpid())
        while children:
            for pid in list(children):
                info = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                if info is None or info.si_pid == 0:  # still running
                    continue
                wall = time.perf_counter() - start
                proc, group, nice = children.pop(pid)
                status = read_status(pid)
                with open(f"/proc/{pid}/stat") as f:
                    cpu = parse_stat(f.read())
                proc.wait()                           # now reap the zombie
                rows.append({"run": run, "group": group, "nice": nice, "pid": pid,
                             "wall_s": round(wall, 3), "user_s": cpu["user_s"],
                             "sys_s": cpu["sys_s"], **status})
            time.sleep(0.005)
    return rows


def summarize(rows):
    """Mean of every measurement per (group, nice) over all runs."""
    print(f"{'GROUP':<6}{'NICE':>5}{'WALL_S':>9}{'USER_S':>9}{'SYS_S':>8}"
          f"{'VOLUNTARY':>11}{'NONVOLUNTARY':>14}")
    for group in ("cpu", "io"):
        for nice in NICE_VALUES:
            part = [r for r in rows if r["group"] == group and r["nice"] == nice]
            n = len(part)
            mean = lambda key: sum(r[key] for r in part) / n
            print(f"{group:<6}{nice:>5}{mean('wall_s'):>9.3f}{mean('user_s'):>9.2f}"
                  f"{mean('sys_s'):>8.2f}{mean('voluntary_ctxt_switches'):>11.1f}"
                  f"{mean('nonvoluntary_ctxt_switches'):>14.1f}")


def main(runs=RUNS, out_dir="results"):
    # Lecture 3: Linux process inspection, CPU affinity and kernel statistics.
    # Refuse to run if the experiment cannot be done properly (no /proc, or no
    # way to pin to core 0), so an invalid experiment is never reported.
    if not os.path.isdir("/proc/self"):
        print("ERR 9: /proc is not available; the probe must run on Linux")
        return []
    if not shutil.which("taskset"):
        print("ERR 9: taskset is required for CPU affinity (sudo apt install util-linux)")
        return []
    try:
        subprocess.run(["taskset", "-c", "0", "true"], check=True, capture_output=True)
    except subprocess.CalledProcessError:
        print("ERR 9: CPU core 0 is not available for affinity")
        return []
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    for run in range(1, runs + 1):
        print(f"run {run}/{runs} ...", flush=True)
        system_path = os.path.join(out_dir, "system.txt") if run == 1 else None
        rows += run_once(run, system_path)
    csv_path = os.path.join(out_dir, "probe.csv")
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: (r["run"], r["group"], r["nice"])))
    print(f"Wrote {len(rows)} rows to {csv_path} and {os.path.join(out_dir, 'system.txt')}")
    summarize(rows)
    return rows
