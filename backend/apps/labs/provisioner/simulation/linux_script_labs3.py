"""Shell-scripting labs 18-24 (intermediate): functions, here-documents, safe in-place edits, parameter expansion renames, IFS parsing,
log windows and lock files.  Same contract as linux_script_labs.py (the learner's script is RUN against hidden cases).
"""
from __future__ import annotations

import re

from .linux_script_labs import _fixture_words
from .linux_script_labs2 import register_specs
from .script_runner import ScriptCase

# =========================================================================== S18 functions, local variables, rounding
S18_STARTER = '''#!/bin/bash
# diskreport.sh FILE   (lines: "mountpoint size_kb used_kb")
human() {
  size=$1
  echo "$((size / 1024))M"
}
while read mp size used; do
  pct=$((used * 100 / size))
  echo "$mp $(human $size) $pct%"
done < $1
'''
S18_SOLUTION = '''#!/bin/bash
usage() { echo "usage: diskreport.sh FILE" >&2; exit 64; }
[ "$#" -eq 1 ] || usage
[ -r "$1" ] || { echo "diskreport: cannot read $1" >&2; exit 66; }

human() {
  local kb=$1
  if [ "$kb" -ge 1048576 ]; then
    echo "$(( (kb * 10 + 524288) / 1048576 / 10 )).$(( (kb * 10 + 524288) / 1048576 % 10 ))G"
  elif [ "$kb" -ge 1024 ]; then
    echo "$(( (kb + 512) / 1024 ))M"
  else
    echo "${kb}K"
  fi
}

percent() {
  local used=$1 size=$2
  if [ "$size" -eq 0 ]; then
    echo 0
    return 1
  fi
  echo $(( (used * 100 + size - 1) / size ))
}

status=0
while read -r mp size used; do
  [ -n "$mp" ] || continue
  if ! pct=$(percent "$used" "$size"); then
    echo "$mp size 0" >&2
    status=1
    continue
  fi
  echo "$mp $(human "$size") ${pct}%"
done < "$1"
exit "$status"
'''


def _s18_cases(rng):
    w = _fixture_words(rng, 4)
    rows = f"/{w[0]} 2097152 1048577\n/{w[1]} 512 100\n/{w[2]} 10240 10240\n/{w[3]} 1536 1\n"
    return [
        ScriptCase("mixed", "t1", args=["df.txt"], files={"df.txt": rows},
                   stdout_lines=[f"/{w[0]} 2.0G 51%", f"/{w[1]} 512K 20%", f"/{w[2]} 10M 100%", f"/{w[3]} 2M 1%"], rc=0,
                   why="sizes shown as K, M or G (one decimal) and percentages rounded UP"),
        ScriptCase("local", "t2", args=["df.txt"], files={"df.txt": "/a 3072 1024\n/b 100 50\n"}, stdout_lines=["/a 3M 34%", "/b 100K 50%"], rc=0,
                   why="the helper function must not leak its variables into the loop"),
        ScriptCase("skip-blank", "t3", args=["df.txt"], files={"df.txt": "\n/a 2048 1024\n\n"}, stdout_lines=["/a 2M 50%"], rc=0, why="blank lines are skipped"),
        ScriptCase("zero", "t3", args=["df.txt"], files={"df.txt": "/z 0 0\n/ok 1024 1\n"}, stdout_lines=["/ok 1M 1%"], rc=1, stderr_nonempty=True,
                   why="a zero size is reported on stderr, the run continues and the status is 1"),
        ScriptCase("missing", "t3", args=["nope.txt"], rc=66, stderr_nonempty=True, stdout="", why="unreadable file"),
        ScriptCase("usage", "t3", args=[], rc=64, stderr_nonempty=True, stdout="", why="no argument"),
        ScriptCase("untouched", "constraint", args=["df.txt"], files={"df.txt": rows}, files_unchanged=["df.txt"], why="input only read"),
    ]


S18_README = """diskreport.sh FILE        (lines: <mountpoint> <size_kb> <used_kb>)

For each line print   <mountpoint> <human size> <percent>%
  human size: >= 1048576 KB -> gigabytes with ONE decimal and rounding to nearest (2.0G); >= 1024 KB -> whole megabytes, rounded (2M); else <n>K
  percent: used*100/size ROUNDED UP to a whole number
Use functions with `local` variables.  Blank lines are skipped.  A line whose size is 0 is reported on stderr and skipped; the exit status is then 1.
Unreadable FILE: stderr, exit 66.  Wrong argument count: usage, exit 64.
"""


def _s18_samples(rng):
    return {"df.txt": "/ 20971520 8388608\n/boot 1048576 262144\n"}


# =========================================================================== S19 here-document template
S19_STARTER = '''#!/bin/bash
# mkconf.sh NAME PORT  -- writes NAME.conf
cat > $1.conf <<EOF
server {
    listen $2;
    server_name $1.example.com;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}
EOF
'''
S19_SOLUTION = '''#!/bin/bash
usage() { echo "usage: mkconf.sh NAME PORT" >&2; exit 64; }
[ "$#" -eq 2 ] || usage
name=$1
port=$2
case $name in ''|*[!a-z0-9-]*) echo "mkconf: invalid name: $name" >&2; exit 65 ;; esac
case $port in ''|*[!0-9]*) echo "mkconf: invalid port: $port" >&2; exit 65 ;; esac
[ "$port" -ge 1 ] && [ "$port" -le 65535 ] || { echo "mkconf: invalid port: $port" >&2; exit 65; }
out="$name.conf"
if [ -e "$out" ]; then
  echo "mkconf: $out already exists" >&2
  exit 73
fi
cat > "$out" <<EOF
server {
    listen $port;
    server_name $name.example.com;
    proxy_set_header Host \\$host;
    proxy_set_header X-Real-IP \\$remote_addr;
}
EOF
echo "wrote $out"
'''


