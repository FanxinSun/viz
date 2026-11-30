#!/usr/bin/python3 -I
"""Check text for private content, with the machine's own patterns.

The patterns are not in any repository. They are one Python regular expression
per line in private-patterns.txt in the machine's viz configuration folder
($VIZ_CONFIG_DIR, else $XDG_CONFIG_HOME/viz, else ~/.config/viz).

Standard library only. Started as: /usr/bin/python3 -I tools/check_private.py ...

  --message FILE   every line of a commit message
  --diff           a unified diff on standard input; only added lines
  --tree DIR       every file below DIR except .git (paths, text, PDF text and PDF information)

Output: one line per finding, "<path>:<line>: matches <pattern>", then
"checked <n> file(s), <m> line(s), <b> binary not read: <k> finding(s)".
Exit: 0 no finding, 1 findings, 2 usage error or a required patterns file missing.
"""

import argparse
import os
import re
import subprocess
import sys

PATTERNS_NAME = "private-patterns.txt"
BINARY_SNIFF = 8192


def config_dir():
    d = os.environ.get("VIZ_CONFIG_DIR")
    if d:
        return d
    x = os.environ.get("XDG_CONFIG_HOME")
    if x:
        return os.path.join(x, "viz")
    return os.path.join(os.path.expanduser("~"), ".config", "viz")


def split_lines(text):
    """Lines by newline only (never splitlines(): it also splits at form feeds)."""
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return parts


def decode(data):
    return data.decode("utf-8", errors="replace")


def load_patterns(path):
    """Return a list of (source, compiled). Raises OSError or re.error."""
    with open(path, "rb") as fh:
        text = decode(fh.read())
    pats = []
    for line in split_lines(text):
        line = line.rstrip("\r")
        if line.strip() == "" or line.startswith("#"):
            continue
        pats.append((line, re.compile(line)))
    return pats


class Result:
    def __init__(self):
        self.findings = []
        self.files = 0
        self.lines = 0
        self.binary = 0

    def line_check(self, pats, label, lineno, text):
        for src, rx in pats:
            if rx.search(text):
                self.findings.append("%s:%d: matches %s" % (label, lineno, src))

    def text_check(self, pats, label, text):
        for i, line in enumerate(split_lines(text), 1):
            self.lines += 1
            self.line_check(pats, label, i, line)


def scan_message(pats, path, res):
    with open(path, "rb") as fh:
        text = decode(fh.read())
    res.files += 1
    res.text_check(pats, path, text)


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def diff_path(rest):
    rest = rest.split("\t", 1)[0].strip()
    if len(rest) >= 2 and rest.startswith('"') and rest.endswith('"'):
        rest = rest[1:-1]
    if rest == "/dev/null":
        return None
    if rest.startswith("b/"):
        rest = rest[2:]
    return rest


def scan_diff(pats, text, res):
    """Check the added lines of a unified diff.

    Lines inside a hunk are told apart by the counts of its @@ header, so an
    added line whose text begins with "++" is still checked. Outside a hunk
    (a damaged diff) any line that begins with "+" and not "+++" is checked as
    well, which is the plain rule.
    """
    path = None
    seen = set()
    old_left = new_left = 0
    new_ln = 0
    for raw in text.split("\n"):
        if old_left > 0 or new_left > 0:
            c = raw[:1]
            if c == "+":
                new_left -= 1
                new_ln += 1
                res.lines += 1
                res.line_check(pats, path or "(unknown file)", new_ln, raw[1:])
                continue
            if c == "-":
                old_left -= 1
                continue
            if c == " " or raw == "":
                old_left -= 1
                new_left -= 1
                new_ln += 1
                continue
            if c == "\\":
                continue
            old_left = new_left = 0  # damaged hunk: fall through to the header rules
        if raw.startswith("diff --git"):
            path = None
        elif raw.startswith("+++ "):
            path = diff_path(raw[4:])
            if path is not None and path not in seen:
                seen.add(path)
                res.files += 1
                res.line_check(pats, path, 0, path)  # the file name is a line of its own
        elif raw.startswith("rename to ") or raw.startswith("copy to "):
            name = diff_path(raw.split(" to ", 1)[1])
            res.line_check(pats, name, 0, name)
        elif raw.startswith("Binary files ") and raw.endswith(" differ"):
            name = diff_path(raw[len("Binary files "):-len(" differ")].rsplit(" and ", 1)[-1])
            if name is not None:
                res.line_check(pats, name, 0, name)
        elif raw.startswith("--- "):
            pass
        elif raw.startswith("@@"):
            m = HUNK.match(raw)
            if m:
                old_left = int(m.group(2)) if m.group(2) is not None else 1
                new_left = int(m.group(4)) if m.group(4) is not None else 1
                new_ln = int(m.group(3)) - 1
        elif raw.startswith("+") and not raw.startswith("+++"):
            res.lines += 1
            res.line_check(pats, path or "(unknown file)", 0, raw[1:])


