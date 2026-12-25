/* Newlib support for snprintf's floating-point conversion. Serial output uses HAL. */
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/stat.h>

extern char _end;
extern char __heap_limit;

void *_sbrk(ptrdiff_t increment)
{
    static uintptr_t current;
    const uintptr_t start = (uintptr_t)&_end;
    const uintptr_t limit = (uintptr_t)&__heap_limit;
    if (current == 0U) {
        current = start;
    }
    if (increment >= 0) {
        if ((uintptr_t)increment > limit - current) {
            errno = ENOMEM;
            return (void *)-1;
        }
    } else {
        const uintptr_t decrease = (uintptr_t)(-(increment + 1)) + 1U;
        if (decrease > current - start) {
            errno = ENOMEM;
            return (void *)-1;
        }
    }
    const uintptr_t previous = current;
    current += (uintptr_t)increment;
    return (void *)previous;
}

int _write(int fd, const char *buffer, int length)
{
    (void)fd; (void)buffer; (void)length;
    errno = EBADF;
    return -1;
}

int _read(int fd, char *buffer, int length)
{
    (void)fd; (void)buffer; (void)length;
    errno = EBADF;
    return -1;
}

int _close(int fd) { (void)fd; errno = EBADF; return -1; }
int _fstat(int fd, struct stat *status)
{
    (void)fd; (void)status;
    errno = EBADF;
    return -1;
}
int _isatty(int fd) { (void)fd; return 0; }
int _lseek(int fd, int offset, int whence)
{
    (void)fd; (void)offset; (void)whence;
    errno = EBADF;
    return -1;
}
int _getpid(void) { return 1; }
int _kill(int pid, int signal)
{
    (void)pid; (void)signal;
    errno = EINVAL;
    return -1;
}
void _exit(int status)
{
    (void)status;
    for (;;) { }
}
