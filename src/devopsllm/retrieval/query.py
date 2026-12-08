"""Rule-based query analysis (ADR-005 step 1): no LLM call on the hot path."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

QUERY_CLASSES = (
    "command",
    "troubleshooting",
    "configuration",
    "security",
    "architecture",
    "conceptual",
)

# fmt: off
STOPWORDS = frozenset([
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could", "do",
    "does", "doing", "for", "from", "get", "got", "had", "has", "have", "how", "i", "if", "in",
    "into", "is", "it", "its", "me", "my", "of", "on", "or", "our", "should", "so", "than",
    "that", "the", "their", "them", "then", "there", "these", "this", "to", "use", "used",
    "using", "was", "we", "what", "when", "where", "which", "while", "who", "why", "will",
    "with", "would", "you", "your", "want", "wants", "need", "needs", "way", "best", "please",
    "show", "tell", "make", "find",
])
# fmt: on

# software hint → `documents.software` values it maps to
_SOFTWARE_HINTS: dict[str, tuple[str, ...]] = {
    r"\bdocker|dockerfile|compose\b|container image": ("docker",),
    r"\bkubectl|kubernetes|\bk8s\b|\bpods?\b|deployment|daemonset|statefulset|ingress|"
    r"crashloopbackoff|configmap|namespace": ("kubernetes",),
    r"\bhelm\b|chart": ("helm",),
    r"\bnginx\b|proxy_pass|server_name|location block": ("nginx",),
    r"\btraefik\b": ("traefik",),
    r"postgres|\bpsql\b|pg_hba|pg_dump|\bvacuum\b": ("postgresql",),
    r"systemd|systemctl|journalctl|\bunit file|\.service\b|\btimer\b": ("systemd",),
    r"\bssh\b|sshd|ssh-keygen|authorized_keys|\bscp\b": ("openssh",),
    r"prometheus|promql|alertmanager|scrape": ("prometheus",),
    r"opentofu|\btofu\b|terraform|\.tf\b": ("opentofu",),
    r"\bowasp\b|xss|csrf|injection": ("security",),
}

_CLASS_RULES: list[tuple[str, str]] = [
    (
        "troubleshooting",
        r"\b(debug|troubleshoot|fail(s|ed|ing)?|error|crash|stuck|keeps|"
        r"not working|doesn'?t|won'?t|cannot|can'?t|refused|timeout|"
        r"restarting|oom|denied|broken|why (is|does))\b",
    ),
    (
        "security",
        r"\b(secur\w*|harden\w*|tls|ssl|certificate|expose|firewall|permission|"
        r"secret|password|auth\w*|vulnerab\w*|root login|least privilege)\b",
    ),
    (
        "architecture",
        r"\b(architect\w*|design|high availability|\bha\b|disaster recovery|"
        r"scal(e|ing|ability)|trade-?offs?|replication|failover)\b",
    ),
    (
        "configuration",
        r"\b(configur\w*|config|set ?up|settings?|enable|disable|directive|"
        r"option|parameter)\b",
    ),
    (
        "command",
        r"\b(how (do|to|can)|command|list|show|check|find|run|delete|remove|create|"
        r"restart|stop|start|kill|inspect)\b",
    ),
]

_IDENT_RE = re.compile(
    r"(?:--?[A-Za-z][\w-]*|[A-Za-z_][\w]*(?:[-_.:/][\w]+)+|"
    r"[a-z]+[A-Z]\w*|[A-Z][a-z]+[A-Z]\w*|[A-Z][A-Z0-9_]{2,})"
)
_WORD_RE = re.compile(r"[A-Za-z0-9_][\w.:/-]*")


@dataclass
class QueryAnalysis:
    text: str
    query_class: str
    software: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)  # content words for BM25
    identifiers: list[str] = field(default_factory=list)  # flags, snake/dotted names, CamelCase
    quoted: list[str] = field(default_factory=list)  # "exact error strings"


def analyze(query: str) -> QueryAnalysis:
    q = query.strip()
    low = q.lower()
    qclass = "conceptual"
    for name, rx in _CLASS_RULES:
        if re.search(rx, low):
            qclass = name
            break
    software: list[str] = []
    for rx, names in _SOFTWARE_HINTS.items():
        if re.search(rx, low):
            software.extend(n for n in names if n not in software)
    quoted = re.findall(r'"([^"]{3,})"', q)
    idents: list[str] = []
    for m in _IDENT_RE.findall(q):
        tok = m.strip(".:/")
        if tok and tok.lower() not in STOPWORDS and tok not in idents:
            idents.append(tok)
    terms: list[str] = []
    for w in _WORD_RE.findall(q):
        w = w.strip(".:/-").lower()
        if len(w) >= 2 and w not in STOPWORDS and w not in terms:
            terms.append(w)
    return QueryAnalysis(q, qclass, software, terms, idents, quoted)
