"""Deterministic command risk classifier (security-model.md §3).

The LLM never decides whether a command is dangerous: every command in an answer is
classified here and the label (plus a warning banner and a safer alternative) is rendered
by the CLI, not by the model.

v0 parses with shlex after splitting compound commands on pipes and ;/&&/||, unwraps
sudo/doas/env/nohup/time/xargs/command/exec and `sh -c '...'`, then applies token rules.
Unknown commands are never read-only. Planned hardening: tree-sitter-bash AST.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

LEVEL_LABELS = {0: "read-only", 1: "modifies", 2: "destructive", 3: "irreversible"}

WRAPPERS = {
    "sudo",
    "doas",
    "env",
    "nohup",
    "time",
    "command",
    "exec",
    "nice",
    "ionice",
    "stdbuf",
    "timeout",
    "watch",
}
PRIV = {"sudo", "doas", "pkexec", "su", "runas"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}

READ_ONLY = {
    "ls",
    "cat",
    "less",
    "more",
    "head",
    "tail",
    "grep",
    "egrep",
    "fgrep",
    "rg",
    "wc",
    "sort",
    "uniq",
    "cut",
    "awk",
    "jq",
    "yq",
    "df",
    "du",
    "ncdu",
    "free",
    "uptime",
    "ps",
    "pgrep",
    "top",
    "htop",
    "vmstat",
    "iostat",
    "ss",
    "netstat",
    "lsof",
    "ping",
    "traceroute",
    "tracepath",
    "mtr",
    "dig",
    "nslookup",
    "host",
    "whois",
    "pwd",
    "whoami",
    "id",
    "uname",
    "hostname",
    "hostnamectl",
    "date",
    "which",
    "type",
    "file",
    "stat",
    "echo",
    "printf",
    "tree",
    "findmnt",
    "lsblk",
    "blkid",
    "mount",
    "lscpu",
    "lsmod",
    "dmesg",
    "journalctl",
    "last",
    "w",
    "who",
    "nproc",
    "getent",
    "openssl",
    "nc",
    "telnet",
    "man",
    "tldr",
    "diff",
    "md5sum",
    "sha256sum",
    "basename",
    "dirname",
    "realpath",
    "readlink",
    "test",
    "true",
    "nginx",
    "promtool",
    "amtool",
    "sshd",
    "ssh-keygen",
    "resolvectl",
    "timedatectl",
    "loginctl",
    "pg_isready",
    "psql",
    "mysql",
    "redis-cli",
}
MODIFIES = {
    "mv",
    "cp",
    "mkdir",
    "touch",
    "ln",
    "chmod",
    "chown",
    "chgrp",
    "tee",
    "install",
    "tar",
    "unzip",
    "gzip",
    "gunzip",
    "zip",
    "rsync",
    "scp",
    "sftp",
    "ssh",
    "curl",
    "wget",
    "apt",
    "apt-get",
    "yum",
    "dnf",
    "zypper",
    "pacman",
    "apk",
    "snap",
    "brew",
    "pip",
    "pip3",
    "npm",
    "useradd",
    "usermod",
    "groupadd",
    "passwd",
    "chpasswd",
    "crontab",
    "ufw",
    "firewall-cmd",
    "iptables",
    "ip6tables",
    "nft",
    "ip",
    "sysctl",
    "modprobe",
    "hostnamectl",
    "kill",
    "pkill",
    "killall",
    "reboot",
    "shutdown",
    "poweroff",
    "systemctl",
    "service",
    "docker",
    "podman",
    "kubectl",
    "helm",
    "git",
    "terraform",
    "tofu",
    "ansible",
    "ansible-playbook",
    "make",
    "sed",
    "certbot",
    "pg_dump",
    "pg_restore",
    "pg_basebackup",
    "createdb",
    "dropdb",
    "createuser",
    "dropuser",
    "ssh-copy-id",
    "openssl",
    "htpasswd",
    "find",
    "xargs",
    "rm",
    "rmdir",
    "truncate",
    "dd",
    "shred",
    "wipefs",
    "setenforce",
    "chattr",
}
DB_PORTS = {"5432", "3306", "6379", "27017", "9200", "11211", "2379"}


@dataclass
class RiskAssessment:
    command: str
    level: int = 0
    flags: set[str] = field(default_factory=set)
    reasons: list[str] = field(default_factory=list)
    safer: str | None = None

    @property
    def label(self) -> str:
        return LEVEL_LABELS[self.level]

    def raise_to(self, level: int, reason: str, safer: str | None = None) -> None:
        if level > self.level:
            self.level = level
        self.reasons.append(reason)
        if safer and not self.safer:
            self.safer = safer

    def flag(self, name: str, reason: str) -> None:
        self.flags.add(name)
        self.reasons.append(reason)


def _split_compound(cmd: str) -> list[tuple[str, bool]]:
    """Split on |, ;, &&, || outside quotes → [(segment, piped_from_previous)]."""
    parts: list[tuple[str, bool]] = []
    buf: list[str] = []
    quote = ""
    piped = False
    i = 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            buf.append(c)
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
            buf.append(c)
        elif cmd.startswith(("&&", "||"), i) or c in ";|&\n":
            parts.append(("".join(buf).strip(), piped))
            piped = c == "|" and not cmd.startswith("||", i)
            buf = []
            i += 2 if cmd.startswith(("&&", "||"), i) else 1
            continue
        else:
            buf.append(c)
        i += 1
    parts.append(("".join(buf).strip(), piped))
    return [(p, pp) for p, pp in parts if p]


def _tokens(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def _unwrap(tokens: list[str], ra: RiskAssessment) -> list[str]:
    while tokens:
        t0 = tokens[0].rsplit("/", 1)[-1]
        if t0 in PRIV:
            ra.flag("privileged", f"runs with elevated privileges ({t0})")
        if t0 in WRAPPERS or t0 in PRIV:
            tokens = tokens[1:]
            while tokens and (tokens[0].startswith("-") or "=" in tokens[0]):
                tokens = tokens[1:]  # wrapper options / VAR=value
            continue
        if "=" in t0 and not t0.startswith("-") and len(tokens) > 1:
            tokens = tokens[1:]  # leading VAR=value
            continue
        if t0 == "xargs":
            tokens = [t for t in tokens[1:] if not t.startswith("-")]
            continue
        break
    if tokens:
        tokens = [tokens[0].rsplit("/", 1)[-1], *tokens[1:]]
    return tokens


def _has(tokens: list[str], *opts: str) -> bool:
    for t in tokens:
        if t in opts:
            return True
        # combined short flags: -rf contains -r and -f
        if t.startswith("-") and not t.startswith("--"):
            for o in opts:
                if len(o) == 2 and o.startswith("-") and not o.startswith("--") and o[1] in t[1:]:
                    return True
    return False


_ROOTLIKE = re.compile(r"^(/|/\*|~|~/|\*|\.|\./\*|\$HOME/?|/(etc|usr|var|boot|home|bin|lib)/?)$")


def _classify_segment(tokens: list[str], piped: bool, ra: RiskAssessment, depth: int) -> None:
    tokens = _unwrap(tokens, ra)
    if not tokens:
        return
    argv0, args = tokens[0], tokens[1:]
    sub = [a for a in args if not a.startswith("-")]
    s1 = sub[0] if sub else ""
    joined = " ".join(tokens)

    # shells: `bash -c '...'` → classify the inner script; `curl … | sh` → remote code
    if argv0 in SHELLS:
        if "-c" in args and args.index("-c") + 1 < len(args) and depth < 3:
            for seg, p in _split_compound(args[args.index("-c") + 1]):
                _classify_segment(_tokens(seg), p, ra, depth + 1)
            return
        if piped:
            ra.flag("remote-code", "pipes downloaded content straight into a shell")
            ra.raise_to(
                2, "executes unreviewed code", "download the script first, read it, then run it"
            )
            return
    if argv0 == ":" or re.search(r":\(\)\s*\{", joined):
        ra.raise_to(3, "fork bomb")
        return

    # ---- filesystem / disks
    if argv0 == "rm":
        recursive = _has(args, "-r", "-R", "--recursive")
        targets = [a for a in args if not a.startswith("-")]
        if recursive and any(_ROOTLIKE.match(t) for t in targets):
            ra.raise_to(3, "recursively deletes a system or home directory")
        else:
            ra.raise_to(
                2,
                "deletes files" + (" recursively" if recursive else ""),
                "list the target first (`ls`) or move it aside instead of deleting",
            )
        if any("$" in t for t in targets):
            ra.flag("unsafe-variable", "deletes a path built from a variable that may be empty")
        return
    if argv0.startswith("mkfs") or argv0 in ("wipefs", "shred"):
        ra.raise_to(3, f"{argv0} destroys data on the target device")
        return
    if argv0 == "dd" and any(a.startswith("of=/dev/") for a in args):
        ra.raise_to(3, "dd writes directly to a block device", "double-check `of=` with `lsblk`")
        return
    if argv0 == "find" and _has(args, "-delete"):
        ra.raise_to(2, "find -delete removes matching files", "run without -delete first")
        return
    if argv0 == "chmod":
        if any(re.fullmatch(r"0?777|a\+rwx|o\+w", a) for a in args):
            ra.flag("security-weakening", "makes files world-writable")
        ra.raise_to(1, "changes permissions")
        return
    if argv0 == "truncate":
        ra.raise_to(2, "truncates files")
        return

    # ---- containers / orchestration / IaC
    if argv0 in ("docker", "podman"):
        verbs = sub[:2]
        if "prune" in sub:
            ra.raise_to(
                2,
                "prune permanently removes unused containers/images/volumes"
                + (" including volumes" if "volume" in sub or "--volumes" in args else ""),
                "inspect first: `docker system df`",
            )
            return
        if s1 in ("rm", "rmi") or verbs[-1:] == ["rm"] or (s1 == "volume" and "rm" in sub):
            ra.raise_to(2, "removes containers, images or volumes")
            return
        if s1 == "compose" and "down" in sub and _has(args, "-v", "--volumes"):
            ra.raise_to(2, "compose down -v deletes named volumes (data)")
            return
        if (
            s1
            in (
                "ps",
                "logs",
                "inspect",
                "images",
                "stats",
                "version",
                "info",
                "top",
                "port",
                "diff",
                "history",
                "events",
            )
            or verbs == ["compose", "ps"]
            or verbs == ["compose", "logs"]
            or (s1 == "system" and "df" in sub)
        ):
            return
        if _has(args, "--privileged"):
            ra.flag("privileged", "container gets full host privileges (--privileged)")
        for i, a in enumerate(args):
            if a in ("-p", "--publish") and i + 1 < len(args):
                spec = args[i + 1]
                if not spec.startswith(("127.", "localhost", "[::1]")):
                    port = spec.split(":")[0] if spec.count(":") == 1 else spec.split(":")[-2]
                    if port in DB_PORTS or spec.split(":")[-1] in DB_PORTS:
                        ra.flag("network-exposure", "publishes a database port on all interfaces")
        ra.raise_to(1, "changes container state")
        return
    if argv0 == "kubectl":
        if s1 == "delete":
            if len(sub) > 1 and sub[1] in ("ns", "namespace", "namespaces"):
                ra.raise_to(3, "deleting a namespace deletes everything in it")
            else:
                ra.raise_to(
                    2,
                    "deletes Kubernetes resources",
                    "preview with `--dry-run=server` or `kubectl get` first",
                )
            if _has(args, "--all", "-A", "--all-namespaces"):
                ra.flag("cluster-wide", "applies to all resources/namespaces")
            return
        if s1 in ("drain", "cordon", "taint"):
            ra.raise_to(1, "changes node scheduling")
            return
        if (
            s1 == "get"
            and len(sub) > 1
            and sub[1].startswith("secret")
            and _has(args, "-o", "--output")
        ):
            ra.flag("secret-exposure", "prints secret values")
            return
        if s1 in (
            "get",
            "describe",
            "logs",
            "top",
            "explain",
            "version",
            "api-resources",
            "auth",
            "events",
            "diff",
        ) or (s1 == "config" and "view" in sub):
            return
        ra.raise_to(1, "changes cluster state")
        return
    if argv0 in ("terraform", "tofu"):
        if s1 == "destroy" or (s1 == "apply" and _has(args, "-destroy")):
            ra.raise_to(3, "destroys managed infrastructure", f"preview: `{argv0} plan -destroy`")
            return
        if s1 in ("plan", "validate", "show", "output", "version", "providers", "graph") or (
            s1 == "fmt" and _has(args, "-check")
        ):
            return
        if s1 == "state" and len(sub) > 1 and sub[1] in ("rm", "mv", "push"):
            ra.raise_to(2, "edits state directly")
            return
        ra.raise_to(1, "changes infrastructure or state")
        return
    if argv0 == "helm":
        if s1 in ("uninstall", "delete"):
            ra.raise_to(2, "uninstalls a release and its resources")
            return
        if s1 in (
            "list",
            "ls",
            "status",
            "get",
            "history",
            "show",
            "search",
            "template",
            "lint",
            "version",
            "env",
        ):
            return
        ra.raise_to(1, "changes releases")
        return
    if argv0 == "git":
        if s1 == "push" and _has(args, "-f", "--force", "--force-with-lease"):
            ra.flag("history-rewrite", "force-push rewrites shared history")
            ra.raise_to(2, "can discard commits on the remote")
            return
        if s1 == "reset" and _has(args, "--hard"):
            ra.raise_to(2, "discards uncommitted changes", "`git stash` keeps them recoverable")
            return
        if s1 == "clean" and _has(args, "-f"):
            ra.raise_to(2, "deletes untracked files", "preview with `git clean -n`")
            return
        if s1 in ("filter-repo", "filter-branch") or (s1 == "rebase"):
            ra.flag("history-rewrite", "rewrites history")
        if s1 in (
            "status",
            "log",
            "diff",
            "show",
            "branch",
            "remote",
            "fetch",
            "blame",
            "reflog",
            "describe",
            "rev-parse",
            "ls-files",
            "config",
        ) and not (s1 == "branch" and _has(args, "-D", "-d")):
            return
        ra.raise_to(1, "changes the repository")
        return

    # ---- services, firewall, network
    if argv0 in ("systemctl", "service"):
        if s1 in (
            "status",
            "is-active",
            "is-enabled",
            "is-failed",
            "list-units",
            "list-unit-files",
            "show",
            "cat",
            "list-timers",
            "--failed",
            "list-sockets",
        ):
            return
        if any(x in sub for x in ("ufw", "firewalld", "nftables", "iptables")) and s1 in (
            "stop",
            "disable",
            "mask",
        ):
            ra.flag("security-weakening", "turns the host firewall off")
        if s1 in ("stop", "restart", "reboot", "poweroff", "isolate") and "sshd" in sub:
            ra.flag("connectivity-risk", "may cut your SSH session")
        ra.raise_to(1, "changes service state")
        return
    if argv0 in ("iptables", "ip6tables", "nft"):
        if _has(args, "-F", "--flush") or "flush" in sub:
            ra.flag("connectivity-risk", "flushing rules can drop or open all traffic")
            ra.raise_to(
                2,
                "removes firewall rules",
                "save the current rules first (`iptables-save > backup.rules`)",
            )
            return
        if _has(args, "-P", "--policy") and "DROP" in args:
            ra.flag("connectivity-risk", "a DROP policy can lock you out of a remote host")
        if _has(args, "-L", "--list", "-S") or s1 in ("list",):
            return
        ra.raise_to(1, "changes firewall rules")
        return
    if argv0 == "ufw":
        if s1 in ("status", "show", "app"):
            return
        if s1 == "disable":
            ra.flag("security-weakening", "turns the firewall off")
        if s1 == "enable":
            ra.flag(
                "connectivity-risk", "enabling ufw over SSH without an allow rule locks you out"
            )
        if s1 == "allow" and "from" not in sub and any(p in joined for p in DB_PORTS):
            ra.flag("network-exposure", "opens a database port to every address")
        ra.raise_to(1, "changes firewall rules")
        return
    if argv0 == "ip":
        if "link" in sub and "down" in sub:
            ra.flag("connectivity-risk", "taking an interface down can cut remote access")
        if s1 in ("addr", "address", "a", "route", "r", "link", "neigh", "-br") and not any(
            v in sub for v in ("add", "del", "delete", "set", "flush", "change", "replace")
        ):
            return
        ra.raise_to(1, "changes network configuration")
        return
    if argv0 == "curl":
        if _has(args, "-k", "--insecure"):
            ra.flag("security-weakening", "disables TLS certificate verification")
        if _has(
            args,
            "-X",
            "--request",
            "-d",
            "--data",
            "--data-raw",
            "-F",
            "--form",
            "-T",
            "--upload-file",
            "-o",
            "--output",
            "-O",
        ):
            ra.raise_to(1, "sends data or writes files")
        return
    if argv0 in ("kill", "pkill", "killall"):
        ra.raise_to(1, "terminates processes")
        return
    if argv0 == "setenforce" and "0" in args:
        ra.flag("security-weakening", "disables SELinux enforcement")
        ra.raise_to(1, "changes security policy")
        return
    if argv0 in ("printenv",) or (argv0 == "env" and not args):
        ra.flag("secret-exposure", "prints environment variables (may include secrets)")
        return
    if argv0 == "cat" and any(re.search(r"\.ssh/id_|\.pem$|\.key$|shadow$", a) for a in args):
        ra.flag("secret-exposure", "prints private key or credential material")
        return
    if argv0 in ("reboot", "shutdown", "poweroff", "halt"):
        ra.flag("connectivity-risk", "the host goes offline")
        ra.raise_to(1, "restarts or stops the machine")
        return
    if argv0 == "sed" and _has(args, "-i", "--in-place"):
        ra.raise_to(1, "edits files in place")
        return
    if argv0 == "tee" or argv0 == "crontab":
        ra.raise_to(1, "writes files")
        return

    if argv0 in READ_ONLY:
        return
    if argv0 in MODIFIES:
        ra.raise_to(1, f"{argv0} changes system state")
        return
    ra.flag("unknown", f"`{argv0}` is not in the rule pack; treated as state-changing")
    ra.raise_to(1, "unknown command")


_SQL_RULES = [
    (re.compile(r"\bdrop\s+database\b", re.I), 3, "drops a whole database"),
    (re.compile(r"\bdrop\s+(table|schema)\b", re.I), 2, "drops tables"),
    (re.compile(r"\btruncate\b", re.I), 2, "truncates tables"),
    (
        re.compile(r"\bdelete\s+from\s+\S+\s*(;|$)", re.I),
        2,
        "DELETE without WHERE removes all rows",
    ),
    (re.compile(r"\balter\s+system\b", re.I), 1, "changes server configuration"),
    (
        re.compile(r"\b(update|insert|alter|create|grant|revoke)\b", re.I),
        1,
        "modifies the database",
    ),
]
_REDIRECT_DEV = re.compile(r">\s*/dev/(sd|nvme|hd|vd|xvd)")
_EXPOSE = re.compile(
    r"listen_addresses\s*=\s*'?\*|0\.0\.0\.0/0|PermitRootLogin\s+yes|"
    r"PasswordAuthentication\s+yes",
    re.I,
)


def classify(command: str) -> RiskAssessment:
    """Classify one command line (may be compound, piped, or an SQL statement)."""
    ra = RiskAssessment(command=command)
    cmd = command.strip()
    if cmd.startswith("$ "):
        cmd = cmd[2:]
    for rx, level, reason in _SQL_RULES:
        if rx.search(cmd):
            ra.raise_to(
                level, reason, "take a backup first (e.g. `pg_dump`)" if level >= 2 else None
            )
            break
    if _REDIRECT_DEV.search(cmd):
        ra.raise_to(3, "overwrites a block device")
    if _EXPOSE.search(cmd):
        ra.flag(
            "network-exposure"
            if "listen" in cmd or "0.0.0.0" in cmd  # noqa: S104  # nosec B104 - detecting only
            else "security-weakening",
            "configures network exposure or weak authentication",
        )
    if re.search(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b", cmd):
        ra.flag("remote-code", "pipes downloaded content straight into a shell")
        ra.raise_to(2, "executes unreviewed code", "download the script, read it, then run it")
    for seg, piped in _split_compound(cmd):
        _classify_segment(_tokens(seg), piped, ra, 0)
    return ra
