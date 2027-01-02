"""Condensed manual pages and `--help` text for the commands the Linux labs use.

One record per page: (one-line description, synopsis lines, description, options [(flag, text)], examples, see also).  `man` renders
the full page, `--help` renders the usage and options, `whatis` / `apropos` read the one-liners.  The pages are shortened
(the lab terminal says so at the end of every page) but options, defaults and exit statuses follow the real tools on RHEL 9.
"""
from __future__ import annotations

import re

P = {}


def page(name, one, syn, desc, opts=(), ex=(), see=(), section=1):
    P[(name, section)] = (one, syn if isinstance(syn, (list, tuple)) else [syn], desc, list(opts), list(ex), list(see))


page("ls", "list directory contents", "ls [OPTION]... [FILE]...",
     "List information about the FILEs (the current directory by default). Sort entries alphabetically unless -t, -S or -U is given.",
     [("-a, --all", "do not ignore entries starting with ."), ("-l", "use a long listing format (mode, links, owner, group, size, mtime, name)"),
      ("-h, --human-readable", "with -l, print sizes like 1K 234M 2G"), ("-d, --directory", "list directories themselves, not their contents"),
      ("-R, --recursive", "list subdirectories recursively"), ("-t", "sort by modification time, newest first"), ("-r, --reverse", "reverse order while sorting"),
      ("-S", "sort by file size, largest first"), ("-Z, --context", "print any security context (SELinux label) of each file"), ("-i, --inode", "print the index number of each file"),
      ("-1", "list one file per line")],
     ["ls -lah /var/log", "ls -ltr", "ls -Z /srv/www"], ["dir(1)", "stat(1)"])
page("cp", "copy files and directories", ["cp [OPTION]... SOURCE DEST", "cp [OPTION]... SOURCE... DIRECTORY"], "Copy SOURCE to DEST, or multiple SOURCE(s) to DIRECTORY.",
     [("-r, -R, --recursive", "copy directories recursively"), ("-p", "preserve mode, ownership and timestamps"), ("-a, --archive", "same as -dR --preserve=all"),
      ("-i, --interactive", "prompt before overwrite"), ("-f, --force", "if an existing destination cannot be opened, remove it and try again"),
      ("-v, --verbose", "explain what is being done"), ("-n, --no-clobber", "do not overwrite an existing file"), ("-u, --update", "copy only when SOURCE is newer than DEST")],
     ["cp -a /etc/ssh /root/ssh.bak", "cp -p app.conf app.conf.orig"], ["mv(1)", "rsync(1)"])
page("mv", "move (rename) files", ["mv [OPTION]... SOURCE DEST", "mv [OPTION]... SOURCE... DIRECTORY"], "Rename SOURCE to DEST, or move SOURCE(s) to DIRECTORY.",
     [("-i, --interactive", "prompt before overwrite"), ("-f, --force", "do not prompt before overwriting"), ("-n, --no-clobber", "do not overwrite an existing file"),
      ("-v, --verbose", "explain what is being done")], ["mv /tmp/uploadd/queue /var/spool/uploadd/"], ["cp(1)", "rename(1)"])
page("rm", "remove files or directories", "rm [OPTION]... [FILE]...", "Remove each specified file. By default it does not remove directories.",
     [("-f, --force", "ignore nonexistent files and arguments, never prompt"), ("-r, -R, --recursive", "remove directories and their contents recursively"),
      ("-i", "prompt before every removal"), ("-v, --verbose", "explain what is being done"), ("-d, --dir", "remove empty directories")],
     ["rm -f /tmp/*.tmp", "rm -rf /var/cache/app"], ["unlink(1)", "shred(1)"])
page("mkdir", "make directories", "mkdir [OPTION]... DIRECTORY...", "Create the DIRECTORY(ies), if they do not already exist.",
     [("-p, --parents", "no error if existing, make parent directories as needed"), ("-m, --mode=MODE", "set file mode (as in chmod)"), ("-v, --verbose", "print a message for each created directory")],
     ["mkdir -p /var/spool/uploadd/queue", "mkdir -m 750 /srv/app"], ["rmdir(1)"])
page("touch", "change file timestamps", "touch [OPTION]... FILE...", "Update the access and modification times of each FILE to the current time. A FILE that does not exist is created empty.",
     [("-c, --no-create", "do not create any files"), ("-t STAMP", "use [[CC]YY]MMDDhhmm[.ss] instead of the current time"), ("-d, --date=STRING", "parse STRING and use it instead of the current time")],
     ["touch /tmp/marker"], ["stat(1)"])
page("cat", "concatenate files and print on the standard output", "cat [OPTION]... [FILE]...", "Concatenate FILE(s) to standard output. With no FILE, or when FILE is -, read standard input.",
     [("-n, --number", "number all output lines"), ("-A, --show-all", "equivalent to -vET (show non-printing characters, $ at line ends)"), ("-s", "suppress repeated empty output lines")],
     ["cat /etc/os-release", "cat -A /etc/crontab"], ["tac(1)", "less(1)"])
page("head", "output the first part of files", "head [OPTION]... [FILE]...", "Print the first 10 lines of each FILE to standard output.",
     [("-n, --lines=[-]NUM", "print the first NUM lines; with a leading '-', all but the last NUM lines"), ("-c, --bytes=[-]NUM", "print the first NUM bytes")], ["head -n 5 /var/log/messages"], ["tail(1)"])
page("tail", "output the last part of files", "tail [OPTION]... [FILE]...", "Print the last 10 lines of each FILE to standard output.",
     [("-n, --lines=[+]NUM", "output the last NUM lines; with +NUM, start at line NUM"), ("-f, --follow", "output appended data as the file grows (Ctrl-C to stop)"),
      ("-F", "same as --follow=name --retry"), ("-c, --bytes=NUM", "output the last NUM bytes")], ["tail -f /var/log/messages", "tail -n +2 data.csv"], ["head(1)", "journalctl(1)"])
page("grep", "print lines that match patterns", "grep [OPTION]... PATTERNS [FILE]...", "Search each FILE for lines that match PATTERNS and print them. With no FILE, read standard input.",
     [("-i, --ignore-case", "ignore case distinctions"), ("-v, --invert-match", "select non-matching lines"), ("-r, -R, --recursive", "read all files under each directory"),
      ("-n, --line-number", "prefix each line of output with its line number"), ("-c, --count", "print only a count of selected lines per FILE"),
      ("-E, --extended-regexp", "PATTERNS are extended regular expressions"), ("-F, --fixed-strings", "PATTERNS are strings"), ("-w, --word-regexp", "match only whole words"),
      ("-l, --files-with-matches", "print only the names of files with matches"), ("-A, -B, -C NUM", "print NUM lines of trailing, leading or both contexts"), ("-q, --quiet", "suppress all output; exit status only")],
     ["grep -rn 'ExecStart' /etc/systemd/system", "grep -v '^#' /etc/ssh/sshd_config | grep -v '^$'"], ["sed(1)", "awk(1)"])
