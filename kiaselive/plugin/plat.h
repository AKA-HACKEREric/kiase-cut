/* What Windows and the others (Linux) do differently: the shared memory, starting the helper and the editor, waking the helper, threads.
 * Only a header, so that building stays one compiler call. Include it before anything else.
 *
 * Not Windows:
 *   - A shared memory is a file in a folder that is kept in memory. /dev/shm, but an OBS from Flatpak has a /dev/shm of its own that the
 *     programs it starts do not see: there it is $XDG_RUNTIME_DIR/app/<OBS's id>, which both see. The helper and the editor are told the
 *     folder in KIASELIVE_SHM (kiaselive/wire.py). The files are taken away when their memory is. An OBS that crashed leaves them: each
 *     OBS holds a lock on KiaseLive-<its number>.lock while it lives, and the next one takes away the files of those whose lock is free.
 *   - The helper's input is a pipe from the plugin: a byte wakes it, and the pipe's end tells it that OBS is gone. (Out of Flatpak's
 *     sandbox no process of the inside can be watched, and nothing with a name can be waited for.)
 *   - From Flatpak, programs are started outside the sandbox with flatpak-spawn (OBS's package may: it talks to org.freedesktop.Flatpak),
 *     where KiaseCut and its Python are. What names the memories is then the sandbox's number, not OBS's process number, which is the
 *     same small one in every sandbox.
 *
 * Copyright (C) 2026 KIASENOLO. GPL-3.0 (LICENSE). */
#pragma once

#ifndef _WIN32
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#endif

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PLAT_NAME 96
enum { PLAT_STOPPED, PLAT_ENDED, PLAT_TIME };

#ifdef _WIN32
/* ==== Windows =========================================================================================================== */
#include <windows.h>
#include <util/bmem.h>
#include <util/dstr.h>
#include <util/platform.h>

#define bump32(p) InterlockedIncrement((volatile LONG *)(p))
#define bump64(p) InterlockedIncrement64((volatile LONG64 *)(p))

static inline long plat_count(volatile long *v)
{
	return InterlockedIncrement((volatile LONG *)v);
}

static inline void plat_set(volatile long *v, long to)
{
	InterlockedExchange((volatile LONG *)v, to);
}

/* What the memories are named by. */
static inline unsigned long plat_id(void)
{
	return GetCurrentProcessId();
}

static inline unsigned long plat_error(void)
{
	return GetLastError();
}

/* (Windows takes a memory away with the last program that has it.) */
static inline void plat_sweep(void)
{
}

static inline void plat_leave(void)
{
}

struct plat_mem {
	void *at;
	HANDLE map;
};

static inline void *plat_mem_make(struct plat_mem *m, const char *name, uint64_t size)
{
	m->map = CreateFileMappingA(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, (DWORD)(size >> 32), (DWORD)size, name);
	m->at = m->map ? MapViewOfFile(m->map, FILE_MAP_ALL_ACCESS, 0, 0, 0) : NULL;
	if (!m->at && m->map) {
		const DWORD err = GetLastError();
		CloseHandle(m->map);
		m->map = NULL;
		SetLastError(err);
	}
	return m->at;
}

static inline void plat_mem_end(struct plat_mem *m)
{
	if (m->at)
		UnmapViewOfFile(m->at);
	if (m->map)
		CloseHandle(m->map);
	m->at = NULL;
	m->map = NULL;
}

struct plat_wake {
	HANDLE event;
};

/* name (PLAT_NAME long): what the helper is told as --event. */
static inline void plat_wake_make(struct plat_wake *w, char *name, long n)
{
	snprintf(name, PLAT_NAME, "KiaseLive-%lu-%ld-want", plat_id(), n);
	w->event = CreateEventA(NULL, FALSE, FALSE, name);
}

static inline void plat_wake_set(struct plat_wake *w)
{
	SetEvent(w->event);
}

static inline void plat_wake_end(struct plat_wake *w)
{
	if (w->event)
		CloseHandle(w->event);
	w->event = NULL;
}

struct plat_flag {
	HANDLE event;
};

static inline void plat_flag_make(struct plat_flag *f)
{
	f->event = CreateEventW(NULL, TRUE, FALSE, NULL);
}

