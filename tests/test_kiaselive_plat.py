"""KiaseLive's plugin outside Windows (kiaselive/plugin/plat.h): its shared memory, starting and ending the helper, and the pipe that wakes
it, in a small C program with a Python one in the helper's place. No OBS is needed."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

PROGRAM = r"""
#include "plat.h"
#include <sys/file.h>

#define CHECK(what) do { if (!(what)) { printf("line %d: %s\n", __LINE__, #what); return 1; } } while (0)

static bool until(volatile char *at, char want)
{
	for (int i = 0; i < 1000 && *at != want; i++)
		usleep(10000);
	return *at == want;
}

int main(int argc, char **argv)
{
	const char *home = argv[1];
	char name[PLAT_NAME], event[PLAT_NAME], path[600];
	struct plat_mem mem = {0};
	struct plat_wake wake;
	struct plat_flag stop;
	struct plat_proc proc = {0};
	unsigned long code = 0;
	(void)argc;

	/* what an OBS that crashed left is taken away; what one that lives has, and what is not the plugin's, stays */
	const char *left[] = {"/dev/shm/KiaseLive-4000000001.lock", "/dev/shm/KiaseLive-4000000001-1", "/dev/shm/KiaseLive-4000000001-feed-2",
			      "/dev/shm/KiaseLive-4000000002.lock", "/dev/shm/KiaseLive-4000000002-1", "/dev/shm/KiaseLive-40000000019-1",
			      "/dev/shm/KiaseLive-4000000003-obs"};
	for (int i = 0; i < 7; i++)
		close(open(left[i], O_RDWR | O_CREAT, 0600));
	const int lives = open(left[3], O_RDWR);
	CHECK(lives >= 0 && flock(lives, LOCK_EX | LOCK_NB) == 0);
	plat_sweep();
	for (int i = 0; i < 7; i++)
		CHECK((access(left[i], F_OK) == 0) == (i >= 3));
	snprintf(path, sizeof(path), "/dev/shm/KiaseLive-%lu.lock", plat_id());
	CHECK(access(path, F_OK) == 0);
	plat_leave();
	CHECK(access(path, F_OK) != 0);
	close(lives);
	for (int i = 3; i < 7; i++)
		unlink(left[i]);

	snprintf(name, sizeof(name), "KiaseLive-%lu-test", plat_id());
	snprintf(path, sizeof(path), "/dev/shm/%s", name);
	volatile char *at = plat_mem_make(&mem, name, 8192);
	CHECK(at && access(path, F_OK) == 0);
	CHECK(at[0] == 0 && at[8191] == 0);
	at[0] = 'x';
	plat_mem_end(&mem);
	at = plat_mem_make(&mem, name, 8192); /* (made again: empty, whatever was left) */
	CHECK(at && at[0] == 0);

	plat_wake_make(&wake, event, 1);
	plat_flag_make(&stop);
	CHECK(strcmp(event, "stdin") == 0);

	/* it is woken by a byte, and ends by itself when the pipe does: with its code */
	const char *obeys[] = {"-c", "import mmap, os, sys\n"
				     "m = mmap.mmap(os.open(sys.argv[1], os.O_RDWR), 0)\n"
				     "m[0:1] = b'A'\n"
				     "m[1:2] = os.read(0, 1)\n"
				     "m[2:3] = b'B' if os.getcwd() == sys.argv[2] else b'?'\n"
				     "while os.read(0, 64): pass\n"
				     "sys.exit(3)\n", path, home, NULL};
	CHECK(plat_proc_start(&proc, home, obeys, &wake));
	CHECK(until(at, 'A'));
	CHECK(plat_proc_wait(&proc, &stop, 200, &code) == PLAT_TIME);
	CHECK(at[1] == 0);
	plat_wake_set(&wake);
	CHECK(until(at + 1, '1'));
	CHECK(until(at + 2, 'B'));
	plat_wake_end(&wake);
	CHECK(plat_proc_wait(&proc, &stop, 10000, &code) == PLAT_ENDED && code == 3);
	plat_proc_end(&proc);

	/* one that would never end is ended, with what it started */
	plat_wake_make(&wake, event, 2);
	const char *stays[] = {"-c", "import mmap, os, subprocess, sys, time\n"
				     "m = mmap.mmap(os.open(sys.argv[1], os.O_RDWR), 0)\n"
				     "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
				     "m[8:16] = p.pid.to_bytes(8, 'little')\n"
				     "m[3:4] = b'C'\n"
				     "time.sleep(600)\n", path, NULL};
	CHECK(plat_proc_start(&proc, home, stays, &wake));
	CHECK(until(at + 3, 'C'));
	const pid_t child = (pid_t) * (volatile int64_t *)(at + 8), helper = proc.pid;
	CHECK(child > 0 && kill(child, 0) == 0);
	plat_flag_set(&stop);
	CHECK(plat_proc_wait(&proc, &stop, 10000, &code) == PLAT_STOPPED);
	plat_proc_end(&proc);
	CHECK(kill(helper, 0) != 0);
	for (int i = 0; i < 300 && kill(child, 0) == 0; i++)
		usleep(10000);
	CHECK(kill(child, 0) != 0);

	/* writing to a pipe whose reader is gone does not end this program */
	for (int i = 0; i < 100000; i++)
		plat_wake_set(&wake);
	plat_wake_end(&wake);
	plat_flag_end(&stop);

	/* the editor is started and left to itself */
	const char *shows[] = {"-c", "import mmap, os, sys\n"
				     "m = mmap.mmap(os.open(sys.argv[1], os.O_RDWR), 0)\n"
				     "m[4:5] = b'D'\n", path, NULL};
	CHECK(plat_open(home, shows));
	CHECK(until(at + 4, 'D'));

	plat_mem_end(&mem);
	CHECK(access(path, F_OK) != 0);
	puts("ok");
	return 0;
}
"""


@unittest.skipUnless(sys.platform.startswith("linux") and CC, "Linux with a C compiler")
class PlatTests(unittest.TestCase):
    def test_memory_helper_and_wake(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            os.makedirs(os.path.join(home, ".venv", "bin"))
            os.symlink(sys.executable, os.path.join(home, ".venv", "bin", "python"))
            with open(os.path.join(tmp, "plat_test.c"), "w", encoding="utf-8") as f:
                f.write(PROGRAM)
            exe = os.path.join(tmp, "plat_test")
            built = subprocess.run([CC, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", os.path.join(ROOT, "kiaselive", "plugin"),
                                    "-o", exe, os.path.join(tmp, "plat_test.c"), "-lpthread"], capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([exe, home], capture_output=True, text=True, timeout=120)
            self.assertEqual((ran.returncode, ran.stdout.strip()), (0, "ok"), ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
