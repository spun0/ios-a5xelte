#!/usr/bin/env python3
"""Apply the repo's xnu/patches series to an xnu tree (CI replacement for build.sh's git apply).

Same algorithm as tools/a5xelte-apply-patches.py:
  1. rewrite a/xnu/ -> a/ and b/xnu/ -> b/
  2. try `git apply --recount --unidiff-zero`
  3. fall back to a Python applier that ignores blank-only context drift and
     short/miscounted hunks, requiring exact nonblank context lines.

usage: apply_patches.py XNU_DIR PATCHES_DIR [FIRST [LAST]]
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def fallback(root, text):
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        if not lines[i].startswith('--- '):
            i += 1
            continue
        new = lines[i + 1][4:].strip().split('\t')[0]
        i += 2
        if not new.startswith('b/'):
            raise ValueError('only bounded source additions/changes are supported')
        path = root / new[2:]
        if not path.resolve().is_relative_to(root):
            raise ValueError('patch path escapes the source root')
        buf = (open(path, encoding='utf-8', errors='surrogateescape').read().splitlines(keepends=True)
               if path.exists() else [])
        shift = 0
        while i < len(lines) and not lines[i].startswith('--- '):
            if not lines[i].startswith('@@ '):
                i += 1
                continue
            oldline = int(re.match(r'@@ -(\d+)', lines[i])[1])
            i += 1
            ops = []
            while i < len(lines) and not lines[i].startswith(('@@ ', '--- ')):
                line = lines[i]
                i += 1
                if line.startswith((' ', '+', '-')):
                    ops.append((line[0], line[1:]))
            before = [value for op, value in ops if op != '+']
            after = [value for op, value in ops if op != '-']
            if not before:
                index = max(0, oldline + shift)
                if index > len(buf):
                    raise ValueError('context-free insertion exceeds source length')
                buf[index:index] = after
                shift += len(after)
                continue
            wanted = [line for line in before if line.strip()]
            have = [(index, line) for index, line in enumerate(buf) if line.strip()]
            matches = [have[index][0] for index in range(len(have) - len(wanted) + 1)
                       if [line for _, line in have[index:index + len(wanted)]] == wanted]
            expected = oldline - 1 + shift
            if not matches:
                raise ValueError(f'missing exact nonblank context: {new}:{oldline}')
            ranked = sorted(matches, key=lambda index: abs(index - expected))
            if len(ranked) > 1 and (abs(ranked[0] - expected) > 32 or
                    abs(ranked[0] - expected) == abs(ranked[1] - expected)):
                raise ValueError(f'ambiguous nonblank context: {new}:{oldline}')
            start = ranked[0]
            cursor = start
            result = []
            for op, line in ops:
                if op == '+':
                    result.append(line)
                    continue
                if line.strip():
                    while cursor < len(buf) and not buf[cursor].strip():
                        result.append(buf[cursor])
                        cursor += 1
                    if cursor >= len(buf) or buf[cursor] != line:
                        raise ValueError('nonblank context changed during patch application')
                    if op == ' ':
                        result.append(buf[cursor])
                    cursor += 1
                elif cursor < len(buf) and not buf[cursor].strip():
                    if op == ' ':
                        result.append(buf[cursor])
                    cursor += 1
            buf[start:cursor] = result
            shift = start + len(result) - (oldline - 1 + len(before))
        path.parent.mkdir(parents=True, exist_ok=True)
        open(path, 'w', encoding='utf-8', errors='surrogateescape', newline='').write(''.join(buf))


def main():
    root = Path(sys.argv[1]).resolve(strict=True)
    patches_dir = Path(sys.argv[2]).resolve(strict=True)
    first = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    last = int(sys.argv[4]) if len(sys.argv) > 4 else 9999
    patches = sorted(p for p in patches_dir.glob('*.patch')
                     if re.fullmatch(r'\d{4}-.+\.patch', p.name)
                     and first <= int(p.name[:4]) <= last)
    git_ok = fb_ok = failed = 0
    with tempfile.TemporaryDirectory(prefix='a5-patch-') as tmp:
        current = Path(tmp) / 'current.patch'
        for patch in patches:
            text = patch.read_bytes().decode('utf-8', 'surrogateescape').replace('a/xnu/', 'a/').replace('b/xnu/', 'b/')
            for destination in re.findall(r'^\+\+\+ (\S+)', text, re.MULTILINE):
                if not destination.startswith('b/') or \
                        not (root / destination[2:]).resolve().is_relative_to(root):
                    raise ValueError('patch destination escapes the source root')
            current.write_bytes(text.encode('utf-8', 'surrogateescape'))
            command = ['git', 'apply', '--recount', '--unidiff-zero']
            check = subprocess.run(command + ['--check', str(current)], cwd=root,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if check.returncode == 0:
                subprocess.run(command + [str(current)], cwd=root, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                git_ok += 1
                continue
            try:
                fallback(root, text)
                fb_ok += 1
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print('FAIL %s: %s' % (patch.name, exc))
    print('applied: git=%d fallback=%d failed=%d total=%d' % (git_ok, fb_ok, failed, len(patches)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