static inline void plat_flag_set(struct plat_flag *f)
{
	SetEvent(f->event);
}

/* Whether it is set, after ms at most. */
static inline bool plat_flag_wait(struct plat_flag *f, uint32_t ms)
{
	return WaitForSingleObject(f->event, ms) != WAIT_TIMEOUT;
}

static inline void plat_flag_end(struct plat_flag *f)
{
	if (f->event)
		CloseHandle(f->event);
	f->event = NULL;
}

struct plat_lock {
	SRWLOCK lock;
};

static inline void plat_lock_make(struct plat_lock *l)
{
	InitializeSRWLock(&l->lock);
}

static inline void plat_lock_end(struct plat_lock *l)
{
	(void)l;
}

static inline void plat_lock(struct plat_lock *l)
{
	AcquireSRWLockExclusive(&l->lock);
}

static inline void plat_unlock(struct plat_lock *l)
{
	ReleaseSRWLockExclusive(&l->lock);
}

struct plat_thread {
	HANDLE thread;
	void (*run)(void *);
	void *data;
};

static inline DWORD WINAPI plat_thread_run(LPVOID p)
{
	struct plat_thread *t = p;
	t->run(t->data);
	return 0;
}

static inline void plat_thread_make(struct plat_thread *t, void (*run)(void *), void *data)
{
	t->run = run;
	t->data = data;
	t->thread = CreateThread(NULL, 0, plat_thread_run, t, 0, NULL);
}

static inline bool plat_thread_alive(struct plat_thread *t)
{
	return t->thread && WaitForSingleObject(t->thread, 0) == WAIT_TIMEOUT;
}

static inline void plat_thread_join(struct plat_thread *t)
{
	if (t->thread) {
		WaitForSingleObject(t->thread, INFINITE);
		CloseHandle(t->thread);
	}
	t->thread = NULL;
}

struct plat_proc {
	HANDLE job, proc;
	unsigned long id, error;
};

/* "home\.venv\Scripts\program" -X utf8 args... */
static inline wchar_t *plat_command(const char *home, const char *program, const char *const *args)
{
	struct dstr cmd = {0};
	wchar_t *wide = NULL;
	dstr_printf(&cmd, "\"%s\\.venv\\Scripts\\%s\" -X utf8", home, program);
	for (; *args; args++)
		dstr_catf(&cmd, strchr(*args, ' ') ? " \"%s\"" : " %s", *args);
	os_utf8_to_wcs_ptr(cmd.array, 0, &wide);
	dstr_free(&cmd);
	return wide;
}

/* The helper: KiaseCut's Python (in home) with args, without a window. It and all it starts end with plat_proc_end, or with OBS. */
static inline bool plat_proc_start(struct plat_proc *p, const char *home, const char *const *args, struct plat_wake *wake)
{
	(void)wake;
	wchar_t *wcmd = plat_command(home, "python.exe", args), *whome = NULL;
	os_utf8_to_wcs_ptr(home, 0, &whome);
	p->job = CreateJobObjectW(NULL, NULL);
	JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
	limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
	SetInformationJobObject(p->job, JobObjectExtendedLimitInformation, &limits, sizeof(limits));

	STARTUPINFOW si = {.cb = sizeof(si)};
	PROCESS_INFORMATION pi = {0};
	/* suspended until it is in the job: what it starts itself (the venv's real Python, ffmpeg) is then in it too */
	const BOOL ok = CreateProcessW(NULL, wcmd, NULL, NULL, FALSE, CREATE_NO_WINDOW | CREATE_SUSPENDED, NULL, whome, &si, &pi);
	p->error = GetLastError();
	bfree(wcmd);
	bfree(whome);
	if (!ok) {
		CloseHandle(p->job);
		p->job = p->proc = NULL;
		return false;
	}
	AssignProcessToJobObject(p->job, pi.hProcess);
	ResumeThread(pi.hThread);
	CloseHandle(pi.hThread);
	p->proc = pi.hProcess;
	p->id = pi.dwProcessId;
	return true;
}