page("sed", "stream editor for filtering and transforming text", ["sed [OPTION]... {script} [input-file]..."], "Sed is a stream editor: it applies the script to each line of input.",
     [("-n, --quiet, --silent", "suppress automatic printing of pattern space"), ("-e SCRIPT", "add the script to the commands to be executed"), ("-i[SUFFIX], --in-place", "edit files in place (makes a backup if SUFFIX is given)"),
      ("-E, -r", "use extended regular expressions"), ("-s, --separate", "consider files as separate")],
     ["sed -i 's/^Port 22/Port 2222/' /etc/ssh/sshd_config", "sed -n '10,20p' file", "sed '/^#/d' file"], ["awk(1)", "grep(1)"])
page("awk", "pattern scanning and processing language", "awk [options] 'program' [file ...]", "awk reads input lines, splits them into fields ($1, $2 ...) and runs the program's pattern { action } pairs.",
     [("-F fs", "use fs for the input field separator"), ("-v var=value", "assign value to variable var before the program begins")],
     ["awk '{print $1}' access.log | sort | uniq -c | sort -rn | head", "awk -F: '$3 >= 1000 {print $1}' /etc/passwd"], ["sed(1)", "grep(1)"])
page("sort", "sort lines of text files", "sort [OPTION]... [FILE]...", "Write sorted concatenation of all FILE(s) to standard output.",
     [("-n, --numeric-sort", "compare according to string numerical value"), ("-r, --reverse", "reverse the result of comparisons"), ("-k, --key=KEYDEF", "sort via a key; KEYDEF gives location and type"),
      ("-t, --field-separator=SEP", "use SEP instead of non-blank to blank transition"), ("-u, --unique", "output only the first of equal lines"), ("-h, --human-numeric-sort", "compare human readable numbers (e.g., 2K 1G)")],
     ["sort -t, -k3 -n data.csv", "du -sh * | sort -h"], ["uniq(1)"])
page("uniq", "report or omit repeated lines", "uniq [OPTION]... [INPUT [OUTPUT]]", "Filter adjacent matching lines from INPUT. Input must be sorted for uniq to see all duplicates.",
     [("-c, --count", "prefix lines by the number of occurrences"), ("-d, --repeated", "only print duplicate lines, one for each group"), ("-u, --unique", "only print unique lines")],
     ["sort file | uniq -c | sort -rn"], ["sort(1)"])
page("cut", "remove sections from each line of files", "cut OPTION... [FILE]...", "Print selected parts of lines from each FILE to standard output.",
     [("-d, --delimiter=DELIM", "use DELIM instead of TAB for field delimiter"), ("-f, --fields=LIST", "select only these fields"), ("-c, --characters=LIST", "select only these characters")],
     ["cut -d: -f1 /etc/passwd"], ["awk(1)"])
page("wc", "print newline, word, and byte counts for each file", "wc [OPTION]... [FILE]...", "Print newline, word and byte counts for each FILE.",
     [("-l, --lines", "print the newline counts"), ("-w, --words", "print the word counts"), ("-c, --bytes", "print the byte counts")], ["wc -l /etc/passwd"], ["cat(1)"])
page("find", "search for files in a directory hierarchy", "find [starting-point...] [expression]", "Search the directory trees rooted at each starting-point, evaluating the expression for each file.",
     [("-name PATTERN", "base of file name matches shell pattern (quote it)"), ("-type f|d|l", "file is of type regular file, directory or symlink"), ("-mtime N", "modified N*24 hours ago (+N older, -N newer)"),
      ("-size N[ckMG]", "file uses N units of space (+N larger, -N smaller)"), ("-user NAME / -perm MODE", "owned by NAME / has permission bits MODE (-4000 = setuid)"),
      ("-delete", "delete files; evaluate -depth first"), ("-exec COMMAND {} ;", "run COMMAND on each file ({} is the file name)"), ("-print0", "print names separated by NUL (use with xargs -0)"), ("-maxdepth N", "descend at most N levels")],
     ["find /var/log -name '*.log' -mtime +30 -delete", "find / -xdev -type f -size +100M", "find / -perm -4000 -type f"], ["xargs(1)", "locate(1)"])
page("xargs", "build and execute command lines from standard input", "xargs [options] [command [initial-arguments]]", "Read items from standard input and execute command with them as arguments.",
     [("-0, --null", "items are terminated by NUL, not whitespace"), ("-n MAX", "use at most MAX arguments per command line"), ("-I REPL", "replace REPL in the command with each input line"), ("-r", "do not run the command if the input is empty")],
     ["find . -name '*.tmp' -print0 | xargs -0 rm -f"], ["find(1)"])
page("tar", "an archiving utility", "tar [OPTION...] [FILE]...", "Create, list and extract archives.",
     [("-c / -x / -t", "create / extract / list an archive"), ("-f ARCHIVE", "use archive file ARCHIVE"), ("-z / -j / -J", "filter through gzip / bzip2 / xz"), ("-v", "verbosely list files processed"),
      ("-C DIR", "change to DIR before performing any operations"), ("-p", "preserve permissions when extracting"), ("--selinux / --xattrs", "save and restore SELinux contexts / extended attributes")],
     ["tar -czf /root/etc.tar.gz /etc", "tar -tzf backup.tar.gz | head", "tar -xzf backup.tar.gz -C /restore"], ["gzip(1)"])
page("chmod", "change file mode bits", ["chmod [OPTION]... MODE[,MODE]... FILE...", "chmod [OPTION]... OCTAL-MODE FILE..."], "Change the mode of each FILE to MODE. MODE can be symbolic (u+rwx,g-w,o=) or octal (0755).",
     [("-R, --recursive", "change files and directories recursively"), ("-v, --verbose", "output a diagnostic for every file processed"), ("-c, --changes", "like verbose but report only when a change is made")],
     ["chmod 750 /srv/app", "chmod u+x script.sh", "chmod g+s /srv/shared", "chmod +t /srv/drop"], ["chown(1)", "umask(1)"])
