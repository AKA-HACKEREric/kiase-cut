"""Something only one program at a time may do: a file that is locked while it does. The system lets go of the lock when the program
ends, however it ends, so one that crashed is in nobody's way."""
import sys
import time


def claim(path, make=True):
    """The lock on the file at path (kept until it is closed or the program ends), or None: another has it. make: the file is made when
    there is none (else FileNotFoundError)."""
    f = open(path, "a+b" if make else "r+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def wait(path, seconds, make=True):
    """claim(), waiting for another to be done; None when it still is not after that long."""
    end = time.monotonic() + seconds
    while True:
        lock = claim(path, make)
        if lock is not None or time.monotonic() > end:
            return lock
        time.sleep(0.2)
