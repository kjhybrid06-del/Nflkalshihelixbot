"""Bounded worker recovery; never changes strategy, credentials or account state."""
import os, sys, time, signal, subprocess
from pathlib import Path

stopping = False
child = None

def stop(signum, frame):
    global stopping
    stopping = True
    if child is not None and child.poll() is None:
        child.terminate()

def main():
    global child
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    delay = 2
    while not stopping:
        started = time.monotonic()
        child = subprocess.Popen([sys.executable, '-u', str(Path(__file__).with_name('bot.py'))])
        while child.poll() is None and not stopping:
            time.sleep(1)
        if stopping:
            try: child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill(); child.wait()
            return
        if time.monotonic()-started > 300: delay = 2
        print(f'HELIX recovery worker_exit={child.returncode} retry_seconds={delay}', flush=True)
        until = time.monotonic()+delay
        while not stopping and time.monotonic()<until: time.sleep(.5)
        delay = min(120, delay*2)

if __name__ == '__main__': main()