page("chown", "change file owner and group", "chown [OPTION]... [OWNER][:[GROUP]] FILE...", "Change the owner and/or group of each FILE to OWNER and/or GROUP.",
     [("-R, --recursive", "operate on files and directories recursively"), ("-v, --verbose", "output a diagnostic for every file processed"), ("--reference=RFILE", "use RFILE's owner and group")],
     ["chown -R uploadd:uploadd /var/spool/uploadd", "chown :wheel /srv/shared"], ["chmod(1)", "chgrp(1)"])
page("chgrp", "change group ownership", "chgrp [OPTION]... GROUP FILE...", "Change the group of each FILE to GROUP.", [("-R, --recursive", "operate on files and directories recursively")], ["chgrp -R atlas-dev /srv/projects/atlas"], ["chown(1)"])
page("ln", "make links between files", "ln [OPTION]... TARGET LINK_NAME", "Create a link to TARGET with the name LINK_NAME. Hard links by default.",
     [("-s, --symbolic", "make symbolic links instead of hard links"), ("-f, --force", "remove existing destination files"), ("-n", "treat LINK_NAME as a normal file if it is a symlink to a directory")], ["ln -sf /opt/app/v2 /opt/app/current"], ["readlink(1)"])
page("df", "report file system space usage", "df [OPTION]... [FILE]...", "Show information about the file system on which each FILE resides, or all file systems by default.",
     [("-h, --human-readable", "print sizes in powers of 1024 (e.g., 1023M)"), ("-i, --inodes", "list inode information instead of block usage"), ("-T, --print-type", "print file system type"),
      ("-x, --exclude-type=TYPE", "limit listing to file systems not of type TYPE"), ("-P, --portability", "use the POSIX output format")], ["df -hT", "df -i /var"], ["du(1)", "lsblk(8)"])
page("du", "estimate file space usage", "du [OPTION]... [FILE]...", "Summarize device usage of the set of FILEs, recursively for directories.",
     [("-h, --human-readable", "print sizes in human readable format"), ("-s, --summarize", "display only a total for each argument"), ("-x, --one-file-system", "skip directories on different file systems"),
      ("-d, --max-depth=N", "print the total for a directory only if it is N or fewer levels below the argument"), ("-a, --all", "write counts for all files, not just directories")], ["du -xh --max-depth=1 /var | sort -h"], ["df(1)"])
page("mount", "mount a filesystem", ["mount [-t type] [-o options] device dir", "mount -a [-t type]", "mount"], "All files accessible in a Unix system are arranged in one big tree. The mount command attaches the filesystem found on a device to that tree. With no arguments it lists the mounted filesystems.",
     [("-a, --all", "mount all filesystems (of the given types) mentioned in fstab(5), except those marked noauto"), ("-t, --types TYPE", "limit the set of filesystem types"),
      ("-o, --options LIST", "comma-separated mount options (ro, rw, noatime, nofail, defaults ...)"), ("-o remount,ro", "change the options of an already mounted filesystem")],
     ["mount -a", "mount /dev/sdb1 /data", "mount -o remount,ro /"], ["umount(8)", "findmnt(8)", "fstab(5)"], )
page("umount", "unmount filesystems", "umount [-fl] {directory|device}", "The umount command detaches the mentioned filesystem(s) from the file hierarchy. It fails with 'target is busy' while a process uses it.",
     [("-l, --lazy", "detach the filesystem now and clean up all references as soon as it is no longer busy"), ("-f, --force", "force an unmount (in case of an unreachable NFS system)")],
     ["umount /backup", "lsof +f -- /backup  # who is holding it"], ["mount(8)", "lsof(8)", "fuser(1)"])
page("findmnt", "find a filesystem", "findmnt [options] [device|mountpoint]", "findmnt lists all mounted filesystems or searches for a filesystem.",
     [("-n, --noheadings", "do not print a header line"), ("-o, --output LIST", "define output columns (TARGET, SOURCE, FSTYPE, OPTIONS, SIZE, UUID)"), ("--verify", "check /etc/fstab for common mistakes (unreachable sources, missing targets)")],
     ["findmnt /data", "findmnt --verify"], ["mount(8)", "fstab(5)"])
page("blkid", "locate/print block device attributes", "blkid [options] [device...]", "Print UUID, LABEL and TYPE of block devices. Use these UUIDs in /etc/fstab.", [("-o value -s UUID", "print only the value of a tag")], ["blkid /dev/sdb1"], ["lsblk(8)", "fstab(5)"])
page("lsblk", "list block devices", "lsblk [options] [device...]", "lsblk lists information about all available or the specified block devices in a tree-like format.",
     [("-f, --fs", "output info about filesystems (FSTYPE, LABEL, UUID, MOUNTPOINTS)"), ("-p, --paths", "print complete device path")], ["lsblk -f"], ["blkid(8)", "df(1)"])
page("ps", "report a snapshot of the current processes", "ps [options]", "ps displays information about a selection of the active processes.",
     [("aux", "BSD style: all processes with user-oriented format"), ("-ef", "every process, full format"), ("-o col,col", "user-defined format (pid,ppid,user,%cpu,%mem,etime,cmd)"), ("--sort=-%cpu", "sort by CPU use, highest first"), ("-p PID", "select by process ID")],
     ["ps aux --sort=-%cpu | head", "ps -o pid,ppid,etime,cmd -p 1"], ["top(1)", "pgrep(1)"])
page("kill", "send a signal to a process", ["kill [-signal|-s signal] pid...", "kill -l"], "The command kill sends the specified signal to the specified processes or process groups. The default signal is TERM (15).",
     [("-9, -KILL", "cannot be caught or ignored: use only after TERM failed"), ("-HUP / -1", "many daemons reload their configuration"), ("-l", "list signal names"), ("%N", "(bash) address job number N")], ["kill 1234", "kill -HUP $(pidof sshd)"], ["pkill(1)", "killall(1)"])
page("top", "display Linux processes", "top [options]", "The top program provides a dynamic real-time view of a running system. Press q to quit, P to sort by CPU, M by memory, k to kill.",
     [("-b", "batch mode: output suitable for files and pipes"), ("-n N", "number of iterations before ending"), ("-p PID", "monitor only these PIDs"), ("-u USER", "monitor only processes of USER")], ["top -b -n 1 | head -15"], ["ps(1)", "free(1)"])