def pdf_tool(cmd, path):
    """Run a poppler tool on a PDF. Return (text, error); error is None when it worked."""
    name = cmd[0]
    try:
        p = subprocess.run(cmd + [path] + (["-"] if name == "pdftotext" else []),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        return None, "%s is not available (%s)" % (name, e.strerror)
    if p.returncode != 0:
        msg = decode(p.stderr).strip().replace("\n", " ")[:120]
        return None, "%s failed with exit %d: %s" % (name, p.returncode, msg)
    return decode(p.stdout), None


def scan_tree(pats, root, res):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != ".git")
        for name in sorted(filenames):
            if name == ".git":
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            res.files += 1
            res.line_check(pats, rel, 0, rel)  # the path is a line of its own
            if os.path.islink(full):
                res.lines += 1
                res.line_check(pats, rel, 1, os.readlink(full))  # the target, never read through
                continue
            if name.lower().endswith(".pdf"):
                # the text, then the document information (Title, Author, Subject, Keywords, Creator ...)
                for cmd in (["pdftotext", "-layout"], ["pdfinfo"]):
                    text, err = pdf_tool(cmd, full)
                    if err:
                        res.findings.append("%s:0: %s" % (rel, err))
                    else:
                        res.text_check(pats, rel, text)
                continue
            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError as e:
                res.findings.append("%s:0: cannot read (%s)" % (rel, e.strerror))
                continue
            if b"\0" in data[:BINARY_SNIFF]:
                res.binary += 1
                continue
            res.text_check(pats, rel, decode(data))
        # a symlink to a folder is listed in dirnames and not followed: check it as a path
        for d in list(dirnames):
            full = os.path.join(dirpath, d)
            if os.path.islink(full):
                dirnames.remove(d)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                res.files += 1
                res.line_check(pats, rel, 0, rel)
                res.lines += 1
                res.line_check(pats, rel, 1, os.readlink(full))


def main(argv):
    ap = argparse.ArgumentParser(prog="check_private.py",
                                 description="Check text for private content with the machine's patterns.")
    ap.add_argument("--patterns", metavar="FILE",
                    help="patterns file (default: private-patterns.txt in the viz configuration folder)")
    ap.add_argument("--require-patterns", action="store_true",
                    help="exit 2 instead of 0 when the patterns file is missing or holds no pattern")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--message", metavar="FILE", help="check every line of a commit message file")
    g.add_argument("--diff", action="store_true", help="check the added lines of a unified diff on standard input")
    g.add_argument("--tree", metavar="DIR", help="check every file below DIR except .git")
    args = ap.parse_args(argv)

    ppath = args.patterns or os.path.join(config_dir(), PATTERNS_NAME)
    if not os.path.isfile(ppath):
        msg = "check_private: no patterns file at %s: nothing is checked" % ppath
        if args.require_patterns:
            print(msg, file=sys.stderr)
            return 2
        print(msg)
        return 0
    try:
        pats = load_patterns(ppath)
    except re.error as e:
        print("check_private: bad regular expression in %s: %s" % (ppath, e), file=sys.stderr)
        return 2
    except OSError as e:
        print("check_private: cannot read %s: %s" % (ppath, e.strerror), file=sys.stderr)
        return 2
    if not pats and args.require_patterns:
        print("check_private: %s holds no pattern: refusing to call anything clean" % ppath, file=sys.stderr)
        return 2

    res = Result()
    try:
        if args.message is not None:
            scan_message(pats, args.message, res)
        elif args.diff:
            scan_diff(pats, decode(sys.stdin.buffer.read()), res)
        else:
            if not os.path.isdir(args.tree):
                print("check_private: %s is not a folder" % args.tree, file=sys.stderr)
                return 2
            scan_tree(pats, args.tree, res)
    except OSError as e:
        print("check_private: %s: %s" % (e.filename, e.strerror), file=sys.stderr)
        return 2

    for f in res.findings:
        print(f)
    print("checked %d file(s), %d line(s), %d binary not read: %d finding(s)"
          % (res.files, res.lines, res.binary, len(res.findings)))
    return 1 if res.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