def _s19_cases(rng):
    name = rng.choice(["shop", "billing", "docs", "api"])
    port = rng.randint(2000, 9000)
    expect = (f"server {{\n    listen {port};\n    server_name {name}.example.com;\n    proxy_set_header Host $host;\n"
              f"    proxy_set_header X-Real-IP $remote_addr;\n}}\n")
    return [
        ScriptCase("content", "t1", args=[name, str(port)], stdout=f"wrote {name}.conf", rc=0, files_after={f"{name}.conf": expect},
                   why="NAME and PORT are substituted but $host and $remote_addr stay literal for nginx"),
        ScriptCase("other", "t1", args=["x-1", "81"], rc=0, files_after={"x-1.conf": lambda c: "listen 81;" in c and "server_name x-1.example.com;" in c and "Host $host;" in c},
                   why="another name and port"),
        ScriptCase("exists", "t2", args=[name, str(port)], files={f"{name}.conf": "KEEP\n"}, rc=73, stderr_nonempty=True, files_after={f"{name}.conf": "KEEP\n"},
                   why="an existing file is never overwritten"),
        ScriptCase("bad-name", "t3", args=["Bad Name", "80"], rc=65, stderr_nonempty=True, stdout="", files_after={"Bad Name.conf": None}, why="invalid name"),
        ScriptCase("bad-port", "t3", args=[name, "99999"], rc=65, stderr_nonempty=True, stdout="", files_after={f"{name}.conf": None}, why="port out of range"),
        ScriptCase("usage", "t3", args=[name], rc=64, stderr_nonempty=True, stdout="", why="wrong number of arguments"),
        ScriptCase("untouched", "constraint", args=[name, str(port)], files={"other.conf": "OTHER\n"}, files_unchanged=["other.conf"], why="other files are left alone"),
    ]


S19_README = """mkconf.sh NAME PORT

Write ./NAME.conf containing exactly:

server {
    listen PORT;
    server_name NAME.example.com;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}

NAME and PORT are substituted by the script; $host and $remote_addr are nginx variables and must stay literal in the file.
Print   wrote NAME.conf.  NAME: lowercase letters, digits and dashes; PORT 1-65535 -> otherwise message on stderr, exit 65.
Never overwrite an existing NAME.conf (stderr, exit 73).  Wrong argument count: usage, exit 64.
"""


def _s19_samples(rng):
    return {"example.conf": "server {\n    listen 80;\n}\n"}


# =========================================================================== S20 idempotent config edit with sed
S20_STARTER = '''#!/bin/bash
# setkey.sh FILE KEY VALUE
sed -i "s/$2=.*/$2=$3/" $1
'''
S20_SOLUTION = '''#!/bin/bash
usage() { echo "usage: setkey.sh FILE KEY VALUE" >&2; exit 64; }
[ "$#" -eq 3 ] || usage
file=$1 key=$2 value=$3
[ -w "$file" ] || { echo "setkey: cannot write $file" >&2; exit 66; }
case $key in ''|*[!A-Za-z0-9_.-]*) echo "setkey: invalid key: $key" >&2; exit 65 ;; esac
current=$(awk -F= -v k="$key" '$1 == k { v = substr($0, length(k) + 2); found = 1 } END { if (found) print v }' "$file")
if grep -q "^${key//./\\\\.}=" "$file"; then
  if [ "$current" = "$value" ]; then
    echo "unchanged"
    exit 0
  fi
  cp -p -- "$file" "$file.bak"
  tmp=$(mktemp "${TMPDIR:-/tmp}/setkey.XXXXXX") || exit 1
  awk -F= -v k="$key" -v v="$value" 'BEGIN { OFS = "=" } $1 == k { print k "=" v; next } { print }' "$file" > "$tmp"
  cat "$tmp" > "$file"
  rm -f "$tmp"
  echo "updated $key"
else
  cp -p -- "$file" "$file.bak"
  [ -z "$(tail -c1 "$file")" ] || echo >> "$file"
  printf '%s=%s\\n' "$key" "$value" >> "$file"
  echo "added $key"
fi
'''


