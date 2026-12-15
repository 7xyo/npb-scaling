/*--------------------------------------------------------------------
c---------------------------------------------------------------------
c
c  header.h
c
c---------------------------------------------------------------------
c-------------------------------------------------------------------*/
 

/*--------------------------------------------------------------------
c The following include file is generated automatically by the
c "setparams" utility. It defines 
c      maxcells:      the square root of the maximum number of processors
c      problem_size:  12, 64, 102, 162 (for class T, A, B, C)
c      dt_default:    default time step for this problem size if no
c                     config file
c      niter_default: default number of iterations for this problem size
--------------------------------------------------------------------*/

#include "npbparams.h"

#define	AA		0
#define BB		1
#define CC		2
#define	BLOCK_SIZE	5

/* COMMON block: global */
static int grid_points[3];	/* grid_ponts(1:3) */

/* COMMON block: constants */
static double tx1, tx2, tx3, ty1, ty2, ty3, tz1, tz2, tz3;
static double dx1, dx2, dx3, dx4, dx5;
static double dy1, dy2, dy3, dy4, dy5;
static double dz1, dz2, dz3, dz4, dz5;
static double dssp, dt;
static double ce[5][13];	/* ce(5,13) */
static double dxmax, dymax, dzmax;
static double xxcon1, xxcon2, xxcon3, xxcon4, xxcon5;
static double dx1tx1, dx2tx1, dx3tx1, dx4tx1, dx5tx1;
static double yycon1, yycon2, yycon3, yycon4, yycon5;
static double dy1ty1, dy2ty1, dy3ty1, dy4ty1, dy5ty1;
static double zzcon1, zzcon2, zzcon3, zzcon4, zzcon5;
static double dz1tz1, dz2tz1, dz3tz1, dz4tz1, dz5tz1;
static double dnxm1, dnym1, dnzm1, c1c2, c1c5, c3c4, c1345;
static double conz1, c1, c2, c3, c4, c5, c4dssp, c5dssp, dtdssp;
static double dttx1, dttx2, dtty1, dtty2, dttz1, dttz2;
static double c2dttx1, c2dtty1, c2dttz1, comz1, comz4, comz5, comz6;
static double c3c4tx3, c3c4ty3, c3c4tz3, c2iv, con43, con16;

#ifdef NPB_PACKAGED
/* Runtime dimensions retain the padding used by the fixed-size build. */
static int extent;
static size_t even, odd;
#define IMAX extent
static double *us_storage, *vs_storage, *ws_storage, *qs_storage, *rho_i_storage, *square_storage, *forcing_storage, *u_storage, *rhs_storage, *lhs_storage, *fjac_storage, *njac_storage;
static double *scratch_storage;

static void allocate_fields(int cpu_solve, int calculate_rhs)
{
  extent = max(grid_points[0], max(grid_points[1], grid_points[2]));
  size_t side = (size_t)extent + 2;
  if (side > SIZE_MAX / sizeof(double) / 150 / side / side) {
    fprintf(stderr, "BT grid exceeds the addressable array size\n");
    exit(EXIT_FAILURE);
  }
  even = (size_t)extent / 2 * 2 + 1;
  odd = ((size_t)extent + 1) / 2 * 2 + 1;

  forcing_storage = npb_array(even * even * even * 6, sizeof(double), "forcing");
  u_storage = npb_array(odd * odd * odd * 5, sizeof(double), "u");
  if (calculate_rhs) {
    us_storage = npb_array(even * even * even, sizeof(double), "us");
    vs_storage = npb_array(even * even * even, sizeof(double), "vs");
    ws_storage = npb_array(even * even * even, sizeof(double), "ws");
    qs_storage = npb_array(even * even * even, sizeof(double), "qs");
    rho_i_storage = npb_array(even * even * even, sizeof(double), "rho_i");
    square_storage = npb_array(even * even * even, sizeof(double), "square");
    rhs_storage = npb_array(even * even * even * 5, sizeof(double), "rhs");
  }
  if (cpu_solve) {
    lhs_storage = npb_array(even * even * even * 3 * 5 * 5, sizeof(double), "lhs");
    fjac_storage = npb_array(even * even * extent * 5 * 5, sizeof(double), "fjac");
    njac_storage = npb_array(even * even * extent * 5 * 5, sizeof(double), "njac");
  }
  scratch_storage = npb_array(omp_get_max_threads(),
                              (size_t)extent * 12 * sizeof(double), "BT scratch");
}
#else
#define	IMAX	PROBLEM_SIZE
#define	JMAX	PROBLEM_SIZE
#define	KMAX	PROBLEM_SIZE

/*
c   to improve cache performance, grid dimensions padded by 1 
c   for even number sizes only.
*/

/* COMMON block: fields */
static double us[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1];
static double vs[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1];
static double ws[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1];
static double qs[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1];
static double rho_i[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1];
static double square[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1];
static double forcing[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1][5+1];
static double u[(IMAX+1)/2*2+1][(JMAX+1)/2*2+1][(KMAX+1)/2*2+1][5];
static double rhs[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1][5];
static double lhs[IMAX/2*2+1][JMAX/2*2+1][KMAX/2*2+1][3][5][5];

/* COMMON block: work_1d */
static double cuf[PROBLEM_SIZE];
static double q[PROBLEM_SIZE];
static double ue[PROBLEM_SIZE][5];
static double buf[PROBLEM_SIZE][5];
#pragma omp threadprivate(cuf, q, ue, buf)

/*
c   to improve cache performance, grid dimensions (first two for these
c   to arrays) padded by 1 for even number sizes only.
*/

/* COMMON block: work_lhs */
static double fjac[IMAX/2*2+1][JMAX/2*2+1][KMAX-1+1][5][5];
/* fjac(5, 5, 0:IMAX/2*2, 0:JMAX/2*2, 0:KMAX-1) */
static double njac[IMAX/2*2+1][JMAX/2*2+1][KMAX-1+1][5][5];
/* njac(5, 5, 0:IMAX/2*2, 0:JMAX/2*2, 0:KMAX-1) */
#endif
