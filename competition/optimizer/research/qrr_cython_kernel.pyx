# cython: boundscheck=False, wraparound=False, initializedcheck=False, cdivision=True, language_level=3
"""Exact 128-bit phase signature kernel for the standalone QRR benchmark."""
from libc.stdint cimport uint64_t

def signature(int[:] op, int[:] a, int[:] b, int[:] c, uint64_t[:] hi, uint64_t[:] lo, int width):
    cdef Py_ssize_t n = op.shape[0], k
    cdef unsigned int v, original, x, y
    cdef uint64_t ph, pl, old
    cdef int typ, qa, qb, qc
    cdef list result = []
    if width < 0 or width > 10:
        raise ValueError('width must be 0..10')
    for original in range(1 << width):
        v = original
        ph = 0
        pl = 0
        for k in range(n):
            typ = op[k]; qa = a[k]; qb = b[k]; qc = c[k]
            if typ == 1:
                v ^= 1 << qa
            elif typ == 2:
                v ^= ((v >> qa) & 1) << qb
            elif typ == 3:
                v ^= (((v >> qa) & 1) & ((v >> qb) & 1)) << qc
            elif typ == 4:
                x = (v >> qa) & 1; y = (v >> qb) & 1
                if x != y: v ^= (1 << qa) | (1 << qb)
            elif typ == 5:
                if (v >> qa) & 1:
                    x = (v >> qb) & 1; y = (v >> qc) & 1
                    if x != y: v ^= (1 << qb) | (1 << qc)
            elif typ == 6:
                if ((v >> qa) & 1) and (qb < 0 or ((v >> qb) & 1)) and (qc < 0 or ((v >> qc) & 1)):
                    old = pl
                    pl += lo[k]
                    ph += hi[k] + <uint64_t>(pl < old)
            elif typ == 7:
                if (v >> qa) & 1:
                    old = pl
                    pl += lo[k]
                    ph += hi[k] + <uint64_t>(pl < old)
            else:
                raise ValueError('unsupported opcode')
        result.append((v, (int(ph) << 64) | int(pl)))
    return tuple(result)