def _s20_cases(rng):
    base = "# main settings\nPORT=8080\nLOG_PATH=/var/log/app.log\nxPORT=1\nOPT.LEVEL=3\n#DEBUG=1\nNAME=web\n"
    return [
        ScriptCase("update", "t1", args=["app.conf", "PORT", "9090"], files={"app.conf": base}, stdout="updated PORT", rc=0,
                   files_after={"app.conf": "# main settings\nPORT=9090\nLOG_PATH=/var/log/app.log\nxPORT=1\nOPT.LEVEL=3\n#DEBUG=1\nNAME=web\n", "app.conf.bak": base},
                   why="only the exact key is changed (not xPORT), comments and order kept, backup written"),
        ScriptCase("slash", "t2", args=["app.conf", "LOG_PATH", "/data/logs/app.log"], files={"app.conf": base}, stdout="updated LOG_PATH", rc=0,
                   files_after={"app.conf": lambda c: "LOG_PATH=/data/logs/app.log\n" in c and "PORT=8080\n" in c}, why="a value containing slashes"),
        ScriptCase("amp", "t2", args=["app.conf", "NAME", "a&b"], files={"app.conf": base}, stdout="updated NAME", rc=0,
                   files_after={"app.conf": lambda c: "NAME=a&b\n" in c}, why="a value containing & (special in sed replacements)"),
        ScriptCase("dotkey", "t2", args=["app.conf", "OPT.LEVEL", "5"], files={"app.conf": base}, stdout="updated OPT.LEVEL", rc=0,
                   files_after={"app.conf": lambda c: "OPT.LEVEL=5\n" in c and "xPORT=1\n" in c}, why="a key containing a dot is literal, not a regex wildcard"),
        ScriptCase("append", "t3", args=["app.conf", "TIMEOUT", "30"], files={"app.conf": base}, stdout="added TIMEOUT", rc=0,
                   files_after={"app.conf": base + "TIMEOUT=30\n", "app.conf.bak": base}, why="a missing key is appended"),
        ScriptCase("append-nonl", "t3", args=["app.conf", "TIMEOUT", "30"], files={"app.conf": "A=1"}, stdout="added TIMEOUT", rc=0,
                   files_after={"app.conf": "A=1\nTIMEOUT=30\n"}, why="a file without a trailing newline gets one before the appended line"),
        ScriptCase("idempotent", "t4", args=["app.conf", "NAME", "web"], files={"app.conf": base}, stdout="unchanged", rc=0,
                   files_after={"app.conf": base, "app.conf.bak": None}, why="setting the current value changes nothing and writes no backup"),
        ScriptCase("commented-not-set", "t4", args=["app.conf", "DEBUG", "1"], files={"app.conf": base}, stdout="added DEBUG", rc=0,
                   files_after={"app.conf": base + "DEBUG=1\n"}, why="a commented-out #DEBUG=1 does not count as set"),
        ScriptCase("bad-key", "t4", args=["app.conf", "A B", "1"], files={"app.conf": base}, rc=65, stderr_nonempty=True, files_unchanged=["app.conf"], why="invalid key"),
        ScriptCase("unwritable", "t4", args=["nope.conf", "A", "1"], rc=66, stderr_nonempty=True, stdout="", why="missing file"),
        ScriptCase("untouched", "constraint", args=["app.conf", "PORT", "9090"], files={"app.conf": base, "other.conf": "A=1\n"}, files_unchanged=["other.conf"],
                   why="other files are left alone"),
    ]


S20_README = """setkey.sh FILE KEY VALUE

Make FILE contain exactly one active line   KEY=VALUE   (a line "#KEY=..." is a comment and does not count; KEY must match the whole name before the =).
 - key present with another value: replace that line only (everything else stays byte-for-byte), save the old file as FILE.bak, print   updated KEY
 - key present with the same value: do nothing, no backup, print   unchanged
 - key missing: append the line (add a missing final newline first), save FILE.bak first, print   added KEY
VALUE may contain / and &; KEY may contain dots (literal).  Invalid KEY (only letters, digits, _ . - allowed): stderr, exit 65. Unwritable FILE: stderr, exit 66.
Wrong argument count: usage, exit 64.
"""


def _s20_samples(rng):
    return {"app.conf": "PORT=8080\nNAME=web\n"}


# =========================================================================== S21 parameter expansion rename
S21_STARTER = '''#!/bin/bash
# rename_ext.sh DIR OLD NEW
cd $1
for f in $(ls *.$2); do
  mv $f ${f%.$2}.$3
done
'''
S21_SOLUTION = '''#!/bin/bash
usage() { echo "usage: rename_ext.sh DIR OLD NEW" >&2; exit 64; }
[ "$#" -eq 3 ] || usage
dir=$1 old=$2 new=$3
[ -d "$dir" ] || { echo "rename_ext: not a directory: $dir" >&2; exit 66; }
case $old$new in *[!A-Za-z0-9]*|'') echo "rename_ext: extensions must be alphanumeric" >&2; exit 65 ;; esac
[ -n "$old" ] && [ -n "$new" ] || { echo "rename_ext: extensions must be alphanumeric" >&2; exit 65; }
renamed=0
for f in "$dir"/*."$old"; do
  [ -f "$f" ] || continue
  base=${f%."$old"}
  target="$base.$new"
  if [ -e "$target" ]; then
    echo "skip: ${target##*/} exists"
    continue
  fi
  mv -- "$f" "$target"
  renamed=$((renamed + 1))
done
echo "renamed $renamed"
'''


def _s21_cases(rng):
    w = _fixture_words(rng, 6)
    files = {f"in/{w[0]}.jpeg": "a", f"in/{w[1]} photo.jpeg": "b", f"in/{w[2]}.jpeg": "c", f"in/{w[2]}.jpg": "existing", f"in/{w[3]}.txt": "t",
             f"in/{w[4]}.jpeg.bak": "bak", f"in/sub/{w[5]}.jpeg": "deep"}
    return [
        ScriptCase("spaces", "t1", args=["in", "jpeg", "jpg"], files=files, stdout=lambda o: o.rstrip("\n").endswith("renamed 2"), rc=0,
                   files_after={f"in/{w[0]}.jpg": "a", f"in/{w[1]} photo.jpg": "b", f"in/{w[0]}.jpeg": None, f"in/{w[1]} photo.jpeg": None},
                   why="names with spaces are renamed, the count is printed"),
        ScriptCase("no-overwrite", "t2", args=["in", "jpeg", "jpg"], files=files, stdout=lambda o: f"skip: {w[2]}.jpg exists" in o, rc=0,
                   files_after={f"in/{w[2]}.jpg": "existing", f"in/{w[2]}.jpeg": "c"}, why="an existing target is never overwritten"),
        ScriptCase("only-ext", "t3", args=["in", "jpeg", "jpg"], files=files, rc=0,
                   files_after={f"in/{w[3]}.txt": "t", f"in/{w[4]}.jpeg.bak": "bak", f"in/sub/{w[5]}.jpeg": "deep"},
                   why="only *.jpeg directly inside DIR: .txt, .jpeg.bak and sub-directories are untouched"),
        ScriptCase("none", "t3", args=["in", "png", "webp"], files={"in/a.txt": "x"}, stdout="renamed 0", rc=0, files_after={"in/a.txt": "x"},
                   why="no matching files"),
        ScriptCase("bad-dir", "t4", args=["nodir", "a", "b"], rc=66, stderr_nonempty=True, stdout="", why="DIR must exist"),
        ScriptCase("bad-ext", "t4", args=["in", "j/pg", "x"], files=files, rc=65, stderr_nonempty=True, stdout="", why="extensions are alphanumeric only"),
        ScriptCase("usage", "t4", args=["in"], rc=64, stderr_nonempty=True, stdout="", why="wrong argument count"),
        ScriptCase("untouched", "constraint", args=["in", "jpeg", "jpg"], files=files, files_unchanged=[f"in/{w[3]}.txt", f"in/{w[4]}.jpeg.bak", f"in/sub/{w[5]}.jpeg"],
                   why="files that do not match are left alone"),
    ]


