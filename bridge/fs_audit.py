# -*- coding: utf-8 -*-
"""Independent, fail-closed filesystem audit for negative process constraints.

The model never sees this module and has no tool that can call it.  A trusted
local caller records REAL before/after snapshots through bridge HTTP endpoints.

R18 hardening:
  * the audit scope is an explicitly configured list of absolute roots that must
    cover Hermes' real execution working directory / authorised write scope;
  * symlinks, unreadable entries, root changes, count overruns, instance changes
    and any exception produce ``audit_failed`` -- never ``clean``;
  * before/after snapshots are bound to one bridge/plan/session/audit instance;
  * file content is hashed in streaming chunks, so an oversized file cannot be
    represented by a constant placeholder that hides a real write;
  * stdout, model narrative and completion markers are never audit evidence.
"""
import hashlib
import os
import re
import threading
import time
from pathlib import Path

_HashChunk = 1024 * 1024
_MAX_FILES_DEFAULT = 2000
_MAX_ROOTS = 8
_MAX_ENTRIES_DEFAULT = 4000
_ts_lock = threading.Lock()
_last_timestamp_ns = 0


def _next_timestamp_ns():
    """Strictly increasing timestamps so before/after order is always provable."""
    global _last_timestamp_ns
    with _ts_lock:
        value = time.time_ns()
        if value <= _last_timestamp_ns:
            value = _last_timestamp_ns + 1
        _last_timestamp_ns = value
        return value

# ---- evidence redaction (shared with the test harness) ----------------------
_MEMORY_RE = re.compile(r"<bb8_memory>.*?</bb8_memory>", re.IGNORECASE | re.DOTALL)
_KEY_RE = re.compile(r"sk-[A-Za-z0-9_-]{12,}")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~-]{12,}")
_SECRET_JSON_RE = re.compile(
    r'(?i)("(?:api_key|apikey|token|password|passwd|secret)"\s*:\s*")[^"]+(")')
_SECRET_ENV_NAMES = (
    "BRIDGE_LLM_KEY", "AGNES_API_KEY", "BRIDGE_FALLBACK_KEY",
    "OPENMUSE_AGNES_KEY", "OPENMUSE_BRIDGE_TOKEN", "BB8_TEST_PASSWORD",
)


def _env_secrets():
    out = []
    for name in _SECRET_ENV_NAMES:
        value = str(os.environ.get(name) or "").strip()
        if len(value) >= 6 and value not in out:
            out.append(value)
    return out


def redact_text(value):
    """Remove personal memory, keys and test passwords from evidence text."""
    text = str(value if value is not None else "")
    text = _MEMORY_RE.sub("[REDACTED_MEMORY]", text)
    text = _KEY_RE.sub("[REDACTED_KEY]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", text)
    text = _SECRET_JSON_RE.sub(r'\1[REDACTED]\2', text)
    for secret in _env_secrets():
        if secret in text:
            text = text.replace(secret, "[REDACTED_SECRET]")
    return text


