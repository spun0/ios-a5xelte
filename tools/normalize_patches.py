#!/usr/bin/env python3
"""Recompute hunk line counts in unified diff patches so strict `git apply` accepts them.

usage: normalize_patches.py INDIR OUTDIR

The a5xelte patch series has historical miscounted hunks. blacktop's build.sh
applies patches with `git apply` and silently skips a patch that fails, which
would drop e.g. 0094 (Cortex-A53 codegen) and 0095 (disable PAN). This tool copies
each .patch/.sh from INDIR to OUTDIR and rewrites only the @@ headers of the
.patch files to match the hunk body.
"""
import os, re, shutil, sys

HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')


def normalize(text):
    lines = text.splitlines(keepends=True)
    out = []
    i = 0
    fixed = 0
    while i < len(lines):
        line = lines[i]
        m = HUNK.match(line.rstrip('\r\n'))
        if not m:
            out.append(line)
            i += 1
            continue
        old_start, new_start, tail = m.group(1), m.group(3), m.group(5)
        i += 1
        body = []
        old = new = 0
        while i < len(lines):
            l = lines[i]
            if l.startswith('@@ ') or l.startswith('--- ') or l.startswith('diff '):
                break
            body.append(l)
            if l.startswith('+'):
                new += 1
            elif l.startswith('-'):
                old += 1
            elif l.startswith(' '):
                old += 1
                new += 1
            elif l.startswith('\\'):
                pass
            else:
                # A line without a prefix ends the hunk (malformed patch); stop.
                break
            i += 1
        declared_old = int(m.group(2) or 1)
        declared_new = int(m.group(4) or 1)
        if (declared_old, declared_new) != (old, new):
            fixed += 1
        out.append('@@ -%s,%d +%s,%d @@%s\n' % (old_start, old, new_start, new, tail))
        out.extend(body)
    return ''.join(out), fixed


def main():
    indir, outdir = sys.argv[1:3]
    os.makedirs(outdir, exist_ok=True)
    total = 0
    changed = 0
    for name in sorted(os.listdir(indir)):
        if not (name.endswith('.patch') or name.endswith('.sh')):
            continue
        src = os.path.join(indir, name)
        dst = os.path.join(outdir, name)
        if name.endswith('.patch'):
            raw = open(src, 'rb').read().decode('utf-8', 'surrogateescape')
            new, fixed = normalize(raw.replace('\r\n', '\n'))
            if fixed:
                changed += 1
                total += fixed
                print('%s: %d hunk header(s) fixed' % (name, fixed))
            open(dst, 'wb').write(new.encode('utf-8', 'surrogateescape'))
        elif os.path.abspath(src) != os.path.abspath(dst):
            shutil.copyfile(src, dst)
    print('patches normalized: %d file(s), %d hunk header(s) corrected' % (changed, total))


if __name__ == '__main__':
    main()
