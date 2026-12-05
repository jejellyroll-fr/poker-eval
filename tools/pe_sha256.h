#ifndef PE_SHA256_H
#define PE_SHA256_H

#include <stddef.h>

/* Writes "sha256:" plus 64 lowercase hex digits and a trailing NUL. */
int pe_sha256_file(const char *path, char out_hash[72]);
int pe_sha256_bytes(const void *data, size_t size, char out_hash[72]);

#endif
