/* The little of Microsoft's C start-up a Blood program needs, so EDITH's Windows build
   doesn't require Visual Studio. The C runtime itself (ucrt) is part of Windows 10/11. */
typedef unsigned long long u64;
int _fltused = 0x9875;
unsigned long _tls_index = 0;
#pragma section(".tls", read, write)
#pragma section(".tls$ZZZ", read, write)
#pragma section(".CRT$XLA", read)
#pragma section(".CRT$XLZ", read)
#pragma section(".CRT$XCA", read)
#pragma section(".CRT$XCZ", read)
#pragma section(".CRT$XIA", read)
#pragma section(".CRT$XIZ", read)
__declspec(allocate(".tls")) char _tls_start = 0;
__declspec(allocate(".tls$ZZZ")) char _tls_end = 0;
typedef void (__stdcall *tls_cb)(void *, unsigned long, void *);
typedef void (__cdecl *init_fn)(void);
typedef int (__cdecl *init_int)(void);
__declspec(allocate(".CRT$XLA")) tls_cb __xl_a = 0;
__declspec(allocate(".CRT$XLZ")) tls_cb __xl_z = 0;
__declspec(allocate(".CRT$XCA")) init_fn __xc_a = 0;
__declspec(allocate(".CRT$XCZ")) init_fn __xc_z = 0;
__declspec(allocate(".CRT$XIA")) init_int __xi_a = 0;
__declspec(allocate(".CRT$XIZ")) init_int __xi_z = 0;
#pragma comment(linker, "/merge:.CRT=.rdata")
#pragma const_seg(".rdata$T")
struct tls_dir { u64 start, end, index, callbacks; unsigned zero, flags; };
extern const struct tls_dir _tls_used;
const struct tls_dir _tls_used = {
    (u64)&_tls_start, (u64)&_tls_end, (u64)&_tls_index, (u64)(&__xl_a + 1), 0, 0};
#pragma const_seg()

int main(int, char **, char **);
__declspec(dllimport) void exit(int);
__declspec(dllimport) int _configure_narrow_argv(int);
__declspec(dllimport) int _initialize_narrow_environment(void);
__declspec(dllimport) char **_get_initial_narrow_environment(void);
__declspec(dllimport) int *__p___argc(void);
__declspec(dllimport) char ***__p___argv(void);
__declspec(dllimport) void _set_app_type(int);
void mainCRTStartup(void) {
    _set_app_type(1);
    _configure_narrow_argv(1);
    _initialize_narrow_environment();
    for (init_int *f = &__xi_a + 1; f < &__xi_z; f++) if (*f) (*f)();
    for (init_fn *f = &__xc_a + 1; f < &__xc_z; f++) if (*f) (*f)();
    exit(main(*__p___argc(), *__p___argv(), _get_initial_narrow_environment()));
}