page("free", "display amount of free and used memory in the system", "free [options]", "free displays the total amount of free and used physical and swap memory in the system.",
     [("-h, --human", "show human-readable output"), ("-m / -g", "display the amount of memory in mebibytes / gibibytes"), ("-s N", "repeat printing every N seconds")], ["free -h"], ["top(1)", "vmstat(8)"])
page("uptime", "tell how long the system has been running", "uptime [options]", "uptime gives a one line display of the current time, how long the system has been running, how many users and the load averages for 1, 5 and 15 minutes.",
     [("-p, --pretty", "show uptime in pretty format"), ("-s, --since", "system up since, in yyyy-mm-dd HH:MM:SS format")], ["uptime -s"], ["who(1)", "last(1)"])
page("who", "show who is logged on", "who [OPTION]...", "Print information about users who are currently logged in.", [("-b, --boot", "time of last system boot"), ("-r, --runlevel", "print current runlevel")], ["who -b"], ["last(1)", "w(1)"])
page("last", "show a listing of last logged in users", "last [options] [username...] [tty...]", "last searches back through /var/log/wtmp and displays a list of all users logged in (and out) since that file was created. 'last reboot' lists the system boots.",
     [("-x, --system", "display system shutdown entries and run level changes"), ("-n N", "limit the output to N lines")], ["last reboot", "last -x | head"], ["who(1)", "lastlog(8)"])
page("date", "print or set the system date and time", "date [OPTION]... [+FORMAT]", "Display the current time in the given FORMAT, or set the system date.",
     [("-u, --utc", "print or set Coordinated Universal Time"), ("-d, --date=STRING", "display time described by STRING"), ("-I", "output date in ISO 8601 format"), ("+%F %T", "format: YYYY-MM-DD HH:MM:SS")], ["date +%F_%H%M", "date -u"], ["timedatectl(1)"])
page("id", "print real and effective user and group IDs", "id [OPTION]... [USER]", "Print user and group information for the specified USER, or for the current user.", [("-u / -g / -G", "print only the effective user ID / group ID / all group IDs"), ("-n", "print a name instead of a number"), ("-Z", "print only the security context")], ["id deploy"], ["groups(1)", "whoami(1)"])
page("useradd", "create a new user or update default new user information", "useradd [options] LOGIN", "Create a new user account using the values specified on the command line plus the default values from the system.",
     [("-m, --create-home", "create the user's home directory"), ("-s, --shell SHELL", "login shell (/sbin/nologin for service accounts)"), ("-r, --system", "create a system account (UID below 1000)"), ("-G, --groups GROUPS", "supplementary groups"),
      ("-g, --gid GROUP", "primary group"), ("-u, --uid UID", "numeric user ID"), ("-d, --home-dir DIR", "home directory"), ("-c, --comment TEXT", "GECOS field"), ("-e, --expiredate DATE", "account expiration date")],
     ["useradd -r -s /sbin/nologin svc-batch", "useradd -m -G wheel alice"], ["usermod(8)", "userdel(8)", "passwd(1)"])
page("usermod", "modify a user account", "usermod [options] LOGIN", "The usermod command modifies the system account files to reflect the changes that are specified on the command line.",
     [("-aG GROUPS", "append the user to the supplementary groups (without -a the user is REMOVED from all other groups)"), ("-s SHELL", "new login shell"), ("-L / -U", "lock / unlock the user's password"),
      ("-e DATE", "set the date on which the account will be disabled"), ("-d DIR -m", "new home directory, moving the contents")], ["usermod -aG wheel alice", "usermod -L bob"], ["useradd(8)", "gpasswd(1)"])
page("passwd", "update user's authentication tokens", "passwd [options] [LOGIN]", "The passwd command updates a user's authentication tokens (password).",
     [("-l / -u", "lock / unlock the named account"), ("-S, --status", "report the password status of the account"), ("-e, --expire", "immediately expire the password: it must be changed at next login"), ("-d, --delete", "delete the password"),
      ("-n / -x / -w", "minimum / maximum / warning days")], ["passwd -S alice", "passwd -e alice"], ["chage(1)", "usermod(8)"])
page("chage", "change user password expiry information", "chage [options] LOGIN", "The chage command changes the number of days between password changes and the date of the last password change.",
     [("-l, --list", "show account aging information"), ("-M, --maxdays N", "maximum number of days a password may be used (-1 = never expires)"), ("-m, --mindays N", "minimum days between changes"), ("-W, --warndays N", "days of warning before expiry"),
      ("-E, --expiredate DATE", "date on which the ACCOUNT expires (-1 removes it)"), ("-I, --inactive N", "days after expiry before the account is locked"), ("-d, --lastday N", "date of last password change (0 forces a change at next login)")],
     ["chage -l alice", "chage -M 90 -W 14 alice"], ["passwd(1)", "shadow(5)"])
page("su", "run a command with substitute user and group ID", "su [options] [-] [user [argument...]]", "su allows commands to be run with a substitute user and group ID. '-' gives a login shell with the target user's environment.", [("-c, --command=COMMAND", "pass COMMAND to the shell"), ("-l, --login", "make the shell a login shell")], ["su - deploy -c 'ulimit -n'"], ["sudo(8)"])
page("sudo", "execute a command as another user", "sudo [-u user] command", "sudo allows a permitted user to execute a command as the superuser or another user, as specified by the security policy (/etc/sudoers and /etc/sudoers.d).",
     [("-l", "list the allowed (and forbidden) commands for the invoking user"), ("-u USER", "run the command as USER"), ("-i", "run a login shell as the target user"), ("-k", "invalidate the cached credentials")], ["sudo -l", "sudo -u apache id"], ["sudoers(5)", "visudo(8)"])
