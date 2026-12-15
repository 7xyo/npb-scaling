#ifndef NPB_RUNTIME_H
#define NPB_RUNTIME_H

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static inline void npb_file_error(const char *path)
{
    fprintf(stderr, "Cannot read or write benchmark data: %s\n", path);
    exit(EXIT_FAILURE);
}

static inline FILE *npb_file(const char *path, const char *mode)
{
    FILE *file = fopen(path, mode);
    if (!file) npb_file_error(path);
    return file;
}

static inline int npb_size_arg(int argc, char **argv, const char *option,
                               int default_size, int minimum, int maximum)
{
    if (argc == 1) return default_size;
    if (argc == 3 && strcmp(argv[1], option) == 0 &&
        argv[2][0] >= '0' && argv[2][0] <= '9') {
        char *end;
        errno = 0;
        long size = strtol(argv[2], &end, 10);
        if (!errno && *end == '\0' && size >= minimum && size <= maximum)
            return (int)size;
    }
    fprintf(stderr, "Expected %s with a value from %d to %d\n", option, minimum, maximum);
    exit(EXIT_FAILURE);
}

static inline void *npb_array(size_t count, size_t element_size, const char *name)
{
    void *array = count <= SIZE_MAX / element_size ? calloc(count, element_size) : NULL;
    if (!array) {
        fprintf(stderr, "Cannot allocate benchmark array %s\n", name);
        exit(EXIT_FAILURE);
    }
    return array;
}

#endif