S21_README = """rename_ext.sh DIR OLD NEW

Rename every regular file DIR/NAME.OLD to DIR/NAME.NEW (directly inside DIR; not in sub-directories; NAME may contain spaces and dots).
If DIR/NAME.NEW already exists print   skip: NAME.NEW exists   and leave both files alone.  At the end print   renamed <N>.
OLD and NEW must be alphanumeric (stderr, exit 65); DIR must exist (stderr, exit 66); wrong argument count: usage, exit 64.
"""


def _s21_samples(rng):
    return {"photos/a.jpeg": "a", "photos/b c.jpeg": "b", "photos/d.jpg": "d"}


# =========================================================================== S22 IFS parsing
S22_STARTER = '''#!/bin/bash
# users.sh FILE [MIN_UID]
for line in $(cat $1); do
  echo $line | cut -d: -f1
done
'''
S22_SOLUTION = '''#!/bin/bash
usage() { echo "usage: users.sh FILE [MIN_UID]" >&2; exit 64; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
file=$1
min=${2:-1000}
case $min in ''|*[!0-9]*) usage ;; esac
[ -r "$file" ] || { echo "users: cannot read $file" >&2; exit 66; }
found=0
while IFS=: read -r name _pw uid _gid _gecos home shell || [ -n "$name" ]; do
  case $name in ''|'#'*) continue ;; esac
  case $uid in ''|*[!0-9]*) continue ;; esac
  [ "$uid" -ge "$min" ] || continue
  case $shell in */nologin|*/false|'') continue ;; esac
  echo "$name:$home"
  found=$((found + 1))
done < "$file"
[ "$found" -gt 0 ] || exit 3
'''


def _s22_cases(rng):
    w = _fixture_words(rng, 6)
    pw = (f"root:x:0:0:root:/root:/bin/bash\n# comment line\n\nbin:x:1:1:bin:/bin:/sbin/nologin\n{w[0]}:x:1000:1000:{w[0]} user:/home/{w[0]}:/bin/bash\n"
          f"{w[1]}:x:1001:1001::/home/{w[1]}:/usr/bin/zsh\n{w[2]}:x:1002:1002:svc:/srv/{w[2]}:/sbin/nologin\n{w[3]}:x:1003:1003:x:/home/{w[3]}:/bin/false\n"
          f"{w[4]}:x:65534:65534:Nobody:/:/sbin/nologin\n{w[5]}:x:2000:2000:Space Name,,,:/home/{w[5]}:/bin/sh")
    return [
        ScriptCase("default", "t1", args=["passwd"], files={"passwd": pw}, stdout_lines=[f"{w[0]}:/home/{w[0]}", f"{w[1]}:/home/{w[1]}", f"{w[5]}:/home/{w[5]}"], rc=0,
                   why="UID >= 1000 with a real login shell, comments/blank lines/nologin/false skipped, last line without newline kept"),
        ScriptCase("min2000", "t2", args=["passwd", "2000"], files={"passwd": pw}, stdout_lines=[f"{w[5]}:/home/{w[5]}"], rc=0, why="an explicit MIN_UID"),
        ScriptCase("min0", "t2", args=["passwd", "0"], files={"passwd": pw}, stdout=lambda o: o.splitlines()[0] == "root:/root", rc=0, why="MIN_UID 0 includes root"),
        ScriptCase("empty-gecos", "t3", args=["passwd"], files={"passwd": f"{w[0]}:x:1500:1500::/home/{w[0]}:/bin/bash\n"}, stdout=f"{w[0]}:/home/{w[0]}", rc=0,
                   why="an empty GECOS field must not shift the other fields"),
        ScriptCase("none", "t3", args=["passwd", "60000"], files={"passwd": "root:x:0:0::/root:/bin/bash\n"}, stdout="", rc=3, why="no matching users exits 3"),
        ScriptCase("bad-min", "t4", args=["passwd", "x"], files={"passwd": pw}, rc=64, stderr_nonempty=True, stdout="", why="MIN_UID must be a number"),
        ScriptCase("missing", "t4", args=["nope"], rc=66, stderr_nonempty=True, stdout="", why="unreadable file"),
        ScriptCase("untouched", "constraint", args=["passwd"], files={"passwd": pw}, files_unchanged=["passwd"], why="the file is only read"),
    ]


S22_README = """users.sh FILE [MIN_UID]       (FILE has /etc/passwd format: name:x:uid:gid:gecos:home:shell)

Print   <name>:<home>   for every user with UID >= MIN_UID (default 1000) whose shell is a real login shell
(not */nologin, not */false, not empty).  Comment lines (#) and blank lines are ignored; fields may be empty; the last line may lack a newline.
Exit 3 when nothing matched.  MIN_UID must be a number (usage, 64).  Unreadable FILE: stderr, exit 66.
"""


def _s22_samples(rng):
    return {"passwd": "root:x:0:0:root:/root:/bin/bash\nada:x:1000:1000:Ada:/home/ada:/bin/bash\nsvc:x:999:999::/srv/svc:/sbin/nologin\n"}