page("visudo", "edit the sudoers file", "visudo [-c] [-f sudoers]", "visudo edits the sudoers file in a safe fashion, checking the syntax before installing it. A syntax error in a sudoers file can lock everyone out of sudo.", [("-c, --check", "check the existing sudoers file for errors"), ("-f FILE", "edit or check FILE (use for /etc/sudoers.d drop-ins)")], ["visudo -c", "visudo -cf /etc/sudoers.d/ops"], ["sudoers(5)"])
page("crontab", "maintain crontab files for individual users", "crontab [-u user] [-e|-l|-r] [file]", "crontab is the program used to install, deinstall or list the tables used to drive the cron daemon.", [("-l", "display the current crontab"), ("-e", "edit the current crontab"), ("-r", "remove the current crontab"), ("-u USER", "operate on USER's crontab (root only)")], ["crontab -l", "crontab -u backup -l"], ["crontab(5)", "crond(8)"])
page("systemctl", "control the systemd system and service manager", "systemctl [OPTIONS...] COMMAND [UNIT...]", "systemctl may be used to introspect and control the state of the systemd system and service manager.",
     [("start / stop / restart / reload UNIT", "activate, deactivate, restart or reload a unit"), ("enable [--now] / disable UNIT", "enable or disable a unit at boot (--now also starts or stops it)"), ("status UNIT", "show runtime status, main PID and the latest log lines"),
      ("is-active / is-enabled / is-failed UNIT", "query a unit (exit status 0 when true)"), ("cat UNIT", "print the unit file and drop-ins as systemd sees them"), ("daemon-reload", "reload unit files after editing them"),
      ("mask / unmask UNIT", "link the unit to /dev/null so it cannot be started / undo that"), ("reset-failed [UNIT]", "reset the failed state"), ("list-units --failed", "list failed units"), ("list-unit-files", "list installed unit files and their enablement"),
      ("set-default / get-default", "set or print the default boot target"), ("show -p Prop UNIT", "print properties (MainPID, ExecStart, LimitNOFILE, MemoryMax ...)"), ("reboot / poweroff", "shut down and reboot / power off")],
     ["systemctl enable --now chronyd", "systemctl status sshd", "systemctl daemon-reload && systemctl restart app", "systemctl list-units --failed"], ["journalctl(1)", "systemd.unit(5)", "systemd.service(5)"])
page("journalctl", "query the systemd journal", "journalctl [OPTIONS...] [MATCHES...]", "journalctl may be used to query the contents of the systemd journal as written by systemd-journald.",
     [("-u, --unit=UNIT", "show messages for the specified unit"), ("-b [ID][-N]", "show messages from a specific boot (-b 0 current, -b -1 previous; needs persistent storage)"), ("--list-boots", "show the list of boots in the journal"), ("-n, --lines=N", "show the most recent N lines"),
      ("-f, --follow", "follow new entries (Ctrl-C to stop)"), ("-p, --priority=LEVEL", "filter by priority (err, warning ...)"), ("--since / --until", "date range, e.g. --since '1 hour ago'"), ("-x", "add explanatory help texts"), ("-e", "jump to the end of the pager"), ("-k", "kernel messages only"), ("--no-pager", "do not pipe output into a pager")],
     ["journalctl -u sshd -b --no-pager", "journalctl -p err -b", "journalctl --list-boots"], ["systemctl(1)", "systemd-journald(8)"])
page("ss", "another utility to investigate sockets", "ss [options] [FILTER]", "ss is used to dump socket statistics. It shows information similar to netstat.",
     [("-l, --listening", "display only listening sockets"), ("-t / -u", "TCP / UDP sockets"), ("-n, --numeric", "do not resolve service names"), ("-p, --processes", "show the process using the socket"), ("-a, --all", "display both listening and non-listening sockets")],
     ["ss -ltnp", "ss -tn state established"], ["ip(8)", "lsof(8)"])
page("ip", "show / manipulate routing, network devices, interfaces and tunnels", "ip [OPTIONS] OBJECT { COMMAND | help }", "ip is the main tool of the iproute2 suite. Changes made with ip are runtime only: they are lost at reboot unless NetworkManager (nmcli) stores them.",
     [("addr [show|add|del] ...", "protocol (IP) addresses on a device"), ("link [show|set] DEV up|down", "network devices"), ("route [show|add|del|get] ...", "routing table entries"), ("neigh show", "ARP/neighbour table"), ("-br / -s / -4", "brief / statistics / IPv4 only")],
     ["ip -br addr", "ip route add 10.50.0.0/16 via 10.30.0.1", "ip route get 8.8.8.8"], ["nmcli(1)", "ss(8)"])
page("firewall-cmd", "firewalld command line client", "firewall-cmd [OPTIONS...]", "firewall-cmd is the command line client of the firewalld daemon. Without --permanent a change applies to the RUNTIME configuration only and is lost on reload or reboot.",
     [("--state", "check whether the firewalld daemon is active"), ("--list-all [--zone=Z]", "list everything enabled in the zone"), ("--add-service=S / --add-port=P/proto", "enable a service / a port (runtime, or permanent with --permanent)"), ("--permanent", "apply to the permanent configuration"),
      ("--reload", "reload the permanent configuration into the runtime"), ("--runtime-to-permanent", "save the current runtime configuration as permanent"), ("--get-active-zones", "zones with interfaces or sources"), ("--add-source=CIDR", "bind a source network to a zone"), ("--add-rich-rule='RULE'", "add a rich rule")],
     ["firewall-cmd --permanent --add-service=https && firewall-cmd --reload", "firewall-cmd --list-all"], ["firewalld.zone(5)"])
page("nmcli", "command-line tool for controlling NetworkManager", "nmcli [OPTIONS] OBJECT { COMMAND | help }", "nmcli is used to create, display, edit, delete, activate, and deactivate network connections. Profiles are persistent.",
     [("connection show [NAME]", "list profiles / show one"), ("connection modify NAME setting.prop value", "e.g. ipv4.method manual ipv4.addresses 10.30.0.21/24 ipv4.gateway 10.30.0.1 ipv4.dns 10.20.0.2"), ("connection up|down NAME", "activate or deactivate the profile"),
      ("device status", "devices and their state"), ("+ipv4.routes / -ipv4.dns", "append to / remove from a list property")], ["nmcli connection modify eth0 ipv4.gateway 10.20.0.1 && nmcli connection up eth0"], ["ip(8)"])
page("dnf", "DNF package manager", "dnf [options] COMMAND [args]", "DNF is the package manager of RHEL 9.",
     [("install / remove / update PKG", "install, remove or update packages"), ("search / info / provides PKG|FILE", "find packages"), ("repolist [--all]", "list enabled (or all) repositories"), ("history [undo N]", "transaction history"), ("config-manager --set-enabled REPO", "enable a repository"),
      ("-y, --assumeyes", "answer yes to all questions"), ("--enablerepo= / --disablerepo=", "enable or disable repos for one command"), ("clean all / makecache", "refresh the metadata cache")], ["dnf install -y httpd", "dnf repolist --all"], ["rpm(8)", "subscription-manager(8)"])
