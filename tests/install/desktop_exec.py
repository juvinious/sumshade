#!/usr/bin/env python3
"""Print the argv of a desktop entry's Exec key, NUL-separated.

Implements the Desktop Entry Specification independently of the installer:
string-value unescaping, %-field codes, then quoting rules for arguments.
Exits non-zero for malformed values instead of guessing.
"""
import sys

RESERVED = set(' \t\n"\'\\><~|&;$*?#()`')


def unescape_string(value):
    out, i = [], 0
    while i < len(value):
        c = value[i]
        if c == '\\':
            if i + 1 >= len(value):
                raise ValueError('trailing backslash')
            n = value[i + 1]
            mapping = {'s': ' ', 'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}
            if n not in mapping:
                raise ValueError(f'unknown string escape \\{n}')
            out.append(mapping[n])
            i += 2
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def split_exec(value):
    args, cur, have, i = [], [], False, 0
    while i < len(value):
        c = value[i]
        if c == ' ':
            if have:
                args.append(''.join(cur))
                cur, have = [], False
            i += 1
        elif c == '"':
            have = True
            i += 1
            while True:
                if i >= len(value):
                    raise ValueError('unterminated quote')
                c = value[i]
                if c == '"':
                    i += 1
                    break
                if c == '\\':
                    if i + 1 >= len(value) or value[i + 1] not in '"`$\\':
                        raise ValueError('invalid escape inside quotes')
                    cur.append(value[i + 1])
                    i += 2
                    continue
                cur.append(c)
                i += 1
        else:
            if c in RESERVED:
                raise ValueError(f'unquoted reserved character {c!r}')
            have = True
            cur.append(c)
            i += 1
    if have:
        args.append(''.join(cur))
    return args


def expand_fields(args):
    out = []
    for a in args:
        res, i = [], 0
        while i < len(a):
            if a[i] == '%':
                if i + 1 >= len(a):
                    raise ValueError('dangling %')
                code = a[i + 1]
                if code == '%':
                    res.append('%')
                elif code in 'fFuUick':
                    pass  # No files, URLs, icon or location supplied.
                else:
                    raise ValueError(f'invalid field code %{code}')
                i += 2
            else:
                res.append(a[i])
                i += 1
        out.append(''.join(res))
    return out


def main():
    path = sys.argv[1]
    group, exec_value = None, None
    with open(path, encoding='utf-8') as f:
        for line in f.read().split('\n'):
            if line.startswith('['):
                group = line
            elif group == '[Desktop Entry]' and line.startswith('Exec='):
                if exec_value is not None:
                    raise SystemExit('duplicate Exec key')
                exec_value = line[len('Exec='):]
    if exec_value is None:
        raise SystemExit('no Exec key in [Desktop Entry]')
    argv = expand_fields(split_exec(unescape_string(exec_value)))
    sys.stdout.write('\0'.join(argv))


if __name__ == '__main__':
    main()