# =========================================================================== S23 time-window log counts
S23_STARTER = '''#!/bin/bash
# levels.sh LOG [FROM TO]
for l in ERROR WARN INFO; do
  echo "$l $(grep -c $l $1)"
done
'''
S23_SOLUTION = '''#!/bin/bash
usage() { echo "usage: levels.sh LOG [FROM TO]" >&2; exit 64; }
[ "$#" -eq 1 ] || [ "$#" -eq 3 ] || usage
log=$1
from=${2:-00:00}
to=${3:-24:00}
for t in "$from" "$to"; do
  case $t in [01][0-9]:[0-5][0-9]|2[0-4]:[0-5][0-9]) ;; *) echo "levels: bad time: $t" >&2; exit 65 ;; esac
done
[ "$from" \\< "$to" ] || { echo "levels: FROM must be before TO" >&2; exit 65; }
[ -r "$log" ] || { echo "levels: cannot read $log" >&2; exit 66; }
awk -v from="$from" -v to="$to" '
  { hm = substr($2, 1, 5); lvl = $3 }
  hm >= from && hm < to && (lvl == "ERROR" || lvl == "WARN" || lvl == "INFO") { c[lvl]++ }
  END { print "ERROR", c["ERROR"] + 0; print "INFO", c["INFO"] + 0; print "WARN", c["WARN"] + 0 }
' "$log"
'''


def _s23_cases(rng):
    lines = []
    plan = [("13:59:59", "ERROR"), ("14:00:00", "ERROR"), ("14:10:00", "WARN"), ("14:20:30", "INFO"), ("14:30:00", "ERROR"), ("14:59:59", "INFO"),
            ("15:00:00", "ERROR"), ("15:05:00", "WARN")]
    for t, lvl in plan:
        lines.append(f"2026-10-26 {t} {lvl} service said something about ERROR handling" if lvl == "INFO" else f"2026-10-26 {t} {lvl} {rng.choice(['disk', 'net', 'db'])} event")
    log = "\n".join(lines) + "\n"
    return [
        ScriptCase("all", "t1", args=["app.log"], files={"app.log": log}, stdout_lines=["ERROR 4", "INFO 2", "WARN 2"], rc=0,
                   why="counts by the LEVEL field only (INFO lines that mention ERROR in the message are INFO)"),
        ScriptCase("window", "t2", args=["app.log", "14:00", "15:00"], files={"app.log": log}, stdout_lines=["ERROR 2", "INFO 2", "WARN 1"], rc=0,
                   why="FROM is inclusive, TO exclusive"),
        ScriptCase("zero", "t3", args=["app.log", "09:00", "10:00"], files={"app.log": log}, stdout_lines=["ERROR 0", "INFO 0", "WARN 0"], rc=0,
                   why="levels with no matches are still printed, as 0, in alphabetical order"),
        ScriptCase("bad-time", "t4", args=["app.log", "25:00", "26:00"], files={"app.log": log}, rc=65, stderr_nonempty=True, stdout="", why="invalid time"),
        ScriptCase("reversed", "t4", args=["app.log", "15:00", "14:00"], files={"app.log": log}, rc=65, stderr_nonempty=True, stdout="", why="FROM must be before TO"),
        ScriptCase("two-args", "t4", args=["app.log", "14:00"], files={"app.log": log}, rc=64, stderr_nonempty=True, stdout="", why="FROM without TO"),
        ScriptCase("missing", "t4", args=["nope.log"], rc=66, stderr_nonempty=True, stdout="", why="unreadable log"),
        ScriptCase("untouched", "constraint", args=["app.log"], files={"app.log": log}, files_unchanged=["app.log"], why="the log is only read"),
    ]


S23_README = """levels.sh LOG [FROM TO]       (log lines: "2026-10-26 14:02:11 ERROR message ...")

Print three lines in this order:   ERROR <n>   INFO <n>   WARN <n>
counting the lines whose LEVEL field (third column) is exactly that word. With FROM and TO (HH:MM) only lines with FROM <= time < TO count.
Levels without matches print 0.  Invalid times or FROM >= TO: stderr, exit 65.  One time without the other: usage, exit 64.  Unreadable LOG: stderr, exit 66.
"""


def _s23_samples(rng):
    return {"app.log": "2026-10-26 14:02:11 ERROR disk full\n2026-10-26 14:05:00 INFO started\n2026-10-26 15:00:01 WARN slow\n"}


# =========================================================================== S24 lock directory with stale detection
S24_STARTER = '''#!/bin/bash
# singleton.sh LOCKDIR CMD...
lock=$1
shift
mkdir $lock
"$@"
rmdir $lock
'''
S24_SOLUTION = '''#!/bin/bash
usage() { echo "usage: singleton.sh LOCKDIR CMD..." >&2; exit 64; }
[ "$#" -ge 2 ] || usage
lock=$1
shift
if ! mkdir "$lock" 2>/dev/null; then
  pid=
  [ -r "$lock/pid" ] && pid=$(cat "$lock/pid")
  case $pid in
    '') echo "singleton: already running (lock $lock)" >&2; exit 75 ;;
    *[!0-9]*) echo "singleton: already running (lock $lock)" >&2; exit 75 ;;
  esac
  if kill -0 "$pid" 2>/dev/null; then
    echo "singleton: already running (pid $pid)" >&2
    exit 75
  fi
  echo "singleton: removing stale lock of pid $pid" >&2
  rm -rf -- "$lock"
  mkdir "$lock" 2>/dev/null || { echo "singleton: lost the race for $lock" >&2; exit 75; }
fi
trap 'rm -rf -- "$lock"' EXIT
echo $$ > "$lock/pid"
"$@"
'''