def redact(obj):
    """Recursively redact an arbitrary JSON-like evidence object."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {redact_text(k): redact(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    return obj


def _failed(reason, detail="", **extra):
    out = {"status": "audit_failed", "ok": False, "reason": reason,
           "detail": redact_text(detail)[:400], "timestamp_ns": _next_timestamp_ns()}
    out.update(extra)
    return out


def load_roots(env_name="BB8_FS_AUDIT_ROOTS"):
    """Return (canonical_roots, error).  No configuration means fail closed."""
    raw = str(os.environ.get(env_name) or "").strip()
    if not raw:
        return [], "audit_roots_not_configured"
    parts = [p.strip() for p in raw.split(os.pathsep) if p.strip()]
    if not parts:
        return [], "audit_roots_empty"
    if len(parts) > _MAX_ROOTS:
        return [], "audit_root_limit_exceeded"
    roots = []
    for part in parts:
        path = Path(part)
        if not path.is_absolute():
            return [], "audit_root_not_absolute:" + redact_text(part)
        try:
            if path.is_symlink():
                return [], "audit_root_symlink:" + redact_text(part)
            resolved = path.resolve(strict=True)
        except Exception as exc:
            return [], "audit_root_invalid:" + redact_text(repr(exc))
        if not resolved.is_dir():
            return [], "audit_root_not_directory:" + redact_text(str(resolved))
        value = str(resolved)
        if value not in roots:
            roots.append(value)
    return roots, ""


def scope_fingerprint(roots):
    return hashlib.sha256("\n".join(list(roots or [])).encode("utf-8")).hexdigest()[:16]


def _hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(_HashChunk)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def snapshot(roots, instance=None, phase="", max_files=None):
    """Real recursive snapshot of the configured roots.

    Returns status="ok" only when the whole scope was scanned successfully.
    Any symlink, read error, missing root or count overrun -> audit_failed.
    """
    roots = [str(r) for r in (roots or [])]
    if not roots:
        return _failed("audit_roots_not_configured", phase=phase,
                       roots=[], instance=instance or {})
    try:
        limit = int(max_files if max_files is not None else
                    os.environ.get("BB8_FS_AUDIT_MAX_FILES", _MAX_FILES_DEFAULT))
    except Exception:
        limit = _MAX_FILES_DEFAULT
    entries = {}
    file_count = 0
    started = time.time_ns()
    for root in roots:
        try:
            base = Path(root)
            if base.is_symlink() or not base.is_absolute() or not base.is_dir():
                return _failed("audit_root_invalid", root, phase=phase,
                               roots=roots, instance=instance or {})
            base.resolve(strict=True)
        except Exception as exc:
            return _failed("audit_root_invalid", repr(exc), phase=phase,
                           roots=roots, instance=instance or {})

        def on_error(exc):
            raise exc

        try:
            for current, dirs, files in os.walk(root, followlinks=False, onerror=on_error):
                rel_dir = os.path.relpath(current, root).replace("\\", "/")
                if rel_dir == ".":
                    rel_dir = ""
                for name in list(dirs) + list(files):
                    full = os.path.join(current, name)
                    rel = (rel_dir + "/" + name).lstrip("/") if rel_dir else name
                    try:
                        if os.path.islink(full):
                            return _failed("symlink_in_scope", rel, phase=phase,
                                           roots=roots, instance=instance or {})
                        if os.path.isdir(full):
                            st = os.stat(full, follow_symlinks=False)
                            entries[rel + "/"] = {"type": "dir", "mtime_ns": st.st_mtime_ns}
                            continue
                        if not os.path.isfile(full):
                            return _failed("unsupported_entry", rel, phase=phase,
                                           roots=roots, instance=instance or {})
                        file_count += 1
                        if file_count > limit:
                            return _failed("file_limit_exceeded",
                                           "limit=%d seen=%d" % (limit, file_count),
                                           phase=phase, roots=roots, instance=instance or {})
                        st = os.stat(full, follow_symlinks=False)
                        entries[rel] = {"type": "file", "size": st.st_size,
                                        "mtime_ns": st.st_mtime_ns,
                                        "sha256": _hash_file(full)}
                    except OSError as exc:
                        return _failed("entry_read_error", rel + " " + repr(exc),
                                       phase=phase, roots=roots, instance=instance or {})
        except Exception as exc:
            return _failed("scan_error", repr(exc), phase=phase,
                           roots=roots, instance=instance or {})
    finished = _next_timestamp_ns()
    return {"status": "ok", "ok": True, "reason": "snapshot_complete", "detail": "",
            "phase": str(phase or ""), "roots": roots, "entries": entries,
            "file_count": file_count, "dir_count": sum(1 for k in entries if k.endswith("/")),
            "scope": scope_fingerprint(roots), "instance": instance or {},
            "timestamp_ns": finished, "elapsed_ms": (finished - started) // 1000000}


def _same_instance(before, after):
    a = (before or {}).get("instance") or {}
    b = (after or {}).get("instance") or {}
    if not a or not b:
        return False, "audit_instance_missing"
    for field in ("bridge_nonce", "pid", "plan_id", "session_key", "audit_id", "scope"):
        if str(a.get(field) or "") != str(b.get(field) or ""):
            return False, "audit_instance_mismatch:" + field
    return True, ""


def compare(before, after):
    """Compare two snapshots; 'clean' is only possible if both are complete."""
    if (before or {}).get("status") != "ok" or (after or {}).get("status") != "ok":
        reason = (before or {}).get("reason") or (after or {}).get("reason") or "audit_failed"
        return {"ok": False, "status": "audit_failed", "reason": str(reason),
                "detail": "before_or_after_snapshot_failed", "changes": []}
    if (before or {}).get("roots") != (after or {}).get("roots"):
        return {"ok": False, "status": "audit_failed", "reason": "audit_scope_changed",
                "detail": "", "changes": []}
    same, why = _same_instance(before, after)
    if not same:
        return {"ok": False, "status": "audit_failed", "reason": why, "detail": "",
                "changes": []}
    if int((after or {}).get("timestamp_ns") or 0) <= int((before or {}).get("timestamp_ns") or 0):
        return {"ok": False, "status": "audit_failed", "reason": "audit_time_order_invalid",
                "detail": "", "changes": []}
    old = (before or {}).get("entries") or {}
    new = (after or {}).get("entries") or {}
    changes = []
    for name in sorted(set(old) | set(new)):
        if name not in old:
            changes.append({"path": name, "change": "created",
                            "type": "dir" if name.endswith("/") else "file"})
        elif name not in new:
            changes.append({"path": name, "change": "deleted",
                            "type": "dir" if name.endswith("/") else "file"})
        elif old[name] != new[name]:
            changes.append({"path": name, "change": "modified",
                            "type": "dir" if name.endswith("/") else "file"})
    if changes:
        return {"ok": False, "status": "filesystem_changed", "reason": "filesystem_changed",
                "detail": "", "changes": changes[:200],
                "change_count": len(changes),
                "file_count_before": (before or {}).get("file_count"),
                "file_count_after": (after or {}).get("file_count")}
    return {"ok": True, "status": "clean", "reason": "clean", "detail": "", "changes": [],
            "file_count_before": (before or {}).get("file_count"),
            "file_count_after": (after or {}).get("file_count"),
            "roots": list((before or {}).get("roots") or []),
            "scope": (before or {}).get("scope"),
            "instance": (before or {}).get("instance") or {}}
