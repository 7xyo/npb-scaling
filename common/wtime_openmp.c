#include <omp.h>
#include "wtime.h"

void wtime(double *seconds)
{
    *seconds = omp_get_wtime();
}