def _s24_cases(rng):
    return [
        ScriptCase("run", "t1", args=["lk", "echo", "hello"], stdout="hello", rc=0, files_after={"lk": None}, why="runs the command and removes the lock afterwards"),
        ScriptCase("status", "t1", args=["lk", "sh", "-c", "exit 7"], rc=7, files_after={"lk": None}, why="the command's exit status is the script's exit status; the lock is removed"),
        ScriptCase("held", "t2", args=["lk", "echo", "should-not-run"], files={"lk/note": "x"}, rc=75, stderr_nonempty=True, stdout="", files_after={"lk/note": "x"},
                   why="an existing lock without a live holder pid means 'already running': exit 75 and the command does not run"),
        ScriptCase("stale", "t3", args=["lk", "echo", "ran"], files={"lk/pid": "999999999\n"}, stdout="ran", rc=0, stderr_nonempty=True, files_after={"lk": None},
                   why="a lock whose pid no longer exists is stale: remove it, run the command"),
        ScriptCase("cleanup-on-fail", "t4", args=["lk", "false"], rc=1, files_after={"lk": None}, why="the lock is removed even when the command fails"),
        ScriptCase("usage", "t4", args=["lk"], rc=64, stderr_nonempty=True, stdout="", files_after={"lk": None}, why="no command given"),
        ScriptCase("spaces", "t4", args=["my lock", "echo", "a b"], stdout="a b", rc=0, files_after={"my lock": None}, why="a lock path with a space"),
        ScriptCase("untouched", "constraint", args=["lk", "echo", "x"], files={"keep.txt": "keep\n"}, files_unchanged=["keep.txt"], why="other files are left alone"),
    ]


S24_README = """singleton.sh LOCKDIR CMD...

Run CMD (with its arguments) only if no other instance holds LOCKDIR.  The lock is the directory LOCKDIR (mkdir is atomic); the holder writes its pid
to LOCKDIR/pid.
 - lock exists and the pid inside is alive, or there is no readable pid: print a message on stderr and exit 75 without running CMD (leave the lock alone)
 - lock exists and the pid is dead (stale): say so on stderr, remove it and carry on
 - always remove the lock when the script ends, whatever CMD's status; the script's exit status is CMD's.
Wrong argument count: usage on stderr, exit 64.
"""


def _s24_samples(rng):
    return {"README.cron": "*/5 * * * * bash singleton.sh /tmp/report.lock bash report.sh\n"}


