# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""Minimal Code 128 (code set B, code set C for runs of digits) rendered as inline SVG. No dependencies."""
PATTERNS = [
    "11011001100", "11001101100", "11001100110", "10010011000", "10010001100", "10001001100", "10011001000", "10011000100",
    "10001100100", "11001001000", "11001000100", "11000100100", "10110011100", "10011011100", "10011001110", "10111001100",
    "10011101100", "10011100110", "11001110010", "11001011100", "11001001110", "11011100100", "11001110100", "11101101110",
    "11101001100", "11100101100", "11100100110", "11101100100", "11100110100", "11100110010", "11011011000", "11011000110",
    "11000110110", "10100011000", "10001011000", "10001000110", "10110001000", "10001101000", "10001100010", "11010001000",
    "11000101000", "11000100010", "10110111000", "10110001110", "10001101110", "10111011000", "10111000110", "10001110110",
    "11101110110", "11010001110", "11000101110", "11011101000", "11011100010", "11011101110", "11101011000", "11101000110",
    "11100010110", "11101101000", "11101100010", "11100011010", "11101111010", "11001000010", "11110001010", "10100110000",
    "10100001100", "10010110000", "10010000110", "10000101100", "10000100110", "10110010000", "10110000100", "10011010000",
    "10011000010", "10000110100", "10000110010", "11000010010", "11001010000", "11110111010", "11000010100", "10001111010",
    "10100111100", "10010111100", "10010011110", "10111100100", "10011110100", "10011110010", "11110100100", "11110010100",
    "11110010010", "11011011110", "11011110110", "11110110110", "10101111000", "10100011110", "10001011110", "10111101000",
    "10111100010", "11110101000", "11110100010", "10111011110", "10111101110", "11101011110", "11110101110", "11010000100",
    "11010010000", "11010011100",
]
STOP = "1100011101011"   # stop symbol plus the 2-module termination bar
START_B, START_C, CODE_B, CODE_C = 104, 105, 100, 99

def encode(data):
    """Symbol values (start .. check digit) for printable ASCII data."""
    if not data or any(not (32 <= ord(ch) <= 126) for ch in data):
        raise ValueError("Code 128 B needs printable ASCII")
    vals, i, cur = [], 0, None
    while i < len(data):
        j = i
        while j < len(data) and data[j].isdigit(): j += 1
        run = j - i
        if run >= 4 and (cur == "C" or run >= 6 or i == 0 or j == len(data)):
            run -= run % 2
            if cur != "C":
                vals.append(START_C if cur is None else CODE_C); cur = "C"
            for k in range(i, i + run, 2): vals.append(int(data[k:k + 2]))
            i += run
            continue
        if cur != "B":
            vals.append(START_B if cur is None else CODE_B); cur = "B"
        vals.append(ord(data[i]) - 32); i += 1
    chk = (vals[0] + sum(n * v for n, v in enumerate(vals[1:], 1))) % 103
    return vals + [chk]

def modules(data):
    return "".join(PATTERNS[v] for v in encode(data)) + STOP

def svg(data, height=26, quiet=10, color="#0B1220"):
    """One SVG unit per module; scales to its container width."""
    m = modules(data); n = len(m) + 2 * quiet
    rects, x = [], 0
    while x < len(m):
        if m[x] == "1":
            w = 1
            while x + w < len(m) and m[x + w] == "1": w += 1
            rects.append("<rect x='%d' y='0' width='%d' height='%d'/>" % (x + quiet, w, height)); x += w
        else:
            x += 1
    return ("<svg xmlns='http://www.w3.org/2000/svg' class='bc' viewBox='0 0 %d %d' preserveAspectRatio='none' "
            "shape-rendering='crispEdges'><rect width='%d' height='%d' fill='#fff'/><g fill='%s'>%s</g></svg>"
            % (n, height, n, height, color, "".join(rects)))

def svg_vertical(data, bar_in=0.40, module_in=0.0115, quiet=10, color="#0B1220"):
    """Barcode turned 90 degrees (read top to bottom) at a fixed physical module size, for the page margin.
       0.0115 in per module is about 0.29 mm, a comfortable size for handheld scanners."""
    m = modules(data); n = len(m) + 2 * quiet; W = 30
    rects, y = [], 0
    while y < len(m):
        if m[y] == "1":
            h = 1
            while y + h < len(m) and m[y + h] == "1": h += 1
            rects.append("<rect x='0' y='%d' width='%d' height='%d'/>" % (y + quiet, W, h)); y += h
        else:
            y += 1
    return ("<svg xmlns='http://www.w3.org/2000/svg' class='bcv' width='%.3fin' height='%.3fin' viewBox='0 0 %d %d' "
            "preserveAspectRatio='none' shape-rendering='crispEdges'><rect width='%d' height='%d' fill='#fff'/>"
            "<g fill='%s'>%s</g></svg>" % (bar_in, n * module_in, W, n, W, n, color, "".join(rects)))


def svg_fixed(data, module_in=0.0115, bar_in=0.24, quiet=10, color="#0B1220", extra_in=0.0):
    """extra_in widens the whole symbol by that many inches by enlarging every module equally (stays valid Code 128)."""
    if extra_in:
        n0 = len(modules(data)) + 2 * quiet
        module_in = (n0 * module_in + extra_in) / n0
    """Horizontal barcode at a fixed physical module size (0.0115 in, about 0.29 mm), for the report header."""
    m = modules(data); n = len(m) + 2 * quiet; H = 30
    rects, x = [], 0
    while x < len(m):
        if m[x] == "1":
            w = 1
            while x + w < len(m) and m[x + w] == "1": w += 1
            rects.append("<rect x='%d' y='0' width='%d' height='%d'/>" % (x + quiet, w, H)); x += w
        else:
            x += 1
    return ("<svg xmlns='http://www.w3.org/2000/svg' class='bch' width='%.3fin' height='%.3fin' viewBox='0 0 %d %d' "
            "preserveAspectRatio='none' shape-rendering='crispEdges'><rect width='%d' height='%d' fill='#fff'/>"
            "<g fill='%s'>%s</g></svg>") % (n * module_in, bar_in, n, H, n, H, color, "".join(rects))