page("rpm", "RPM Package Manager", "rpm [options]", "rpm is a powerful package manager used to build, install, query, verify, update and erase individual software packages.",
     [("-qa", "query all installed packages"), ("-qf FILE", "which package owns FILE"), ("-ql PKG", "list the files of PKG"), ("-V PKG / -Va", "verify the files of PKG / of everything (S size, 5 digest, M mode, T mtime changed)"), ("--import KEY", "import a GPG key"), ("-qi PKG", "package information")],
     ["rpm -qf /usr/bin/curl", "rpm -V curl", "rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-corp"], ["dnf(8)"])
page("curl", "transfer a URL", "curl [options / URLs]", "curl is a tool to transfer data from or to a server, using one of the supported protocols.",
     [("-s / -S", "silent / show errors even when silent"), ("-o FILE / -O", "write output to FILE / to a file named like the URL"), ("-I, --head", "show the response headers only"), ("-L", "follow redirects"), ("-k, --insecure", "skip certificate verification (diagnosis only)"),
      ("-w '%{http_code}'", "print a value after the transfer"), ("-v", "verbose: request and response headers"), ("--resolve H:P:IP", "force a name to an address"), ("-X METHOD / -d DATA / -H HDR", "method, body, header")], ["curl -s -o /dev/null -w '%{http_code}\\n' http://localhost:8444/"], ["wget(1)", "openssl(1)"])
page("ssh", "OpenSSH remote login client", "ssh [options] [user@]hostname [command]", "ssh logs into a remote machine and executes commands on it.", [("-i FILE", "identity (private key) file"), ("-p PORT", "port to connect to"), ("-v", "verbose (debug authentication)"), ("-o OPTION=VALUE", "set an option, e.g. StrictHostKeyChecking=no")], ["ssh -p 2222 deploy@10.20.0.15", "ssh -v -i ~/.ssh/id_ed25519 deploy@host"], ["scp(1)", "ssh-keygen(1)", "sshd_config(5)"])
page("scp", "OpenSSH secure file copy", "scp [options] source ... target", "scp copies files between hosts on a network using ssh.", [("-P PORT", "port (capital P)"), ("-r", "recursively copy directories"), ("-i FILE", "identity file")], ["scp -P 2222 app.tar.gz deploy@host:/tmp/"], ["ssh(1)", "rsync(1)"])
page("rsync", "a fast, versatile, remote (and local) file-copying tool", "rsync [OPTION...] SRC... [DEST]", "Rsync copies files either to or from a remote host, or locally on the current host.", [("-a, --archive", "archive mode (recursive, preserve perms, times, owner, symlinks)"), ("-v / -n", "verbose / dry run"), ("--delete", "delete extraneous files from the destination"), ("-z", "compress during transfer"), ("-e 'ssh -p 2222'", "specify the remote shell")], ["rsync -avn /srv/app/ /backup/app/"], ["scp(1)", "cp(1)"])
page("diff", "compare files line by line", "diff [OPTION]... FILES", "Compare FILES line by line.", [("-u", "unified context"), ("-r", "recursively compare directories"), ("-q", "report only when files differ")], ["diff -u sshd_config.orig /etc/ssh/sshd_config"], ["cmp(1)"])
page("stat", "display file or file system status", "stat [OPTION]... FILE...", "Display file or file system status.", [("-c FORMAT", "use the specified FORMAT (%a octal mode, %U owner, %s size, %C SELinux context)"), ("-f", "display file system status instead of file status")], ["stat -c '%a %U:%G %n' /etc/shadow"], ["ls(1)"])
page("setenforce", "modify the mode SELinux is running in", "setenforce [ Enforcing | Permissive | 1 | 0 ]", "Use Enforcing or 1 to put SELinux in enforcing mode, Permissive or 0 for permissive mode. The change lasts until the next reboot: /etc/selinux/config decides the boot mode.", (), ["setenforce 1"], ["getenforce(8)", "selinux(8)"], )
page("getenforce", "get the current mode of SELinux", "getenforce", "getenforce reports whether SELinux is Enforcing, Permissive, or Disabled.", (), ["getenforce"], ["setenforce(8)", "sestatus(8)"])
page("restorecon", "restore file(s) default SELinux security contexts", "restorecon [-Rv] pathname...", "restorecon resets the labels of files to the defaults from the policy and the fcontext rules added with semanage.", [("-R, -r", "change files and directories recursively"), ("-v", "show changes in file labels"), ("-n", "do not change any file labels")], ["restorecon -Rv /srv/www"], ["semanage(8)", "chcon(1)"])
page("chcon", "change file SELinux security context", "chcon [OPTION]... CONTEXT FILE...", "chcon changes the SELinux context of each FILE. The change is NOT recorded in the policy: restorecon or a relabel undoes it.", [("-t TYPE", "set the type"), ("-R", "operate recursively")], ["chcon -t httpd_sys_content_t /srv/www/index.html"], ["semanage(8)", "restorecon(8)"])
page("semanage", "SELinux Policy Management tool", "semanage {boolean|fcontext|port|login|user} [options]", "semanage is used to configure certain elements of SELinux policy without requiring modification to or recompilation from policy sources. Changes are persistent.",
     [("fcontext -a -t TYPE 'REGEX'", "add a file-context rule (e.g. '/srv/www(/.*)?'); apply it with restorecon"), ("fcontext -a -e SRC DST", "make DST labelled like SRC (equivalence rule)"), ("port -a -t TYPE -p tcp N", "label a port"), ("port -l | grep http", "list port labels"), ("boolean -l / -m --on B", "list booleans / persistently set one")],
     ["semanage port -a -t http_port_t -p tcp 8444"], ["restorecon(8)", "setsebool(8)"])