/* PLAT_STOPPED: stop was set; PLAT_ENDED: it ended by itself, with code; PLAT_TIME: neither within ms. */
static inline int plat_proc_wait(struct plat_proc *p, struct plat_flag *stop, uint32_t ms, unsigned long *code)
{
	HANDLE both[2] = {stop->event, p->proc};
	const DWORD got = WaitForMultipleObjects(2, both, FALSE, ms);
	if (got == WAIT_OBJECT_0)
		return PLAT_STOPPED;
	if (got == WAIT_OBJECT_0 + 1) {
		DWORD c = 0;
		GetExitCodeProcess(p->proc, &c);
		*code = c;
		return PLAT_ENDED;
	}
	return PLAT_TIME;
}

static inline void plat_proc_end(struct plat_proc *p)
{
	if (p->proc) {
		TerminateJobObject(p->job, 1);
		CloseHandle(p->proc);
	}
	if (p->job)
		CloseHandle(p->job);
	p->job = p->proc = NULL;
}

/* The editor: the same Python with a window, left to itself. */
static inline bool plat_open(const char *home, const char *const *args)
{
	wchar_t *wcmd = plat_command(home, "pythonw.exe", args), *whome = NULL;
	os_utf8_to_wcs_ptr(home, 0, &whome);
	STARTUPINFOW si = {.cb = sizeof(si)};
	PROCESS_INFORMATION pi = {0};
	const BOOL ok = CreateProcessW(NULL, wcmd, NULL, NULL, FALSE, 0, NULL, whome, &si, &pi);
	const DWORD err = GetLastError();
	if (ok) {
		CloseHandle(pi.hThread);
		CloseHandle(pi.hProcess);
	}
	bfree(wcmd);
	bfree(whome);
	SetLastError(err);
	return ok;
}

#else
/* ==== Linux ============================================================================================================= */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#ifndef min
#define min(a, b) ((a) < (b) ? (a) : (b))
#endif
#ifndef max
#define max(a, b) ((a) > (b) ? (a) : (b))
#endif

#define bump32(p) __sync_add_and_fetch((p), 1)
#define bump64(p) __sync_add_and_fetch((p), 1)

static inline long plat_count(volatile long *v)
{
	return __sync_add_and_fetch(v, 1);
}

static inline void plat_set(volatile long *v, long to)
{
	(void)__sync_lock_test_and_set(v, to);
}

struct plat_where {
	bool looked, flatpak;
	unsigned long id;
	char shm[400]; /* the folder of the shared memories */
};

/* (Each file that includes this has its own; both look once, before they start a thread: obs_module_load.) */
static inline const struct plat_where *plat_where(void)
{
	static struct plat_where w;
	if (w.looked)
		return &w;
	w.id = (unsigned long)getpid();
	snprintf(w.shm, sizeof(w.shm), "/dev/shm");
	FILE *info = fopen("/.flatpak-info", "r");
	if (info) {
		const char *run = getenv("XDG_RUNTIME_DIR"), *app = getenv("FLATPAK_ID");
		char line[512];
		w.flatpak = true;
		while (fgets(line, sizeof(line), info))
			if (strncmp(line, "instance-id=", 12) == 0 && strtoul(line + 12, NULL, 10))
				w.id = strtoul(line + 12, NULL, 10) & 0x7fffffff;
		fclose(info);
		if (run && app)
			snprintf(w.shm, sizeof(w.shm), "%s/app/%s", run, app);
	}
	w.looked = true;
	return &w;
}

/* What the memories are named by. */
static inline unsigned long plat_id(void)
{
	return plat_where()->id;
}

static inline unsigned long plat_error(void)
{
	return (unsigned long)errno;
}

