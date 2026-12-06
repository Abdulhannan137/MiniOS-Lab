# MiniOS Lab

CS 225 Operating Systems semester project. MiniOS is a command-line simulator of
the core operating-system subsystems (processes, CPU scheduling, synchronization,
deadlock avoidance and memory management), plus an experiment on the real Linux
kernel and a benchmark that compares scheduling policies.

Author: Abdul Hannan (242865), BS Data Science.

## Requirements

- Ubuntu with Python 3.10 or later (developed on Ubuntu 26.04.1, Python 3.14.4)
- `git`, `taskset` (util-linux) and `pstree` (psmisc)
- `pytest` for the tests
- `pandas` and `matplotlib`, used only by `analysis.py`

```
sudo apt install git python3-pytest python3-pandas python3-matplotlib psmisc
```

## How to run

```
python3 -m minios                       # interactive shell, prompt "minios> "
python3 -m minios --script file.txt     # run commands from a file, then exit
python3 -m minios --seed 7              # seed for reproducible runs
python3 -m minios probe                 # M5 Linux experiment
python3 analysis.py                     # M6 plots from results/bench.csv
python3 -m pytest -q                    # all 83 tests
```

In script mode every command is echoed after the prompt; empty lines and lines
starting with `#` are skipped, and `exit` stops the script.

## Commands

| Command | Module | What it does |
|---|---|---|
| `help` | M0 | list all commands |
| `load <file>` | M0 | load a CSV workload (`pid,name,arrival,burst,priority`) |
| `ps` | M0 | show the process table (all PCB fields) |
| `spawn <name> <arrival> <burst> <priority>` | M0 | create a process with the next free PID |
| `kill <pid>` | M0 | set a process to TERMINATED (it is then left out of scheduling) |
| `reset` | M0 | clear the process table |
| `exit` | M0 | leave MiniOS |
| `sched <fcfs\|sjf\|srtf\|rr\|priority> [quantum]` | M1 | run a scheduler, print Gantt chart and metrics |
| `sync race [threads]` | M2 | shared counter, 1,000,000 increments per thread, without and with a lock |
| `sync bounded-buffer [threads] [seconds]` | M2 | producers/consumers, buffer of 5, mutex + 2 semaphores |
| `sync philosophers [count] [seconds]` | M2 | dining philosophers without deadlock |
| `bankers <file>` | M3 | load Available/Allocation/Max, print Need and `SAFE: ...` or `UNSAFE` |
| `request <pid> <r1 r2 ...>` | M3 | resource-request algorithm: `GRANTED` or `DENIED (reason)` |
| `mem init <KB>` | M4 | create a contiguous memory |
| `malloc <pid> <KB> <first\|best\|worst>` | M4 | allocate a block |
| `free <pid>` | M4 | release a block (neighbouring holes are merged) |
| `mem` | M4 | memory map, total external fragmentation and largest hole |
| `pagesize <bytes>` | M4 | set the page size |
| `pagetable <pid> <f0 f1 ...>` | M4 | define a page table |
| `translate <pid> <logical>` | M4 | `PAGE= OFFSET= FRAME= PHYSICAL=` or `INVALID: page beyond page table` |
| `bench` | M6 | 3 workloads x 10 seeds x all algorithms, writes `results/bench.csv` |

Example session:

```
minios> load workloads/sample.csv
minios> sched rr 4
GANTT: [0-P1-4] [4-P2-7] [7-P3-11] [11-P4-15] [15-P1-16] [16-P3-20] [20-P4-22]
...
AVG_WT=9.25 AVG_TAT=14.75 AVG_RT=4.00 CPU_UTIL=100.00% THROUGHPUT=0.18 SWITCHES=6
minios> bankers workloads/bankers.txt
minios> request 1 1 0 2
GRANTED
minios> pagesize 4096
minios> pagetable 1 5 2 7 1
minios> translate 1 9000
PAGE=2 OFFSET=808 FRAME=7 PHYSICAL=29480
```

## Error codes

Every bad command or argument prints `ERR <code>: <message>` and returns to the
prompt; the shell never crashes.

| Code | Meaning |
|---|---|
| 1 | unknown command |
| 2 | wrong number of arguments |
| 3 | bad argument value (not an integer, negative, unknown algorithm or strategy) |
| 4 | file not found |
| 5 | bad file format |
| 6 | duplicate pid / process already has a memory block |
| 7 | no such process |
| 8 | nothing loaded yet / commands in the wrong order |
| 9 | module error (allocation failed, probe cannot run) |
| 99 | unexpected internal error (caught so the shell keeps running) |

## Design decisions

- Scheduler: tick-driven integer simulation on copies of the PCBs, so the process
  table never changes. Ties go to earlier arrival, then lower PID. In RR a process
  arriving on the tick a quantum ends joins the queue before the pre-empted one.
- `sched rr` without a quantum uses quantum 4.
- SWITCHES counts moves from one process to a different process; idle gaps are
  skipped (P1 -> IDLE -> P2 counts 1). CPU_UTIL = busy ticks / total ticks from 0.
- Banker's processes are named P0, P1, ... in file order, as in the textbook;
  `request` accepts `1` or `P1`. Any valid safe sequence is printed.
- Memory PIDs are independent labels (not tied to the process table), so the
  memory lab can be demonstrated on its own. `mem init` starts a new memory.
- M2 uses real `threading` threads, locks and semaphores. `time.sleep` appears only
  in the synchronization lab and the probe, never in the scheduler.

## Files

```
minios/      __main__.py shell.py pcb.py scheduler.py sync_lab.py banker.py
             memory.py probe.py bench.py
analysis.py  plots and summary from results/bench.csv
tests/       83 pytest tests
workloads/   sample.csv, bankers.txt
results/     bench.csv, probe.csv, system.txt, plots/*.png
```

## Known limitations

- Developed on Ubuntu 26.04.1; the manual lists 22.04 or 24.04.
- Developed by one student; the manual expects a team of 2-3.
- Race demo: CPython's global interpreter lock makes a plain `counter += 1` loop
  lose almost no updates, so the demo writes read-add-write as separate steps and
  yields the CPU (`sleep(0)`) between read and write every 1000 steps. This opens
  the same window a real pre-emption opens; with the lock no update is lost.
- The probe needs Linux with `/proc` and `taskset`; it refuses to run otherwise.
  Numbers depend on the machine (results/ were produced in a 2-core VMware VM).
- The VM clock was about 5 hours ahead during development, so commit times in
  `git log` show the next day. The push times recorded by GitHub are correct.
- Stretch items (MLFQ, TLB, page replacement, readers-writers) are not implemented.