page("getfacl", "get file access control lists", "getfacl [-R] file ...", "For each file, getfacl displays the file name, owner, the group, and the Access Control List (ACL).", [("-R", "list the ACLs of all files and directories recursively")], ["getfacl /srv/projects/atlas"], ["setfacl(1)"])
page("setfacl", "set file access control lists", "setfacl [-bkndRLP] { -m|-M|-x|-X ... } file ...", "This utility sets Access Control Lists (ACLs) of files and directories.", [("-m ACL", "modify the ACL, e.g. u:alice:rwx, g:team:rx"), ("-d", "apply to the default ACL (inherited by new files)"), ("-R", "recursive"), ("-x ACL", "remove entries"), ("-b", "remove all extended entries")], ["setfacl -R -m g:atlas-dev:rwX /srv/projects/atlas", "setfacl -d -m g:atlas-dev:rwX /srv/projects/atlas"], ["getfacl(1)", "chmod(1)"])
page("lvextend", "add space to a logical volume", "lvextend [-L|--size Size] [-l|--extents Number] [-r|--resizefs] LV [PV ...]", "lvextend extends the size of a logical volume. With -r the filesystem is grown too.", [("-L +5G", "grow by 5 GiB (without + the absolute size)"), ("-l +100%FREE", "use all free space of the VG"), ("-r, --resizefs", "resize the filesystem (xfs_growfs / resize2fs) together with the LV")], ["lvextend -r -L +5G /dev/rhel/home"], ["xfs_growfs(8)", "vgs(8)"])
page("logrotate", "rotates, compresses, and mails system logs", "logrotate [-dfv] config_file", "logrotate is designed to ease administration of systems that generate large numbers of log files.", [("-d, --debug", "dry run: print what would be done"), ("-f, --force", "force a rotation even if not needed"), ("-v", "verbose")], ["logrotate -d /etc/logrotate.d/app"], ["logrotate.conf(5)"])
page("hostnamectl", "query and change the system hostname", "hostnamectl [OPTIONS...] COMMAND ...", "hostnamectl may be used to query and change the system hostname. set-hostname writes /etc/hostname (persistent).", [("status", "show the current hostnames"), ("set-hostname NAME", "set the static hostname")], ["hostnamectl set-hostname app-01"], ["hostname(1)"])
page("timedatectl", "control the system time and date", "timedatectl [OPTIONS...] COMMAND ...", "timedatectl may be used to query and change the system clock and its settings.", [("status", "show time, time zone and NTP status"), ("set-timezone ZONE", "set the system time zone (e.g. Europe/Berlin)"), ("set-ntp true|false", "enable or disable NTP synchronization")], ["timedatectl set-timezone Europe/Berlin"], ["chronyc(1)"])
page("sysctl", "configure kernel parameters at runtime", "sysctl [options] [variable[=value]]", "sysctl is used to modify kernel parameters at runtime. A value set with -w is lost at reboot: persist it in /etc/sysctl.d/*.conf.", [("-a", "display all values"), ("-w VAR=VALUE", "set a runtime value"), ("--system", "load settings from all system configuration files"), ("-p [FILE]", "load settings from a file (default /etc/sysctl.conf)")], ["sysctl -w net.ipv4.ip_forward=1", "sysctl --system"], ["sysctl.d(5)"])
page("dmesg", "print or control the kernel ring buffer", "dmesg [options]", "dmesg is used to examine or control the kernel ring buffer.", [("-T", "human-readable timestamps"), ("-l LEVEL", "restrict output to the given levels (err, warn)"), ("-w", "wait for new messages")], ["dmesg -T | tail"], ["journalctl(1)"])
page("man", "an interface to the system reference manuals", "man [section] page", "man is the system's manual pager. Each page argument is normally the name of a program, utility or function.", [("-k KEYWORD", "search the short descriptions (apropos)"), ("-f NAME", "show the one-line description (whatis)")], ["man 5 fstab", "man -k firewall"], ["whatis(1)", "apropos(1)"])
page("history", "bash command history", "history [n] | history -c | history -d offset", "Display the command history list with line numbers. Event designators: !! last command, !n command n, !string last command starting with string, !$ last argument, ^old^new quick substitution.", [("-c", "clear the history list"), ("-d N", "delete the entry at position N")], ["history | grep systemctl", "!!", "sudo !!"], ["bash(1)"])
page("jobs", "bash job control", ["jobs [-lp]", "fg [%n]", "bg [%n]"], "Run a command in the background with a trailing &. Ctrl-Z suspends the foreground job; bg resumes it in the background, fg brings it back; kill %n ends it; wait waits for background jobs.", [("jobs -l", "include process IDs"), ("fg %1 / bg %1", "foreground / background job 1")], ["sleep 300 &", "jobs", "fg %1"], ["bash(1)"])

page("fstab", "static information about the filesystems", "/etc/fstab", "Each line has six fields: device (a /dev path, UUID=, LABEL=), mount point, filesystem type, mount options, dump flag, fsck order. A mandatory entry whose device is missing makes systemd stop the boot in emergency mode; add nofail to make a mount optional. After editing run systemctl daemon-reload.",
     [("defaults", "rw, suid, dev, exec, auto, nouser, async"), ("nofail", "do not report errors for this device if it does not exist"), ("noauto", "do not mount with mount -a or at boot"), ("_netdev", "filesystem needs the network (NFS, iSCSI)")], ["UUID=7c1d9e04-... /data xfs defaults 0 0"], ["mount(8)", "blkid(8)", "findmnt(8)"], 5)
page("crontab", "files used to schedule the execution of programs", "/etc/crontab, /etc/cron.d/*, user crontabs", "Fields: minute hour day-of-month month day-of-week [user] command. Files in /etc/cron.d and /etc/crontab have a USER field; per-user crontabs (crontab -e) do not. A % in the command is turned into a newline unless escaped as \\%. cron runs jobs with a minimal PATH.",
     [("*/5 * * * *", "every five minutes"), ("0 2 * * 1-5", "02:00 on weekdays"), ("@reboot", "run once at startup")], ["0 2 * * * root /usr/local/bin/nightly-backup.sh"], ["crontab(1)", "crond(8)"], 5)
page("sudoers", "default sudo security policy module", "/etc/sudoers, /etc/sudoers.d/*", "Rules: user host=(runas) [NOPASSWD:] commands, e.g. %wheel ALL=(ALL) ALL. Include files in /etc/sudoers.d must be mode 0440 and syntactically valid; one bad file can disable sudo for everybody. Check with visudo -c.", (), ["%oncall ALL=(root) /usr/bin/systemctl restart app, /usr/bin/journalctl -u app"], ["sudo(8)", "visudo(8)"], 5)
page("systemd.unit", "unit configuration", "/etc/systemd/system/*.service, /usr/lib/systemd/system/*.service", "Unit files have [Unit], [Service] and [Install] sections. Files in /etc/systemd/system override /usr/lib/systemd/system; a drop-in directory NAME.service.d/*.conf overrides single settings (clear a list setting with an empty assignment first). [Install] WantedBy= decides what enable links; without it enable reports 'static'. After editing, run systemctl daemon-reload.",
     [("ExecStart=", "command to run (absolute path)"), ("User= / Group=", "run as this account (status 217/216 if it does not exist)"), ("EnvironmentFile=", "read KEY=value lines; a leading - makes a missing file ignorable"), ("WorkingDirectory=", "chdir before exec (status 200/CHDIR if missing)"),
      ("Restart= / RestartSec=", "restart policy (on-failure, always) and delay"), ("LimitNOFILE= / MemoryMax= / CPUQuota=", "resource limits"), ("WantedBy=multi-user.target", "[Install] target that pulls the unit in at boot")], ["systemctl cat sshd"], ["systemctl(1)", "systemd.service(5)"], 5)