/* Once, as the plugin is loaded: the memories that an OBS which crashed left are taken away, and this one says that it lives. */
static inline void plat_sweep(void)
{
	const struct plat_where *w = plat_where();
	char path[700], mine[64];
	snprintf(mine, sizeof(mine), "KiaseLive-%lu.lock", w->id);
	snprintf(path, sizeof(path), "%s/%s", w->shm, mine);
	const int own = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0600); /* (kept until OBS ends, however it does) */
	if (own >= 0)
		flock(own, LOCK_EX | LOCK_NB);

	DIR *dir = opendir(w->shm);
	if (!dir)
		return;
	char dead[16][64];
	int n = 0;
	struct dirent *e;
	while ((e = readdir(dir)) && n < 16) {
		const size_t len = strlen(e->d_name);
		if (strncmp(e->d_name, "KiaseLive-", 10) != 0 || len < 16 || len >= 64 || strcmp(e->d_name + len - 5, ".lock") != 0 ||
		    strspn(e->d_name + 10, "0123456789") != len - 15 || strcmp(e->d_name, mine) == 0)
			continue;
		snprintf(path, sizeof(path), "%s/%s", w->shm, e->d_name);
		const int fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd < 0)
			continue;
		if (flock(fd, LOCK_EX | LOCK_NB) == 0) { /* nobody holds it: "KiaseLive-<number>-" is what its files begin with */
			memcpy(dead[n], e->d_name, len - 5);
			dead[n][len - 5] = '-';
			dead[n++][len - 4] = 0;
			unlink(path);
		}
		close(fd);
	}
	rewinddir(dir);
	while (n && (e = readdir(dir)))
		for (int i = 0; i < n; i++)
			if (strncmp(e->d_name, dead[i], strlen(dead[i])) == 0) {
				snprintf(path, sizeof(path), "%s/%s", w->shm, e->d_name);
				unlink(path);
				break;
			}
	closedir(dir);
}

/* As the plugin is let go: nothing of this OBS is left. */
static inline void plat_leave(void)
{
	char path[700];
	snprintf(path, sizeof(path), "%s/KiaseLive-%lu.lock", plat_where()->shm, plat_id());
	unlink(path);
}

struct plat_mem {
	void *at;
	size_t size;
	char path[512];
};

