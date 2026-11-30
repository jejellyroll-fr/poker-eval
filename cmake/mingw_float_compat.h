/*
 * Force-included into every C file of a MinGW build (see CMakeLists.txt).
 *
 * MinGW implements isfinite/isnan/isinf with a branch that passes the argument
 * to a float helper, so a double argument trips -Werror=float-conversion. The
 * GCC builtins are type-generic and classify the argument in its own type.
 */
#ifndef PE_MINGW_FLOAT_COMPAT_H
#define PE_MINGW_FLOAT_COMPAT_H

#if defined(__MINGW32__) && !defined(__cplusplus) && !defined(__ASSEMBLER__)

#include <math.h>

#undef isfinite
#define isfinite(x) __builtin_isfinite(x)
#undef isnan
#define isnan(x) __builtin_isnan(x)
#undef isinf
#define isinf(x) __builtin_isinf(x)

#endif

#endif /* PE_MINGW_FLOAT_COMPAT_H */