page("passwd", "password file", "/etc/passwd", "One line per account: name:x:UID:GID:comment:home:shell. A shell of /sbin/nologin refuses interactive logins; passwords are in /etc/shadow.", (), ["getent passwd deploy"], ["shadow(5)", "useradd(8)"], 5)
page("sysctl.conf", "sysctl preload/configuration file", "/etc/sysctl.conf, /etc/sysctl.d/*.conf", "Files are applied at boot in lexical order of their base names (/etc over /run over /usr/lib for equal names); a later file wins. A leading '-' ignores errors for that key. `sysctl --system` applies them all now.", (), ["echo 'net.ipv4.ip_forward = 1' > /etc/sysctl.d/90-forward.conf"], ["sysctl(8)"], 5)
page("logrotate.conf", "rotates, compresses, and mails system logs", "/etc/logrotate.d/*", "Each stanza: a path glob, then directives: daily|weekly, rotate N, compress, missingok, notifempty, create MODE USER GROUP, su USER GROUP (needed when the log directory is writable by a non-root group), postrotate ... endscript.", (), ["/var/log/app/*.log {\\n    weekly\\n    rotate 4\\n    compress\\n}"], ["logrotate(8)"], 5)
page("tmpfiles.d", "configuration for creation, deletion and cleaning of files and directories", "/usr/lib/tmpfiles.d, /etc/tmpfiles.d", "Lines: Type Path Mode User Group Age. D empties the directory at boot and creates it; d only creates it; x excludes a path from cleaning; R removes at boot. A file in /etc/tmpfiles.d with the same name as one in /usr/lib/tmpfiles.d replaces it. /tmp is emptied at boot by tmp.conf; /var/tmp is cleaned by age.", (), ["x /tmp/keep-*"], ["systemd-tmpfiles(8)"], 5)

ONE = {k[0]: v[0] for k, v in P.items()}


def _title(name: str, section: int) -> str:
    return f"{name.upper()}({section})"


def render_man(name: str, section: int) -> str:
    one, syn, desc, opts, ex, see = P[(name, section)]
    t = _title(name, section)
    lines = [f"{t:<30}{'Linux Programmer\'s Manual':^20}{t:>30}", "", "NAME", f"       {name} - {one}", "", "SYNOPSIS"]
    lines += [f"       {s}" for s in syn]
    lines += ["", "DESCRIPTION", f"       {desc}"]
    if opts:
        lines += ["", "OPTIONS" if section == 1 else "OPTIONS AND SETTINGS"]
        for flag, text in opts:
            lines += [f"       {flag}", f"              {text}"]
    if ex:
        lines += ["", "EXAMPLES"] + [f"       {e}" for e in ex]
    if see:
        lines += ["", "SEE ALSO", "       " + ", ".join(see)]
    lines += ["", f"[condensed manual page: the lab terminal ships the options used in the exercises; `{name} --help` prints the usage]"]
    return "\n".join(lines)


def help_text(name: str) -> str | None:
    key = (name, 1)
    if key not in P:
        return None
    one, syn, desc, opts, ex, see = P[key]
    lines = [f"Usage: {syn[0]}", f"{one[0].upper() + one[1:]}.", ""]
    for flag, text in opts:
        lines.append(f"  {flag:<28}{text}")
    if ex:
        lines += ["", "Examples:"] + [f"  {e}" for e in ex]
    return "\n".join(lines)


def man(shell, p: list[str]) -> tuple[str, int]:
    cmd = p[0]
    args = [a for a in p[1:]]
    if cmd == "whatis" or (cmd == "man" and args[:1] == ["-f"]):
        names = [a for a in args if not a.startswith("-")]
        if not names:
            return "whatis what?", 1
        out, code = [], 0
        for n in names:
            if n in ONE:
                secs = sorted(s for (nm, s) in P if nm == n)
                out.append(f"{n} ({secs[0]})".ljust(24) + f"- {ONE[n]}")
            else:
                out.append(f"{n}: nothing appropriate.")
                code = 16
        return "\n".join(out), code
    if cmd == "apropos" or (cmd == "man" and args[:1] == ["-k"]):
        words = [a for a in args if not a.startswith("-")]
        if not words:
            return "apropos what?", 1
        hits = [f"{n} ({sorted(s for (nm, s) in P if nm == n)[0]})".ljust(24) + f"- {d}" for n, d in sorted(ONE.items())
                if any(w.lower() in n.lower() or w.lower() in d.lower() for w in words)]
        return ("\n".join(hits), 0) if hits else (f"{words[0]}: nothing appropriate.", 16)
    pos = [a for a in args if not a.startswith("-")]
    if not pos:
        return "What manual page do you want?\nFor example, try 'man man'.", 1
    section = None
    if pos[0].isdigit() and len(pos) > 1:
        section, pos = int(pos[0]), pos[1:]
    name = pos[0]
    secs = [section] if section else [1, 5, 8]
    for s in secs:
        if (name, s) in P:
            return render_man(name, s), 0
    from . import pkgsys, shell_term
    if name in shell.state.installed_binaries:
        for pkg in shell.state.installed_packages:
            spec = pkgsys.spec_of(pkg)
            if spec and spec.summary and any(c == name for c, _p in spec.binaries):
                return (f"{_title(name, section or 1)}\n\nNAME\n       {name} - {spec.summary}\n\nDESCRIPTION\n"
                        f"       Part of {pkgsys.nevra(shell.state, pkg)}. This lab terminal carries no full manual page for it."), 0
    if name in shell_term.command_names(shell) or name in shell_term.BUILTINS:
        t = _title(name, section or 1)
        return (f"{t}\n\nNAME\n       {name}\n\n[this lab terminal has no condensed manual page for {name}; try `{name} --help`]"), 0
    where = f" in section {section}" if section else ""
    return f"No manual entry for {name}{where}" + ("\nSee 'man 7 undocumented' for help when manual pages are not available." if not section else ""), 16


def usage_for(parts: list[str]) -> str | None:
    """`cmd --help` for a documented command (only when --help is the sole flag)."""
    if len(parts) == 2 and parts[1] == "--help":
        return help_text(parts[0].rsplit("/", 1)[-1])
    return None


_ = re