static inline void *plat_mem_make(struct plat_mem *m, const char *name, uint64_t size)
{
	snprintf(m->path, sizeof(m->path), "%s/%s", plat_where()->shm, name);
	m->at = NULL;
	unlink(m->path); /* (of an OBS that crashed) */
	const int fd = open(m->path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
	if (fd < 0) {
		m->path[0] = 0;
		return NULL;
	}
	void *at = MAP_FAILED;
	int err = posix_fallocate(fd, 0, (off_t)size); /* (now, not when a picture is written and there is no room: that would end OBS) */
	if (!err) {
		at = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
		err = errno;
	}
	close(fd);
	if (at == MAP_FAILED) {
		unlink(m->path);
		m->path[0] = 0;
		errno = err;
		return NULL;
	}
	m->at = at;
	m->size = (size_t)size;
	return at;
}

static inline void plat_mem_end(struct plat_mem *m)
{
	if (m->at)
		munmap(m->at, m->size);
	if (m->path[0])
		unlink(m->path);
	m->at = NULL;
	m->path[0] = 0;
}

struct plat_wake {
	int rd, wr; /* (rd is kept open here too: writing to a pipe nobody reads would end OBS) */
};

/* name (PLAT_NAME long): what the helper is told as --event. */
static inline void plat_wake_make(struct plat_wake *w, char *name, long n)
{
	(void)n;
	int fd[2];
	snprintf(name, PLAT_NAME, "stdin");
	w->rd = w->wr = -1;
	if (pipe2(fd, O_CLOEXEC) == 0) {
		w->rd = fd[0];
		w->wr = fd[1];
		fcntl(w->wr, F_SETFL, fcntl(w->wr, F_GETFL) | O_NONBLOCK);
	}
}

static inline void plat_wake_set(struct plat_wake *w)
{
	if (w->wr >= 0 && write(w->wr, "1", 1) < 0) {
		/* (full: a helper that is not reading has enough to wake up for) */
	}
}

static inline void plat_wake_end(struct plat_wake *w)
{
	if (w->rd >= 0)
		close(w->rd);
	if (w->wr >= 0)
		close(w->wr);
	w->rd = w->wr = -1;
}

struct plat_flag {
	pthread_mutex_t lock;
	pthread_cond_t changed;
	bool set;
};

static inline void plat_flag_make(struct plat_flag *f)
{
	pthread_condattr_t attr;
	pthread_condattr_init(&attr);
	pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
	pthread_mutex_init(&f->lock, NULL);
	pthread_cond_init(&f->changed, &attr);
	pthread_condattr_destroy(&attr);
	f->set = false;
}

static inline void plat_flag_set(struct plat_flag *f)
{
	pthread_mutex_lock(&f->lock);
	f->set = true;
	pthread_cond_broadcast(&f->changed);
	pthread_mutex_unlock(&f->lock);
}

/* Whether it is set, after ms at most. */
static inline bool plat_flag_wait(struct plat_flag *f, uint32_t ms)
{
	struct timespec end;
	clock_gettime(CLOCK_MONOTONIC, &end);
	end.tv_sec += ms / 1000;
	end.tv_nsec += (long)(ms % 1000) * 1000000;
	if (end.tv_nsec >= 1000000000) {
		end.tv_sec++;
		end.tv_nsec -= 1000000000;
	}
	pthread_mutex_lock(&f->lock);
	while (!f->set && ms && pthread_cond_timedwait(&f->changed, &f->lock, &end) != ETIMEDOUT)
		;
	const bool set = f->set;
	pthread_mutex_unlock(&f->lock);
	return set;
}

static inline void plat_flag_end(struct plat_flag *f)
{
	pthread_cond_destroy(&f->changed);
	pthread_mutex_destroy(&f->lock);
}

struct plat_lock {
	pthread_mutex_t lock;
};

static inline void plat_lock_make(struct plat_lock *l)
{
	pthread_mutex_init(&l->lock, NULL);
}

static inline void plat_lock_end(struct plat_lock *l)
{
	pthread_mutex_destroy(&l->lock);
}

static inline void plat_lock(struct plat_lock *l)
{
	pthread_mutex_lock(&l->lock);
}

static inline void plat_unlock(struct plat_lock *l)
{
	pthread_mutex_unlock(&l->lock);
}

struct plat_thread {
	pthread_t thread;
	bool made;
	volatile long done;
	void (*run)(void *);
	void *data;
};

static inline void *plat_thread_run(void *p)
{
	struct plat_thread *t = p;
	t->run(t->data);
	plat_set(&t->done, 1);
	return NULL;
}

static inline void plat_thread_make(struct plat_thread *t, void (*run)(void *), void *data)
{
	t->run = run;
	t->data = data;
	t->done = 0;
	t->made = pthread_create(&t->thread, NULL, plat_thread_run, t) == 0;
}

static inline bool plat_thread_alive(struct plat_thread *t)
{
	return t->made && !t->done;
}

static inline void plat_thread_join(struct plat_thread *t)
{
	if (t->made)
		pthread_join(t->thread, NULL);
	t->made = false;
}

struct plat_proc {
	pid_t pid;
	unsigned long id, error;
};

#define PLAT_ARGS 40

/* KiaseCut's Python (in home) with args, as a program's arguments: from Flatpak, started outside. to: PLAT_ARGS long; python and shm:
 * room for two of them. watched: it ends when OBS does, whatever happens to OBS. Whether it has to be started in home (else it is). */
static inline bool plat_command(const char **to, char *python, size_t python_size, char *extra, size_t extra_size, const char *home,
				const char *const *args, bool watched)
{
	const struct plat_where *w = plat_where();
	int n = 0;
	snprintf(python, python_size, "%s/.venv/bin/python", home);
	if (w->flatpak) {
		const int used = snprintf(extra, extra_size, "--directory=%s", home) + 1;
		to[n++] = "flatpak-spawn";
		to[n++] = "--host";
		if (watched)
			to[n++] = "--watch-bus";
		to[n++] = extra;
		if (used > 0 && (size_t)used < extra_size) {
			snprintf(extra + used, extra_size - used, "--env=KIASELIVE_SHM=%s", w->shm);
			to[n++] = extra + used;
		}
	}
	to[n++] = python;
	to[n++] = "-X";
	to[n++] = "utf8";
	for (; *args && n < PLAT_ARGS - 1; args++)
		to[n++] = *args;
	to[n] = NULL;
	return !w->flatpak;
}

/* The helper: KiaseCut's Python (in home) with args, its input the pipe of wake. It and all it starts end with plat_proc_end; when OBS
 * ends without that, it sees the pipe's end (and from Flatpak it is ended). */
static inline bool plat_proc_start(struct plat_proc *p, const char *home, const char *const *args, struct plat_wake *wake)
{
	const char *argv[PLAT_ARGS];
	char python[1100], extra[2400];
	const bool here = plat_command(argv, python, sizeof(python), extra, sizeof(extra), home, args, true);
	posix_spawn_file_actions_t files;
	posix_spawnattr_t attr;
	posix_spawn_file_actions_init(&files);
	posix_spawnattr_init(&attr);
	if (wake->rd >= 0)
		posix_spawn_file_actions_adddup2(&files, wake->rd, 0);
	else
		posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0);
	posix_spawn_file_actions_addopen(&files, 1, "/dev/null", O_WRONLY, 0);
	posix_spawn_file_actions_addopen(&files, 2, "/dev/null", O_WRONLY, 0);
	posix_spawn_file_actions_addclosefrom_np(&files, 3); /* (nothing else of OBS's: a camera would stay open) */
	if (here)
		posix_spawn_file_actions_addchdir_np(&files, home);
	posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETPGROUP); /* a group of its own: what it starts is ended with it */
	posix_spawnattr_setpgroup(&attr, 0);
	pid_t pid = 0;
	const int err = posix_spawnp(&pid, argv[0], &files, &attr, (char *const *)argv, environ);
	posix_spawn_file_actions_destroy(&files);
	posix_spawnattr_destroy(&attr);
	p->error = (unsigned long)err;
	p->pid = err ? 0 : pid;
	p->id = (unsigned long)p->pid;
	return !err;
}

