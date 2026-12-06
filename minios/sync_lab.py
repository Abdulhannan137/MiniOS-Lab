"""Synchronization lab with real OS threads, locks and semaphores
(Lecture 8 and 9, ch. 5). time.sleep is used here only to make threads
interleave visibly; it is not used by the CPU scheduler (constraint C2)."""
import random
import threading
import time

BUFFER_SIZE = 5
RACE_INCREMENTS = 1_000_000


class EventLog:
    """Thread-safe live log: every line is stamped with the time since start."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.start = time.perf_counter()
        self.lock = threading.Lock()

    def __call__(self, message):
        if self.enabled:
            with self.lock:
                print(f"[{time.perf_counter() - self.start:6.3f}s] {message}", flush=True)


def bounded_buffer(producers=2, consumers=2, seconds=2.0, log=None, seed=None):
    # Lecture 8: producer-consumer with a bounded buffer of size 5.
    # mutex protects the buffer; 'empty' counts free slots (starts at 5) and
    # 'full' counts filled slots (starts at 0). A producer waits on empty, a
    # consumer waits on full, so nobody writes to a full or reads an empty buffer.
    log = log or EventLog()
    rng = random.Random(seed)
    buffer = []
    mutex = threading.Lock()
    empty = threading.Semaphore(BUFFER_SIZE)
    full = threading.Semaphore(0)
    stop = threading.Event()
    stats = {"produced": 0, "consumed": 0, "max_in_buffer": 0}
    # producers are faster than consumers, so the buffer fills up and
    # producers really have to wait on the 'empty' semaphore
    delays = ([rng.uniform(0.02, 0.06) for _ in range(producers)] +
              [rng.uniform(0.10, 0.25) for _ in range(consumers)])

    def producer(n, delay):
        while not stop.is_set():
            time.sleep(delay)                        # "make" an item
            if not empty.acquire(timeout=0.1):       # wait for a free slot
                continue
            with mutex:
                stats["produced"] += 1
                item = stats["produced"]
                buffer.append(item)
                stats["max_in_buffer"] = max(stats["max_in_buffer"], len(buffer))
                log(f"producer-{n} put item {item:<3} buffer {len(buffer)}/{BUFFER_SIZE}")
            full.release()                           # one more filled slot

    def consumer(n, delay):
        while not stop.is_set():
            if not full.acquire(timeout=0.1):        # wait for a filled slot
                continue
            with mutex:
                item = buffer.pop(0)
                stats["consumed"] += 1
                log(f"consumer-{n} got item {item:<3} buffer {len(buffer)}/{BUFFER_SIZE}")
            empty.release()                          # one more free slot
            time.sleep(delay)                        # "use" the item

    threads = [threading.Thread(target=producer, args=(i + 1, delays[i]))
               for i in range(producers)]
    threads += [threading.Thread(target=consumer, args=(i + 1, delays[producers + i]))
                for i in range(consumers)]
    for t in threads:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in threads:
        t.join()
    stats["left_in_buffer"] = len(buffer)
    return stats


def race(increments=RACE_INCREMENTS, use_lock=False, threads=2):
    # Lecture 8: race condition on a shared counter (critical section problem).
    # counter += 1 is really three steps: read, add, write. We write them out and
    # let the thread give up the CPU (sleep(0)) between read and write every 1000
    # steps, so the other thread runs inside the window. Without a lock its updates
    # are overwritten (lost updates). With a lock the three steps are atomic.
    shared = {"counter": 0}
    lock = threading.Lock()

    def worker():
        for i in range(increments):
            if use_lock:
                lock.acquire()
            value = shared["counter"]                # read
            if i % 1000 == 0:
                time.sleep(0)                        # yield the CPU mid-update
            shared["counter"] = value + 1            # write
            if use_lock:
                lock.release()

    workers = [threading.Thread(target=worker) for _ in range(threads)]
    for t in workers:
        t.start()
    for t in workers:
        t.join()
    expected = threads * increments
    return {"expected": expected, "total": shared["counter"],
            "lost": expected - shared["counter"]}


def philosophers(count=5, seconds=2.0, log=None, seed=None):
    # Lecture 9: dining philosophers without deadlock. Deadlock needs a circular
    # wait; we break it with resource ordering: every philosopher picks up the
    # LOWER-numbered fork first. Philosopher 4 therefore takes fork 0 before fork 4,
    # so the circle of "hold left, wait for right" can never close.
    log = log or EventLog()
    rng = random.Random(seed)
    forks = [threading.Lock() for _ in range(count)]
    meals = [0] * count
    stop = threading.Event()
    delays = [rng.uniform(0.02, 0.08) for _ in range(count)]

    def philosopher(i):
        left, right = i, (i + 1) % count
        first, second = min(left, right), max(left, right)
        while not stop.is_set() or meals[i] == 0:
            time.sleep(delays[i])                    # think
            with forks[first]:
                with forks[second]:
                    meals[i] += 1
                    log(f"philosopher-{i} eats with forks {first} and {second} "
                        f"(meal {meals[i]})")
                    time.sleep(delays[i])            # eat

    threads = [threading.Thread(target=philosopher, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in threads:
        t.join()
    return meals
