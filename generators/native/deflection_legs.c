/*
 * Light deflection and aberration by the IAU SOFA library, for a source at a finite distance: a driver that hands
 * each request's arguments to the library's routines and writes back every double they return. It does no
 * arithmetic of its own: every number it writes is one a routine returned, or, for a request with no deflector, the
 * direction it was given.
 *
 * This program uses routines and computations provided by SOFA under license; it does not itself constitute
 * software provided by and/or endorsed by SOFA. It contains no SOFA source code: it calls the library's routines,
 * unmodified, from a library built from SOFA's own distribution, and writes their results down.
 *
 * Input (stdin): one request per line, every number the 16 lowercase hex digits of its IEEE-754 double:
 *   D <id> <p0 p1 p2> <n> then n times: <bm> <q0 q1 q2> <e0 e1 e2> <em> <dlim>
 *       iauLd once per deflector, in the order given: the first call takes p, each later call the direction the
 *       call before it returned. bm is the deflector's mass (solar masses), q the unit direction body -> source,
 *       e the unit direction body -> observer, em the body-observer distance (au), dlim the deflection limiter.
 *   A <id> <pnat0 pnat1 pnat2> <v0 v1 v2> <s> <bm1>
 *       one iauAb call: pnat the direction handed in, v the observer's barycentric velocity in units of c, s the
 *       Sun-observer distance (au), bm1 the reciprocal Lorentz factor.
 * <id> is an integer, written back as given.
 * Output (stdout): a first line "V deflection_legs 2", then per request one line:
 *   N <id> <the direction the last iauLd returned, 3>      (p itself where n = 0)
 *   P <id> <the direction iauAb returned, 3>
 * A line "E <reason>" and a non-zero exit on any failure.
 */

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sofa.h"

#define MAX_BODIES 16

static int read_double(double *out) {
    char text[32];
    if (scanf("%31s", text) != 1 || strlen(text) != 16) return 0;
    uint64_t word = 0;
    for (int k = 0; k < 16; k++) {
        char c = text[k];
        int v;
        if (c >= '0' && c <= '9') v = c - '0';
        else if (c >= 'a' && c <= 'f') v = 10 + c - 'a';
        else return 0;
        word = (word << 4) | (uint64_t)v;
    }
    memcpy(out, &word, sizeof word);
    return 1;
}

static int read_vector(double out[3]) {
    return read_double(&out[0]) && read_double(&out[1]) && read_double(&out[2]);
}

static void write_vector(const double x[3]) {
    for (int k = 0; k < 3; k++) {
        uint64_t word;
        memcpy(&word, &x[k], sizeof word);
        printf(" %016" PRIx64, word);
    }
}

int main(void) {
    char tag[4];
    printf("V deflection_legs 2\n");
    while (scanf("%3s", tag) == 1) {
        long id;
        if (scanf("%ld", &id) != 1) {
            printf("E a request with no id\n");
            return 2;
        }
        if (strcmp(tag, "D") == 0) {
            int n;
            double direction[3];
            if (!read_vector(direction) || scanf("%d", &n) != 1 || n < 0 || n > MAX_BODIES) {
                printf("E request %ld (D) does not parse\n", id);
                return 3;
            }
            for (int k = 0; k < n; k++) {
                double bm, q[3], e[3], em, dlim, out[3];
                if (!read_double(&bm) || !read_vector(q) || !read_vector(e) || !read_double(&em) ||
                    !read_double(&dlim)) {
                    printf("E deflector %d of request %ld does not parse\n", k, id);
                    return 4;
                }
                iauLd(bm, direction, q, e, em, dlim, out);
                memcpy(direction, out, sizeof direction);
            }
            printf("N %ld", id);
            write_vector(direction);
            printf("\n");
        } else if (strcmp(tag, "A") == 0) {
            double pnat[3], v[3], s, bm1, ppr[3];
            if (!read_vector(pnat) || !read_vector(v) || !read_double(&s) || !read_double(&bm1)) {
                printf("E request %ld (A) does not parse\n", id);
                return 5;
            }
            iauAb(pnat, v, s, bm1, ppr);
            printf("P %ld", id);
            write_vector(ppr);
            printf("\n");
        } else {
            printf("E an unknown request %s\n", tag);
            return 6;
        }
    }
    return 0;
}