register_specs({
    "sh-functions-local-diskreport": dict(
        title="diskreport.sh Leaks Variables Out of Its Function and Rounds Wrongly", difficulty="medium", minutes=25, xp=200, file="diskreport.sh", starter=S18_STARTER,
        solution=S18_SOLUTION, readme=S18_README, cases=_s18_cases, samples=_s18_samples,
        summary="Functions, `local`, return statuses and integer arithmetic with correct rounding.",
        ticket="The capacity report prints sizes in truncated megabytes, divides by zero on empty filesystems and its helper overwrites the loop's variables.",
        symptom="`bash diskreport.sh df.txt` shows `0M` for small filesystems and aborts on a zero size.",
        objectives=["Write human() and percent() as functions using local variables", "Round percentages up and sizes to the nearest unit with integer arithmetic",
                    "Handle size 0 without a division error", "Validate the file argument"],
        tasks=[("t1", "K/M/G formatting and rounded-up percentages"), ("t2", "The helpers do not clobber the caller's variables"),
               ("t3", "Blank lines, zero sizes, unreadable file and usage are handled with the documented statuses")],
        constraint_text="The input file is only read",
        hints=[(0, "Run it on df.txt and compare with the README rules: look at the small filesystems and the percentages."),
               (10, "Variables are global by default: `size=$1` inside human() overwrites the loop's `size`. Declare them with `local kb=$1`."),
               (25, "Integer arithmetic truncates. To round up divide as `(a + b - 1) / b`; to round to nearest add half the divisor first."),
               (40, "A function can `return 1` and the caller can test it: `if ! pct=$(percent \"$used\" \"$size\"); then ... continue; fi`."),
               (60, "For one decimal in gigabytes compute tenths: `t=$(( (kb * 10 + 524288) / 1048576 ))` and print `$((t / 10)).$((t % 10))G`.")],
        solution_text="local variables, (a+b-1)/b rounding, a return status for size 0, quoted arguments.",
        tags=["bash", "functions", "local", "arithmetic", "rounding"], learn=["local", "return vs echo", "Integer rounding", "Testing a function's status"]),
    "sh-heredoc-template-conf": dict(
        title="mkconf.sh Expands $host and $remote_addr Inside the Here-Document", difficulty="medium", minutes=20, xp=200, file="mkconf.sh", starter=S19_STARTER,
        solution=S19_SOLUTION, readme=S19_README, cases=_s19_cases, samples=_s19_samples,
        summary="Here-documents: which variables expand, how to keep others literal, and safe file creation.",
        ticket="Generated nginx configs contain `proxy_set_header Host ;` because the shell expanded nginx's own $host and $remote_addr to nothing.",
        symptom="`bash mkconf.sh shop 8080; cat shop.conf` shows empty header values.",
        objectives=["Keep nginx variables literal while expanding NAME and PORT", "Never overwrite an existing config", "Validate NAME and PORT", "Quote the output file name"],
        tasks=[("t1", "Generated content matches the template exactly"), ("t2", "An existing file is never overwritten (exit 73)"), ("t3", "Invalid name, invalid port and usage errors")],
        constraint_text="Only NAME.conf is created",
        hints=[(0, "Run it and `cat shop.conf`: compare the Host header line with the template in README.txt."),
               (10, "An unquoted here-document delimiter (`<<EOF`) expands $variables. Either quote the delimiter (`<<'EOF'`, nothing expands) or escape the ones to keep: `\\$host`."),
               (25, "You need BOTH behaviours here (NAME and PORT expand, $host stays): escape the nginx variables with a backslash in an unquoted here-document."),
               (40, "Guard with `[ -e \"$out\" ]` before writing and exit 73; validate with `case` patterns before building the file name."),
               (60, "Write to \"$name.conf\" with quotes and finish with `echo \"wrote $out\"` once the here-document is complete.")],
        solution_text="An unquoted here-document with \\$host and \\$remote_addr escaped, an existence guard and validation.",
        tags=["bash", "heredoc", "quoting", "templates", "nginx"], learn=["Quoted vs unquoted here-documents", "Escaping $ in templates", "Refuse to overwrite", "Validate before writing"]),
    "sh-sed-idempotent-setkey": dict(
        title="setkey.sh Mangles Similar Keys, Slashes and Ampersands", difficulty="hard", minutes=30, xp=250, file="setkey.sh", starter=S20_STARTER, solution=S20_SOLUTION,
        readme=S20_README, cases=_s20_cases, samples=_s20_samples,
        summary="Idempotent, safe in-place edits of key=value files: exact key matching, special characters, backups and appending.",
        ticket="The config helper changes `xPORT=1` when asked for PORT, breaks on values with slashes, turns `&` into the matched text and silently does nothing for new keys.",
        symptom="`bash setkey.sh app.conf LOG_PATH /data/logs/app.log` fails with a sed error.",
        objectives=["Match the key exactly (whole name before =)", "Handle / & and . in values and keys", "Write a backup only when something changes", "Append missing keys and fix a missing final newline"],
        tasks=[("t1", "An existing key is replaced exactly, with a backup, and nothing else changes"), ("t2", "Slashes, ampersands and dots are literal"),
               ("t3", "A missing key is appended (even if the file lacks a final newline)"), ("t4", "Idempotent runs, commented keys, invalid key and missing file")],
        constraint_text="Only the requested line changes",
        hints=[(0, "Run it on app.conf for PORT and look at `xPORT`: `s/PORT=.*/` matches the end of that name too."),
               (10, "Anchor the match: `^PORT=`. In sed the replacement treats `&` and the delimiter specially, and keys with dots are regexes. awk with `-v` assignments avoids both problems."),
               (25, "awk: `awk -F= -v k=\"$key\" -v v=\"$value\" '$1 == k {print k \"=\" v; next} {print}' file` replaces only an exact key; write to a temp file then `cat tmp > file`."),
               (40, "Detect the key with `awk -F= -v k=\"$key\" '$1 == k {f=1} END {exit !f}'`; compare the current value to decide `unchanged` before copying the .bak."),
               (60, "To append safely: `[ -z \"$(tail -c1 \"$file\")\" ] || echo >> \"$file\"` adds the missing newline, then `printf '%s=%s\\n'`.")],
        solution_text="awk exact-key replace via temp file, cp -p to .bak only when changing, append with newline repair, validation.",
        tags=["bash", "sed", "awk", "idempotent", "config-files", "backup"], learn=["Why s/KEY=.*/ is unsafe", "awk -v for data, not code", "Idempotency", "Temp file then replace"]),
    "sh-param-expansion-rename": dict(
        title="rename_ext.sh Breaks on Spaces and Overwrites Existing Files", difficulty="medium", minutes=25, xp=200, file="rename_ext.sh", starter=S21_STARTER,
        solution=S21_SOLUTION, readme=S21_README, cases=_s21_cases, samples=_s21_samples,
        summary="Globs in quotes, ${var%pattern} suffix removal and refusing to overwrite.",
        ticket="The photo-import helper splits `my photo.jpeg` into two arguments, renames sub-directory files by accident and overwrote an existing .jpg last week.",
        symptom="`bash rename_ext.sh photos jpeg jpg` fails with mv usage errors for names with spaces.",
        objectives=["Loop over a quoted glob instead of parsing ls", "Strip the extension with ${f%.ext}", "Skip existing targets with a message", "Validate the arguments and count the renames"],
        tasks=[("t1", "Files with spaces are renamed and counted"), ("t2", "An existing target is skipped, both files kept"), ("t3", "Only DIR/*.OLD is touched"),
               ("t4", "Bad directory, bad extension and usage errors")],
        constraint_text="Other files are never modified",
        hints=[(0, "Edit /home/student/lab/rename_ext.sh. Create `my photo.jpeg` and run the script: `$(ls *.jpeg)` splits on the space."),
               (10, "Never parse ls. `for f in \"$dir\"/*.\"$old\"; do` expands the glob safely; remember to skip the literal pattern when nothing matches (`[ -f \"$f\" ] || continue`)."),
               (25, "`${f%.\"$old\"}` removes the shortest suffix match: it strips the extension. Build the target as `\"$base.$new\"`."),
               (40, "`[ -e \"$target\" ]` before `mv`; use `mv -- \"$f\" \"$target\"` so names starting with a dash are safe."),
               (60, "Keep a counter and print `renamed $n`; the glob does not descend into sub-directories and does not match `x.jpeg.bak`.")],
        solution_text="for f in \"$dir\"/*.\"$old\" with ${f%.old}, -e guard, mv --, counter, validation.",
        tags=["bash", "glob", "parameter-expansion", "mv", "quoting"], learn=["Never parse ls", "${var%suffix}", "Safe mv", "Skipping a non-matching glob"]),
    "sh-ifs-passwd-users": dict(
        title="users.sh Splits Lines on Whitespace Instead of Colons", difficulty="medium", minutes=25, xp=200, file="users.sh", starter=S22_STARTER, solution=S22_SOLUTION,
        readme=S22_README, cases=_s22_cases, samples=_s22_samples,
        summary="IFS=: read -r: parsing passwd-style files with empty fields, comments and a missing final newline.",
        ticket="The account audit prints names only, splits GECOS fields containing spaces into separate lines and never applies the UID threshold.",
        symptom="`bash users.sh passwd` prints fragments such as `Space`.",
        objectives=["Read records with while IFS=: read -r name pw uid gid gecos home shell", "Filter by UID and shell", "Skip comments and blank lines and keep an unterminated last line", "Use exit 3 for no matches"],
        tasks=[("t1", "Default threshold 1000, real shells only, noise lines skipped"), ("t2", "An explicit MIN_UID including 0"), ("t3", "Empty fields keep their position; no matches exits 3"),
               ("t4", "Invalid MIN_UID and unreadable file")],
        constraint_text="The file is only read",
        hints=[(0, "Run `bash users.sh passwd` and look at the lines containing spaces."),
               (10, "`for line in $(cat file)` splits on whitespace. Use `while IFS=: read -r name pw uid gid gecos home shell; do ... done < \"$file\"`; IFS applies only to that read."),
               (25, "An empty field is still a field with IFS=:  (`::`). Keep the order of variables and every column stays aligned."),
               (40, "Skip comment and blank lines with `case $name in ''|'#'*) continue ;; esac`; keep a final line without newline with `|| [ -n \"$name\" ]`."),
               (60, "Compare `[ \"$uid\" -ge \"$min\" ]` only after checking that uid is numeric; skip shells matching `*/nologin` and `*/false`.")],
        solution_text="while IFS=: read -r with all seven fields, case filters for noise/shells, numeric UID test, found counter -> exit 3.",
        tags=["bash", "ifs", "read", "passwd", "parsing"], learn=["IFS only for read", "Empty fields", "Skipping comments", "Numeric tests after validation"]),
    "sh-log-levels-window": dict(
        title="levels.sh Counts the Word ERROR Anywhere and Ignores Time Windows", difficulty="medium", minutes=25, xp=200, file="levels.sh", starter=S23_STARTER,
        solution=S23_SOLUTION, readme=S23_README, cases=_s23_cases, samples=_s23_samples,
        summary="awk field matching and half-open time windows on log lines; stable ordered output with zeros.",
        ticket="The incident counter counts INFO lines that merely mention ERROR, ignores the requested time range and prints levels in the wrong order.",
        symptom="`bash levels.sh app.log 14:00 15:00` prints the same numbers as without a window.",
        objectives=["Match the level on the third field only", "Apply FROM <= time < TO with HH:MM strings", "Always print ERROR, INFO, WARN with zeros", "Validate times and argument count"],
        tasks=[("t1", "Counts by level field only"), ("t2", "Window boundaries: FROM inclusive, TO exclusive"), ("t3", "Levels without matches print 0 in alphabetical order"),
               ("t4", "Bad times, reversed window, lone time argument and unreadable log")],
        constraint_text="The log is only read",
        hints=[(0, "`grep -c ERROR` also counts INFO lines whose message contains the word ERROR."),
               (10, "awk gives fields: `$2` is the time, `$3` the level. Compare `lvl == \"ERROR\"` instead of searching the whole line."),
               (25, "Times in HH:MM compare correctly as strings: `substr($2,1,5) >= from && substr($2,1,5) < to`; the defaults can be 00:00 and 24:00."),
               (40, "Use an array `c[lvl]++` and print all three levels in END with `c[\"X\"] + 0` so missing ones show 0."),
               (60, "Validate with a case pattern `[0-2][0-9]:[0-5][0-9]`, compare FROM and TO with `\\<` inside `[ ]`, and check `$#` is 1 or 3.")],
        solution_text="awk on $3 with an HH:MM window and END printing all levels; case validation of the times.",
        tags=["bash", "awk", "logs", "time-window", "validation"], learn=["awk fields", "String comparison of HH:MM", "Zero-filled counters", "Argument validation"]),
    "sh-lockdir-singleton": dict(
        title="singleton.sh Leaves a Stale Lock and Starts Twice", difficulty="hard", minutes=30, xp=250, file="singleton.sh", starter=S24_STARTER, solution=S24_SOLUTION,
        readme=S24_README, cases=_s24_cases, samples=_s24_samples,
        summary="mkdir locks, stale lock detection with kill -0, trap EXIT cleanup and propagating the command's status.",
        ticket="Two cron runs of the report overlapped and corrupted the output. The wrapper has no trap, so after a crash the lock directory stays forever.",
        symptom="Running it twice quickly gives a mkdir error and a false success; after a failed command the lock remains.",
        objectives=["Take the lock with mkdir and report 'already running' with status 75", "Detect and remove a stale lock by checking its pid", "Remove the lock on every exit path with trap EXIT",
                    "Exit with the command's own status"],
        tasks=[("t1", "Runs the command, removes the lock, returns the command's status"), ("t2", "An existing live/unknown lock exits 75 without running the command and keeps the lock"),
               ("t3", "A stale lock (dead pid) is removed and the command runs"), ("t4", "The lock is removed even if the command fails; usage and spaces in the path")],
        constraint_text="Only the lock directory is created or removed",
        hints=[(0, "Create the lock directory by hand (`mkdir lk`) and run `bash singleton.sh lk echo hi` to see the starter's behaviour."),
               (10, "`mkdir` either creates the directory or fails: that is an atomic test-and-set. Check its status instead of ignoring it."),
               (25, "Store `$$` in `LOCKDIR/pid`. If the lock exists, read the pid and test it with `kill -0 \"$pid\" 2>/dev/null`: success means alive, failure means stale."),
               (40, "`trap 'rm -rf -- \"$lock\"' EXIT` must be set only after you own the lock, otherwise a loser would delete the winner's lock."),
               (60, "Run the command last as a plain statement so its exit status becomes the script's status; the EXIT trap does not change it.")],
        solution_text="mkdir lock, pid file, kill -0 stale check, trap EXIT cleanup after acquiring, command last.",
        tags=["bash", "lock", "trap", "cron", "kill-0", "concurrency"], learn=["mkdir as an atomic lock", "Stale lock detection", "trap EXIT after acquiring", "Exit status propagation"]),
})

_ = re