/* PLAT_STOPPED: stop was set; PLAT_ENDED: it ended by itself, with code; PLAT_TIME: neither within ms. */
static inline int plat_proc_wait(struct plat_proc *p, struct plat_flag *stop, uint32_t ms, unsigned long *code)
{
	for (uint32_t waited = 0;; waited += 50) {
		int status = 0;
		const pid_t got = p->pid > 0 ? waitpid(p->pid, &status, WNOHANG) : -1;
		if (got == p->pid || (got < 0 && errno != EINTR)) {
			*code = got < 0 ? 1 : WIFEXITED(status) ? (unsigned long)WEXITSTATUS(status) : 128ul + WTERMSIG(status);
			if (p->pid > 0)
				kill(-p->pid, SIGKILL); /* (what it left behind) */
			p->pid = 0;
			return PLAT_ENDED;
		}
		if (waited >= ms)
			return plat_flag_wait(stop, 0) ? PLAT_STOPPED : PLAT_TIME;
		if (plat_flag_wait(stop, min(50, ms - waited)))
			return PLAT_STOPPED;
	}
}

static inline void plat_proc_end(struct plat_proc *p)
{
	if (p->pid <= 0)
		return;
	int status;
	kill(-p->pid, SIGTERM); /* (from Flatpak this is flatpak-spawn, which passes it on; killed, it could not) */
	for (int i = 0; i < 100; i++) {
		if (waitpid(p->pid, &status, WNOHANG) != 0) {
			kill(-p->pid, SIGKILL);
			p->pid = 0;
			return;
		}
		usleep(10000);
	}
	kill(-p->pid, SIGKILL);
	waitpid(p->pid, &status, 0);
	p->pid = 0;
}

/* The editor: the same Python with a window, left to itself. (Through a shell that ends at once, so that nothing waits to be asked
 * how it ended.) */
static inline bool plat_open(const char *home, const char *const *args)
{
	const char *argv[PLAT_ARGS + 4] = {"/bin/sh", "-c", "\"$@\" </dev/null >/dev/null 2>&1 &", "sh"};
	char python[1100], extra[2400];
	const bool here = plat_command(argv + 4, python, sizeof(python), extra, sizeof(extra), home, args, false);
	posix_spawn_file_actions_t files;
	posix_spawn_file_actions_init(&files);
	posix_spawn_file_actions_addclosefrom_np(&files, 3);
	if (here)
		posix_spawn_file_actions_addchdir_np(&files, home);
	pid_t pid = 0;
	int status = 0;
	const int err = posix_spawn(&pid, argv[0], &files, NULL, (char *const *)argv, environ);
	posix_spawn_file_actions_destroy(&files);
	if (!err)
		while (waitpid(pid, &status, 0) < 0 && errno == EINTR)
			;
	errno = err;
	return !err;
}

#endif
