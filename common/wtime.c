#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "wtime.h"
#include <stdlib.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#endif

void wtime(double *t)
{
#ifdef _WIN32
  LARGE_INTEGER count, frequency;
  if (!QueryPerformanceFrequency(&frequency) || !QueryPerformanceCounter(&count)) abort();
  *t = (double)count.QuadPart / frequency.QuadPart;
#else
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) abort();
  *t = (double)now.tv_sec + 1.0e-9 * now.tv_nsec;
#endif
}
