/*
 * Greenwich sidereal time by the International Astronomical Union's standard models, as computed by the IAU SOFA
 * library, at a two-part UT1 and a two-part TT handed in: a driver that passes each given pair to the library and
 * writes back every double it returns.
 *
 * This program uses routines and computations provided by SOFA under license; it does not itself constitute
 * software provided by and/or endorsed by SOFA. It contains no SOFA source code: it calls the library's routines,
 * unmodified, from a library built from SOFA's own distribution, and writes their results down.
 *
 * Input (stdin): one line per pair, "<ut1a> <ut1b> <tta> <ttb>", each the 16 lowercase hex digits of an IEEE-754
 * double.
 * Output (stdout): a first line "V sidereal_time_at 1", then per input line one line
 *   T <ut1a> <ut1b> <tta> <ttb> <gst06a> <era00> <gmst06> <ee06a>
 * every value as the 16 hex digits of its double, in that order, where:
 *   gst06a = iauGst06a(ut1a, ut1b, tta, ttb)   (radians)
 *   era00  = iauEra00(ut1a, ut1b)              (radians)
 *   gmst06 = iauGmst06(ut1a, ut1b, tta, ttb)   (radians)
 *   ee06a  = iauEe06a(tta, ttb)                (radians)
 * ⛔ The arguments are the caller's, in the order given: no conversion between time scales is made here.
 * A line "E <reason>" and a non-zero exit on any failure.
 */

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sofa.h"

static int parse_hex_double(const char *text, double *out) {
    uint64_t word = 0;
    if (strlen(text) != 16) return 0;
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

static void write_double(double x) {
    uint64_t word;
    memcpy(&word, &x, sizeof word);
    printf(" %016" PRIx64, word);
}

int main(void) {
    char line[256];
    printf("V sidereal_time_at 1\n");
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\r\n")] = '\0';
        if (line[0] == '\0') continue;
        char text[4][64], extra[2];
        if (sscanf(line, "%63s %63s %63s %63s %1s", text[0], text[1], text[2], text[3], extra) != 4) {
            printf("E not four bit patterns: %s\n", line);
            return 2;
        }
        double v[4];
        for (int k = 0; k < 4; k++) {
            if (!parse_hex_double(text[k], &v[k])) {
                printf("E not a double's bit pattern: %s\n", line);
                return 2;
            }
        }
        double gst = iauGst06a(v[0], v[1], v[2], v[3]);
        double era = iauEra00(v[0], v[1]);
        double gmst = iauGmst06(v[0], v[1], v[2], v[3]);
        double ee = iauEe06a(v[2], v[3]);
        printf("T");
        for (int k = 0; k < 4; k++) write_double(v[k]);
        write_double(gst);
        write_double(era);
        write_double(gmst);
        write_double(ee);
        printf("\n");
    }
    return 0;
}
