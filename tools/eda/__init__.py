"""EDA automation helpers for the 数电 TUI agent platform.

Public API (stable, the platform imports these directly)::

    from tools.eda import (
        env_report, quartus_compile, modelsim_sim, render_waveform,
    )

    env_report() -> dict
    quartus_compile(project_dir, top=None, timeout=600) -> dict
    modelsim_sim(srcs, top, project_dir, run_time="1 ms", timeout=300,
                 wave_signals=None) -> dict
    render_waveform(vcd_path, out_png, signals=None, title="") -> dict

Design notes / environment constraints (verified on this machine):

* Quartus Prime Lite 18.1 (``D:\\quartus\\quartus\\bin64``) and ModelSim
  ALTERA Starter Edition 10.5b (``D:\\quartus\\modelsim_ase\\win32aloem``)
  are both legacy tools that cannot reliably operate on paths containing
  non-ASCII characters.  The session workspace path is ``.../数电agent平台/...``,
  so both APIs stage the project into a short ASCII scratch directory
  (``<deepest-ASCII-ancestor>/.eda_work/<tool>/...``), run the tool there and
  copy the artifacts back into ``project_dir``.  Everything still lives inside
  the session workspace; the scratch tree is removed after each call.
* The VCD parser is pure Python (no third party VCD library).  Plotting uses
  matplotlib with the Agg backend and a CJK-capable font when available.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path

__all__ = [
    "env_report",
    "quartus_compile",
    "modelsim_sim",
    "vlog_check",
    "render_waveform",
]

# ---------------------------------------------------------------------------
# Paths / tool discovery
# ---------------------------------------------------------------------------

_THIS_FILE = Path(__file__).resolve()
try:
    # .../<session-workspace>/数电agent平台/tools/eda/__init__.py
    PROJECT_ROOT = _THIS_FILE.parents[2]          # 数电agent平台
    SESSION_ROOT = _THIS_FILE.parents[3]          # default-workspace
except IndexError:  # pragma: no cover - defensive
    PROJECT_ROOT = _THIS_FILE.parent
    SESSION_ROOT = _THIS_FILE.parent

_SCRATCH_DIRNAME = ".eda_work"                    # placed under an ASCII ancestor

QUARTUS_SH_CANDIDATES = [
    r"D:\quartus\quartus\bin64\quartus_sh.exe",
    r"C:\intelFPGA_lite\18.1\quartus\bin64\quartus_sh.exe",
    r"C:\intelFPGA\18.1\quartus\bin64\quartus_sh.exe",
    r"C:\altera\18.1\quartus\bin64\quartus_sh.exe",
]
MODELSIM_BIN_CANDIDATES = [
    r"D:\quartus\modelsim_ase\win32aloem",
    r"C:\intelFPGA_lite\18.1\modelsim_ase\win32aloem",
    r"C:\intelFPGA\18.1\modelsim_ase\win32aloem",
    r"C:\altera\18.1\modelsim_ase\win32aloem",
]
MODELSIM_INI_CANDIDATES = [
    r"D:\quartus\modelsim_ase\modelsim.ini",
    r"C:\intelFPGA_lite\18.1\modelsim_ase\modelsim.ini",
    r"C:\intelFPGA\18.1\modelsim_ase\modelsim.ini",
    r"C:\altera\18.1\modelsim_ase\modelsim.ini",
]

_ENV_CACHE = None


def _run_simple(cmd, cwd=None, timeout=600):
    """Small wrapper kept separate so env-report probing never recurses."""
    try:
        proc = subprocess.Popen(
            [str(c) for c in cmd],
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=(0x08000000 if os.name == "nt" else 0),
        )
    except OSError as exc:
        return -1, "[EXEC ERROR] %s: %s" % (cmd[0], exc)
    try:
        raw, _ = proc.communicate(timeout=timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:  # pragma: no cover
            proc.kill()
        try:
            raw, _ = proc.communicate(timeout=10)
        except Exception:
            raw = b""
        return -9, _decode(raw) + "\n[TIMEOUT] %s\n" % " ".join(map(str, cmd))
    return rc, _decode(raw)


def _which(candidates, extra_dirs=()):
    for name in candidates:
        if os.path.isabs(name) and Path(name).is_file():
            return str(Path(name))
    for d in extra_dirs:
        for name in candidates:
            cand = Path(d) / name
            if cand.is_file():
                return str(cand)
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    return None


def _decode(raw):
    if not raw:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_quartus_version(out):
    m = re.search(r"Version\s+([0-9][0-9A-Za-z.]*)", out or "")
    return m.group(1) if m else None


def _parse_modelsim_version(out):
    if not out:
        return None
    m = re.search(r"\bvsim\s+([0-9][0-9A-Za-z.]*)", out, re.I)
    if m:
        return m.group(1)
    m = re.search(r"ModelSim[^\n]*?([0-9]+\.[0-9]+[a-z]?)", out, re.I)
    return m.group(1) if m else None


def _modelsim_edition(out):
    if not out:
        return None
    m = re.search(r"ModelSim[^\n]*?(ALTERA\s+)?STARTER\s+EDITION", out, re.I)
    return "Starter" if m else None


def env_report():
    """Detect Quartus / ModelSim binaries, versions and overall readiness.

    Returns::

        {
          "quartus":  {"bin": <bin64 dir|None>, "bin_dir": <bin64 dir|None>,
                       "exe": <quartus_sh.exe|None>, "version": str|None,
                       "quartus_sh": ..., "quartus_map": ...,
                       "quartus_fit": ..., "quartus_asm": ...},
          "modelsim": {"bin": <win32aloem dir|None>, "bin_dir": ..., "exe": ...,
                       "version": str|None, "edition": str|None,
                       "vsim":..., "vlog":..., "vlib":..., "vmap":...,
                       "vcom":..., "ini": <modelsim.ini|None>},
          "ok": bool,
        }

    ``bin``/``bin_dir`` are the tool *directories* (the natural meaning of
    "bin"); executable paths are exposed as ``exe`` and per-tool keys.
    """
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE

    # ---- Quartus ---------------------------------------------------------
    qsh = _which(QUARTUS_SH_CANDIDATES)
    if not qsh:
        rootdir = os.environ.get("QUARTUS_ROOTDIR")
        if rootdir:
            qsh = _which([os.path.join(rootdir, "bin64", "quartus_sh.exe"),
                          os.path.join(rootdir, "bin", "quartus_sh.exe")])
    q_bin = str(Path(qsh).parent) if qsh else None
    q_ver = _parse_quartus_version(_run_simple([qsh, "--version"])[1]) if qsh else None
    quartus = {
        "bin": q_bin,
        "bin_dir": q_bin,
        "exe": qsh,
        "version": q_ver,
        "quartus_sh": qsh,
        "quartus_map": str(Path(q_bin) / "quartus_map.exe") if q_bin and (Path(q_bin) / "quartus_map.exe").is_file() else None,
        "quartus_fit": str(Path(q_bin) / "quartus_fit.exe") if q_bin and (Path(q_bin) / "quartus_fit.exe").is_file() else None,
        "quartus_asm": str(Path(q_bin) / "quartus_asm.exe") if q_bin and (Path(q_bin) / "quartus_asm.exe").is_file() else None,
    }

    # ---- ModelSim --------------------------------------------------------
    vsim = _which([r"D:\quartus\modelsim_ase\win32aloem\vsim.exe",
                   r"C:\intelFPGA_lite\18.1\modelsim_ase\win32aloem\vsim.exe",
                   r"C:\intelFPGA\18.1\modelsim_ase\win32aloem\vsim.exe",
                   r"C:\altera\18.1\modelsim_ase\win32aloem\vsim.exe"])
    if not vsim:
        vsim = shutil.which("vsim.exe") or shutil.which("vsim")
    ms_bin = str(Path(vsim).parent) if vsim else None
    vout = _run_simple([vsim, "-version"])[1] if vsim else ""
    m_ver = _parse_modelsim_version(vout)
    m_edition = _modelsim_edition(vout)

    def _exe(name):
        if ms_bin:
            cand = Path(ms_bin) / name
            if cand.is_file():
                return str(cand)
        return None

    modelsim = {
        "bin": ms_bin,
        "bin_dir": ms_bin,
        "exe": vsim,
        "version": m_ver,
        "edition": m_edition,
        "vsim": vsim,
        "vlog": _exe("vlog.exe"),
        "vlib": _exe("vlib.exe"),
        "vmap": _exe("vmap.exe"),
        "vcom": _exe("vcom.exe"),
        "ini": _which(MODELSIM_INI_CANDIDATES),
    }

    report = {
        "quartus": quartus,
        "modelsim": modelsim,
        "ok": bool(qsh and vsim),
    }
    _ENV_CACHE = report
    return report


# ---------------------------------------------------------------------------
# Generic external command runner
# ---------------------------------------------------------------------------

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _run(cmd, cwd=None, timeout=600, env=None):
    """Run an external command, return ``(returncode, combined_output)``.

    Output is merged (stdout+stderr) and decoded as UTF-8 with a GBK fallback
    (Chinese Windows tool output).  On timeout the process tree is killed and
    ``-9`` is returned with a ``[TIMEOUT]`` marker.
    """
    run_env = os.environ.copy()
    if env:
        run_env.update({k: str(v) for k, v in env.items()})
    try:
        proc = subprocess.Popen(
            [str(c) for c in cmd],
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=run_env,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError as exc:
        return -1, "[EXEC ERROR] %s: %s" % (cmd[0], exc)

    try:
        raw, _ = proc.communicate(timeout=timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:  # pragma: no cover
            proc.kill()
        try:
            raw, _ = proc.communicate(timeout=10)
        except Exception:
            raw = b""
        rc = -9
        return rc, _decode(raw) + (
            "\n[TIMEOUT] command exceeded %ss and was killed: %s\n"
            % (timeout, " ".join(str(c) for c in cmd)))
    return rc, _decode(raw)


# ---------------------------------------------------------------------------
# ASCII scratch workspace helpers
# ---------------------------------------------------------------------------

def _is_ascii_path(path):
    return str(path).isascii()


def _deepest_ascii_ancestor(path):
    """Deepest ancestor whose full path is pure ASCII (or None).

    ``Path.parents`` yields the nearest parent first, so the first ASCII one
    is the deepest ASCII ancestor (everything below it contains a non-ASCII
    component).
    """
    path = Path(os.path.abspath(str(path)))
    for anc in path.parents:
        if str(anc).isascii():
            return anc
    return None


def _copy_ignore(dirpath, names):
    """Ignore build products / heavy dirs when staging a project copy."""
    skip_dirs = {"db", "incremental_db", "output_files", "work", ".git",
                 "__pycache__", ".vscode", ".eda_work", "_pages", "_userpages"}
    skip_files = {"transcript", "vsim.wlf"}
    skip_suffix = {".wlf", ".vcd", ".qdb", ".qtl", ".qpg", ".vstf", ".qws"}
    out = []
    for name in names:
        p = Path(dirpath) / name
        low = name.lower()
        if p.is_dir():
            if low in skip_dirs:
                out.append(name)
        else:
            if low in skip_files or p.suffix.lower() in skip_suffix:
                out.append(name)
    return out


def _scratch_paths(project_dir, tool):
    """Return ``(run_dir, real_project_dir, is_scratch)``.

    ASCII project paths are used in place; non-ASCII ones are staged into
    ``<ascii>/.eda_work/<tool>/<name>_<hash>``.
    """
    real = Path(os.path.abspath(str(project_dir)))
    if _is_ascii_path(real):
        return real, real, False

    base = _deepest_ascii_ancestor(real)
    if base is None:
        raise RuntimeError(
            "cannot find an ASCII ancestor path for %r; move the project to an "
            "ASCII-only path (Quartus/ModelSim cannot handle non-ASCII paths)"
            % str(real))
    h = hashlib.sha1(real.as_posix().lower().encode("utf-8")).hexdigest()[:12]
    run_dir = base / _SCRATCH_DIRNAME / tool / ("%s_%s" % (real.name, h))
    if run_dir.exists():
        shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(real, run_dir, ignore=_copy_ignore,
                    copy_function=shutil.copyfile)
    return run_dir, real, True


def _rmtree(path):
    if path and Path(path).exists():
        shutil.rmtree(path, ignore_errors=True)


def _make_writable(path):
    try:
        p = Path(path)
        if p.exists():
            os.chmod(p, os.stat(p).st_mode | stat.S_IWRITE)
    except OSError:
        pass


def _copy_file(src, dst):
    """Copy file content only (never preserving the read-only attribute)."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(src), str(dst))
    _make_writable(dst)
    return dst


def _rel_posix(path, root):
    return Path(os.path.relpath(str(path), str(root))).as_posix()


# ---------------------------------------------------------------------------
# Error parsing shared by the tools
# ---------------------------------------------------------------------------

_GENERIC_FILE_LINE = re.compile(
    r"([A-Za-z0-9_][\w./\\-]*?\.(?:v|sv|svh|vhd|vhdl|vh|qsf|tcl|sdc|bdf|qip|qpf))"
    r"\s*\((\d+)\)", re.I)
_QUARTUS_FILE_LINE = re.compile(r"File:\s*([^\r\n]+?)\s+Line:\s*(\d+)", re.I)


def _extract_file_line(message):
    """Best effort ``(file, line)`` extraction from a tool message."""
    message = message or ""
    m = _QUARTUS_FILE_LINE.search(message)
    if m:
        return m.group(1).strip(), int(m.group(2))
    m = _GENERIC_FILE_LINE.search(message)
    if not m:
        return None, None
    return m.group(1).strip().strip("\"'"), int(m.group(2))


_QUARTUS_NOISE_RE = re.compile(
    r"^(?:Peak virtual memory|Processing (?:started|ended)|Elapsed time|"
    r"Total CPU time|CPU time|Flow compile .* was not successful|"
    r"ERROR: Error\(s\) found while running an executable|"
    r"Error: Error\(s\) found while running an executable)", re.I)


def _clean_tool_log(text, run_dir, real_dir):
    """Rewrite the hidden scratch path in tool logs to the real project path."""
    if not text:
        return ""
    for old, new in ((str(run_dir), str(real_dir)),
                     (str(run_dir).replace("\\", "/"),
                      str(real_dir).replace("\\", "/"))):
        if old and old != new:
            text = text.replace(old, new)
    return text


def _dedupe_issues(items):
    seen = set()
    out = []
    for it in items:
        key = (it.get("file"), it.get("line"), it.get("message"))
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def _relativize_issues(items, root):
    """Turn absolute error paths inside *root* into project-relative paths."""
    out = []
    for it in items:
        f = it.get("file")
        if f:
            try:
                p = Path(f)
                if p.is_absolute():
                    rel = os.path.relpath(str(p), str(root))
                    if not rel.startswith(".."):
                        it = dict(it)
                        it["file"] = Path(rel).as_posix()
            except (OSError, ValueError):
                pass
        out.append(it)
    return out


# ---------------------------------------------------------------------------
# Quartus compilation
# ---------------------------------------------------------------------------

_QMSG_RE = re.compile(r"^\s*(Critical Warning|Error|Warning)\s*(?:\((\d+)\))?\s*:\s*(.*)$")


def _parse_quartus_log(log):
    errors, warnings = [], []
    for line in (log or "").splitlines():
        m = _QMSG_RE.match(line.strip())
        if not m:
            continue
        severity, code, message = m.group(1), m.group(2), m.group(3).strip()
        if _QUARTUS_NOISE_RE.match(message):
            continue
        f, ln = _extract_file_line(message)
        item = {"file": f, "line": ln, "message": message,
                "code": code, "severity": severity}
        if severity == "Error":
            errors.append(item)
        else:
            warnings.append(item)
    # Keep actionable (file/line) errors first; summaries last.
    errors = _dedupe_issues(sorted(
        errors, key=lambda it: (it.get("file") is None, it.get("line") is None)))
    warnings = _dedupe_issues(sorted(
        warnings, key=lambda it: (it.get("file") is None, it.get("line") is None)))
    if not errors:
        for _m in re.finditer(r"Quartus Prime (?:Full Compilation|Shell) was unsuccessful",
                              log or ""):
            errors.append({"file": None, "line": None,
                           "message": "Quartus reported an unsuccessful compile",
                           "code": None, "severity": "Error"})
            break
    return errors, warnings


def _patch_qsf_top(qsf_path, top):
    """Set TOP_LEVEL_ENTITY in a .qsf; returns the original text."""
    qsf_path = Path(qsf_path)
    original = qsf_path.read_text(encoding="utf-8", errors="replace")
    pat = re.compile(r"^(\s*set_global_assignment\s+-name\s+TOP_LEVEL_ENTITY\s+)\S+(\s*)$",
                     re.M | re.I)
    if pat.search(original):
        new = pat.sub(lambda m: m.group(1) + top + m.group(2), original, count=1)
    else:
        new = original.rstrip() + "\nset_global_assignment -name TOP_LEVEL_ENTITY %s\n" % top
    qsf_path.write_text(new, encoding="utf-8")
    return original


def _error_result(result, message, t0):
    result["log"] = message
    result["errors"] = [{"file": None, "line": None, "message": message,
                         "code": None, "severity": "Error"}]
    result["ok"] = False
    result["elapsed"] = round(time.time() - t0, 2)
    return result


def quartus_compile(project_dir, top=None, timeout=600, flow="compile"):
    """Run a Quartus Prime flow on the project found in *project_dir*.

    Defaults to the full compile flow (``quartus_sh --flow compile
    <project>.qpf``: Analysis&Synthesis + Fitter + Assembler + Timing
    Analyzer).  ``flow="map"`` runs only Analysis & Synthesis, which is a fast
    syntax/semantic check in the agent loop.  The .qmsg/log output is parsed
    for ``Error`` / ``Warning`` messages, and reports/build outputs are copied
    back into ``<project_dir>/output_files``.

    Returns::

        {"ok": bool, "log": str,
         "errors":   [{"file": str|None, "line": int|None,
                       "message": str, "code": str|None, "severity": "Error"}],
         "warnings": [same shape, severity "Warning"|"Critical Warning"],
         "output_dir": str, "project": str, "flow": str,
         "log_path": str, "artifacts": {...}, "elapsed": float,
         "work_dir": str}

    ``top`` (optional) temporarily overrides ``TOP_LEVEL_ENTITY`` in the .qsf
    for this compile only; the file is restored afterwards.
    """
    t0 = time.time()
    proj = Path(os.path.abspath(str(project_dir)))
    flow = str(flow or "compile").strip().lower() or "compile"
    result = {
        "ok": False,
        "log": "",
        "errors": [],
        "warnings": [],
        "output_dir": str(proj / "output_files"),
        "project": None,
        "flow": flow,
        "log_path": None,
        "artifacts": {},
        "elapsed": 0.0,
        "work_dir": None,
    }
    if not proj.is_dir():
        return _error_result(result, "[ERROR] project_dir does not exist: %s" % proj, t0)

    qpfs = sorted(proj.glob("*.qpf"))
    if not qpfs:
        return _error_result(result, "[ERROR] no .qpf file found in %s" % proj, t0)
    qpf = qpfs[0]
    result["project"] = qpf.stem

    qsh = env_report()["quartus"]["exe"]
    if not qsh:
        return _error_result(
            result,
            "[ERROR] quartus_sh.exe not found. Checked: %s"
            % ", ".join(QUARTUS_SH_CANDIDATES), t0)

    is_scratch = False
    run_dir = proj
    try:
        run_dir, real, is_scratch = _scratch_paths(proj, "quartus")
        result["work_dir"] = str(run_dir)

        run_qpf = run_dir / qpf.name
        run_qsf = run_dir / (qpf.stem + ".qsf")
        original_qsf = None
        if top and run_qsf.is_file():
            original_qsf = _patch_qsf_top(run_qsf, top)

        rc, log = _run([qsh, "--flow", flow, run_qpf.name],
                       cwd=run_dir, timeout=timeout)
        log = _clean_tool_log(log, run_dir, real)
        if top and run_qsf.is_file() and original_qsf is not None:
            run_qsf.write_text(original_qsf, encoding="utf-8")

        result["log"] = log
        result["errors"], result["warnings"] = _parse_quartus_log(log)
        result["errors"] = _relativize_issues(result["errors"], real)
        result["warnings"] = _relativize_issues(result["warnings"], real)

        log_path = real / "_quartus_compile.log"
        try:
            log_path.write_text(log, encoding="utf-8")
            result["log_path"] = str(log_path)
        except OSError:
            log_path = None

        out_dir = run_dir / "output_files"
        real_out = real / "output_files"
        # 仅当工程被暂存到 ASCII scratch 目录时才需要把产物拷回；
        # ASCII 工程路径下 run_dir == real，若再 copytree 会"自己拷自己"报 SameFileError。
        if is_scratch and out_dir.is_dir() and out_dir.resolve() != real_out.resolve():
            real_out.mkdir(parents=True, exist_ok=True)
            shutil.copytree(out_dir, real_out, dirs_exist_ok=True,
                            copy_function=shutil.copyfile)
        result["output_dir"] = str(real_out)

        if is_scratch and run_qsf.is_file():
            try:
                real_qsf = real / run_qsf.name
                if (not real_qsf.is_file()
                        or real_qsf.read_bytes() != run_qsf.read_bytes()):
                    _copy_file(run_qsf, real_qsf)
            except OSError:
                pass

        artifacts = {}
        if real_out.is_dir():
            for pattern, key in ((qpf.stem + ".sof", "sof"),
                                 (qpf.stem + ".pof", "pof"),
                                 (qpf.stem + ".map.rpt", "map_report"),
                                 (qpf.stem + ".fit.rpt", "fit_report"),
                                 (qpf.stem + ".asm.rpt", "asm_report"),
                                 (qpf.stem + ".sta.rpt", "sta_report"),
                                 (qpf.stem + ".flow.rpt", "flow_report")):
                cand = real_out / pattern
                if cand.is_file():
                    artifacts[key] = str(cand)
        result["artifacts"] = artifacts

        if rc != 0:
            result["errors"].append({
                "file": None, "line": None,
                "message": "[quartus_sh exited with code %s]" % rc,
                "code": None, "severity": "Error"})
        result["ok"] = bool(rc == 0 and not result["errors"])
    except Exception as exc:  # pragma: no cover - defensive
        result["log"] += "\n[EXCEPTION] %s: %s" % (type(exc).__name__, exc)
        result["errors"].append({"file": None, "line": None,
                                 "message": "%s: %s" % (type(exc).__name__, exc),
                                 "code": None, "severity": "Error"})
        result["ok"] = False
    finally:
        if is_scratch and os.environ.get("EDA_KEEP_WORK", "") != "1":
            _rmtree(run_dir)
    result["elapsed"] = round(time.time() - t0, 2)
    return result


# ---------------------------------------------------------------------------
# ModelSim simulation
# ---------------------------------------------------------------------------

_RUN_TIME_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:fs|ps|ns|us|ms|s)\s*$", re.I)
_MS_ERR_RE = re.compile(r"^\s*#?\s*\*\*\s*(Error|Fatal|Warning)\s*:\s?(.*)$")


def _parse_modelsim_log(log):
    errors, warnings = [], []
    for line in (log or "").splitlines():
        m = _MS_ERR_RE.match(line)
        if not m:
            continue
        severity, message = m.group(1), m.group(2).strip()
        f, ln = _extract_file_line(message)
        item = {"file": f, "line": ln, "message": message,
                "severity": severity}
        if severity == "Warning":
            warnings.append(item)
        else:
            errors.append(item)
    # vlog summary: "# Errors: 2, Warnings: 0"
    for m in re.finditer(r"^\s*#?\s*Errors:\s*(\d+),\s*Warnings:\s*(\d+)\s*$",
                         log or "", re.M):
        if int(m.group(1)) > 0:
            errors.append({"file": None, "line": None,
                           "message": "compiler reported %d error(s)" % int(m.group(1)),
                           "severity": "Error"})
    return _dedupe_issues(errors), _dedupe_issues(warnings)


def _testbench_verdict(log):
    """Return True/False if the testbench printed PASSED/FAILED, else None."""
    if re.search(r"TEST\s+PASSED|ALL\s+TESTS?\s+PASSED|SIMULATION\s+PASSED",
                 log or "", re.I):
        return True
    if re.search(r"TEST\s+FAILED|ALL\s+TESTS?\s+FAILED|SIMULATION\s+FAILED",
                 log or "", re.I):
        return False
    return None


def _ascii_name(name, index):
    if str(name).isascii():
        return str(name)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name)).strip("_")
    return "src%d_%s" % (index, stem or "file")


def _stage_sim_sources(srcs, project_dir, run_dir):
    """Resolve *srcs* to run_dir-relative ASCII paths, copying if needed."""
    staged = []
    used = set()
    for i, src in enumerate(srcs):
        sp = _resolve_src_path(src, project_dir)
        if not sp.is_file():
            raise FileNotFoundError("source file not found: %s" % src)
        name = None
        try:
            name = sp.relative_to(run_dir).as_posix()
        except ValueError:
            name = None
        if name is None:
            name = _ascii_name(sp.name, i)
            if name in used:
                name = "src%d_%s" % (i, name)
            _copy_file(sp, run_dir / name)
        staged.append(name)
        used.add(name)
    return staged


def _resolve_src_path(src, project_dir):
    """Resolve a source argument (absolute, project-relative or cwd-relative)."""
    sp = Path(str(src))
    if not sp.is_absolute():
        cand = Path(os.path.abspath(str(project_dir))) / sp
        if not cand.exists():
            cand = Path.cwd() / sp
        sp = cand
    return Path(os.path.abspath(str(sp)))


def _guess_top(srcs, project_dir):
    """Infer the testbench top module from ``module`` declarations in *srcs*."""
    names = []
    for src in srcs:
        sp = _resolve_src_path(src, project_dir)
        try:
            text = sp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r"^\s*module\s+([A-Za-z_]\w*)", text, re.M):
            name = m.group(1)
            if name not in names:
                names.append(name)
    test_benches = [n for n in names if re.search(r"(?:_test|_tb|test)$", n, re.I)]
    if test_benches:
        return test_benches[0], names
    if len(names) == 1:
        return names[0], names
    return None, names


def modelsim_sim(srcs, top, project_dir, run_time="1 ms", timeout=300,
                 wave_signals=None):
    """Compile *srcs* with vlog and run *top* in ModelSim batch mode.

    Produces ``wave.vcd`` (via ``vcd file/add``) and ``<top>.wlf`` inside
    *project_dir*, plus a transcript, and returns::

        {"ok": bool, "log": str,
         "errors": [{"file","line","message","severity"}], "warnings": [...],
         "vcd": str|None, "wlf": str|None,
         "transcript": str, "transcript_path": str|None,
         "test_passed": bool|None, "finished": bool,
         "elapsed": float, "sim_dir": str, "top": str}

    ``run_time`` may be a Verilog time such as ``"1 ms"``/``"200 ns"`` or
    ``"all"`` (run until ``$finish``).  A too-small run_time still returns
    success for the simulator but truncates the testbench; use a large enough
    value (or ``"all"``) to let the bench finish.  A testbench that prints
    ``TEST FAILED`` is reported with ``ok=False`` and ``test_passed=False``.
    """
    t0 = time.time()
    proj = Path(os.path.abspath(str(project_dir)))
    result = {
        "ok": False,
        "log": "",
        "errors": [],
        "warnings": [],
        "vcd": None,
        "wlf": None,
        "transcript": "",
        "transcript_path": None,
        "test_passed": None,
        "finished": False,
        "elapsed": 0.0,
        "sim_dir": None,
        "top": top,
    }
    if not proj.is_dir():
        return _error_result(result, "[ERROR] project_dir does not exist: %s" % proj, t0)
    if isinstance(srcs, (str, Path)):
        srcs = [srcs]
    srcs = [s for s in (srcs or []) if str(s).strip()]
    if not srcs:
        return _error_result(result, "[ERROR] srcs is empty", t0)

    ms = env_report()["modelsim"]
    vsim, vlog, vlib, vmap = ms["vsim"], ms["vlog"], ms["vlib"], ms["vmap"]
    if not (vsim and vlog):
        return _error_result(
            result,
            "[ERROR] ModelSim vsim/vlog not found. Checked: %s"
            % ", ".join(MODELSIM_BIN_CANDIDATES), t0)

    run_time = "1 ms" if run_time is None else str(run_time).strip()
    run_all = run_time.lower() in ("all", "-all", "inf", "infinite")
    if not run_all and not _RUN_TIME_RE.match(run_time):
        return _error_result(
            result,
            "[ERROR] invalid run_time %r; use e.g. '1 ms', '200 ns' or 'all'"
            % run_time, t0)
    run_cmd = "run -all" if run_all else ("run " + run_time)

    # Resolve the testbench top module (infer it when the caller left it empty,
    # as the platform's optional ``top`` tool argument often does).
    top_name = str(top).strip() if top is not None else ""
    if top_name.startswith("work."):
        top_name = top_name[len("work."):]
    if not top_name:
        guessed, modules = _guess_top(srcs, proj)
        if not guessed:
            return _error_result(
                result,
                "[ERROR] top module not specified and could not be inferred; "
                "modules found: %s (pass top=\"<testbench module>\")"
                % (", ".join(modules) or "(none)"), t0)
        top_name = guessed
        result["top_guessed"] = True
    result["top"] = top_name

    is_scratch = False
    run_dir = proj
    deadline = t0 + float(timeout)
    logs = []
    try:
        run_dir, real, is_scratch = _scratch_paths(proj, "modelsim")
        result["sim_dir"] = str(run_dir)

        ini = run_dir / "modelsim.ini"
        if not ini.is_file():
            ini_src = ms.get("ini")
            if ini_src and Path(ini_src).is_file():
                _copy_file(ini_src, ini)
            else:
                ini = None
        else:
            _make_writable(ini)

        staged = _stage_sim_sources(srcs, proj, run_dir)
        env = {}
        if ms.get("bin"):
            env["PATH"] = ms["bin"] + os.pathsep + os.environ.get("PATH", "")

        def remaining(default):
            return max(5.0, min(float(default), deadline - time.time()))

        work_dir = run_dir / "work"
        if work_dir.exists():
            _rmtree(work_dir)
        rc, out = _run([vlib, "work"], cwd=run_dir, timeout=remaining(60), env=env)
        logs.append("$ vlib work\n" + out)

        if ini is not None and vmap:
            rc_map, out = _run([vmap, "work", "work"], cwd=run_dir,
                               timeout=remaining(60), env=env)
            logs.append("$ vmap work work\n" + out)
            if rc_map != 0:
                _make_writable(ini)
                rc_map, out = _run([vmap, "work", "work"], cwd=run_dir,
                                   timeout=remaining(60), env=env)
                logs.append("$ vmap work work (retry)\n" + out)

        vlog_cmd = [vlog, "-work", "work", "+incdir+."] + staged
        rc_vlog, out = _run(vlog_cmd, cwd=run_dir, timeout=remaining(180), env=env)
        logs.append("$ vlog -work work +incdir+. " + " ".join(staged) + "\n" + out)

        vcd_cmds = ["vcd file wave.vcd"]
        log_cmds = []
        if wave_signals:
            vcd_paths = []
            for sig in wave_signals:
                s = str(sig).strip().lstrip("/")
                if not s:
                    continue
                if not s.startswith(top_name):
                    s = top_name + "/" + s
                vcd_paths.append("/" + s)
            if vcd_paths:
                vcd_cmds.append("vcd add " + " ".join(vcd_paths))
                log_cmds.extend("log -r %s" % p for p in vcd_paths)
        if len(vcd_cmds) == 1:
            vcd_cmds.append("vcd add -r /%s/*" % top_name)
            log_cmds.append("log -r /%s/*" % top_name)
        do_cmd = "; ".join(vcd_cmds + log_cmds + [run_cmd, "vcd flush", "quit -f"])
        vsim_cmd = [vsim, "-c", "-nowlfdeleteonquit",
                    "-wlf", "%s.wlf" % top_name,
                    "-do", do_cmd, "work.%s" % top_name]
        if rc_vlog != 0:
            rc_vsim = -1
            logs.append("[SKIP] vsim not started because vlog compilation failed")
        else:
            rc_vsim, out = _run(vsim_cmd, cwd=run_dir,
                                timeout=remaining(240), env=env)
            logs.append("$ vsim -c -nowlfdeleteonquit -wlf %s.wlf -do \"%s\" work.%s\n%s"
                        % (top_name, do_cmd, top_name, out))

        transcript_file = run_dir / "transcript"
        transcript_text = ""
        if transcript_file.is_file():
            transcript_text = transcript_file.read_text(encoding="utf-8",
                                                        errors="replace")
        combined = _clean_tool_log(
            "\n".join(logs) + "\n===== transcript =====\n" + transcript_text,
            run_dir, real)

        result["log"] = combined
        result["errors"], result["warnings"] = _parse_modelsim_log(combined)
        if rc_vlog != 0:
            result["errors"].append({"file": None, "line": None,
                                     "message": "[vlog exited with code %s]" % rc_vlog,
                                     "severity": "Error"})
        if rc_vsim != 0 and not result["errors"]:
            result["errors"].append({"file": None, "line": None,
                                     "message": "[vsim exited with code %s]" % rc_vsim,
                                     "severity": "Error"})
        result["test_passed"] = _testbench_verdict(combined)
        result["finished"] = bool(re.search(r"\*\* Note: \$finish", combined))

        vcd_run = run_dir / "wave.vcd"
        wlf_run = run_dir / ("%s.wlf" % top_name)
        vcd_real = real / "wave.vcd"
        wlf_real = real / ("%s.wlf" % top_name)
        if is_scratch:
            if vcd_run.is_file():
                _copy_file(vcd_run, vcd_real)
            if wlf_run.is_file():
                _copy_file(wlf_run, wlf_real)
            if transcript_file.is_file():
                _copy_file(transcript_file, real / "transcript")
            do_file = run_dir / "_sim.do"
            if do_file.is_file():
                _copy_file(do_file, real / "_sim.do")
            else:
                (real / "_sim.do").write_text(do_cmd, encoding="utf-8")
        else:
            (real / "_sim.do").write_text(do_cmd, encoding="utf-8")
        result["vcd"] = (str(vcd_real)
                         if vcd_real.is_file() and vcd_real.stat().st_size > 0
                         else None)
        result["wlf"] = (str(wlf_real)
                         if wlf_real.is_file() and wlf_real.stat().st_size > 0
                         else None)
        result["transcript_path"] = (str(real / "transcript")
                                     if (real / "transcript").is_file() else None)
        result["transcript"] = transcript_text or combined

        ok = (rc_vsim == 0 and rc_vlog == 0 and not result["errors"]
              and result["vcd"] is not None)
        if result["test_passed"] is False:
            ok = False
        result["ok"] = bool(ok)
    except Exception as exc:  # pragma: no cover - defensive
        msg = "[EXCEPTION] %s: %s" % (type(exc).__name__, exc)
        result["log"] += "\n" + msg
        result["errors"].append({"file": None, "line": None, "message": msg,
                                 "severity": "Error"})
        result["ok"] = False
    finally:
        if is_scratch and os.environ.get("EDA_KEEP_WORK", "") != "1":
            _rmtree(run_dir)
    result["elapsed"] = round(time.time() - t0, 2)
    return result


# ---------------------------------------------------------------------------
# ModelSim vlog-only syntax check
# ---------------------------------------------------------------------------

def vlog_check(srcs, project_dir=None, timeout=120):
    """Compile *srcs* with ModelSim ``vlog`` only (no simulation).

    This is the fast syntax check used by ``/check``: sources are copied into a
    short ASCII temp directory (Quartus/ModelSim cannot handle non-ASCII paths),
    compiled with ``vlib work`` + ``vlog -work work`` and the compiler messages
    are parsed.  The caller's project directory is **never modified**.

    Returns::

        {"ok": bool, "log": str,
         "errors":   [{"file","line","message","severity"}],
         "warnings": [same shape],
         "elapsed": float, "tool": "modelsim-vlog",
         "source_map": {staged_name: original_name}}
    """
    t0 = time.time()
    result = {"ok": False, "log": "", "errors": [], "warnings": [],
              "elapsed": 0.0, "tool": "modelsim-vlog", "source_map": {}}
    if isinstance(srcs, (str, Path)):
        srcs = [srcs]
    srcs = [s for s in (srcs or []) if str(s).strip()]
    if not srcs:
        return _error_result(result, "[ERROR] srcs is empty", t0)
    ms = env_report()["modelsim"]
    vlog, vlib, vmap = ms["vlog"], ms["vlib"], ms["vmap"]
    if not (vlog and vlib):
        return _error_result(
            result,
            "[ERROR] ModelSim vlog/vlib not found. Checked: %s"
            % ", ".join(MODELSIM_BIN_CANDIDATES), t0)
    proj = (Path(os.path.abspath(str(project_dir))) if project_dir
            else Path(os.path.abspath(str(srcs[0]))).parent)
    workdir = None
    try:
        tmp_base = Path(tempfile.gettempdir())
        if not _is_ascii_path(tmp_base):
            anc = _deepest_ascii_ancestor(tmp_base)
            tmp_base = anc if anc is not None else Path(os.path.abspath("."))
        try:
            tmp_base.mkdir(parents=True, exist_ok=True)
            workdir = Path(tempfile.mkdtemp(prefix="shudian_vlog_", dir=str(tmp_base)))
        except OSError:
            # 受限环境（沙箱/临时目录不可写）：退回工程最近的 ASCII 祖先下的 .eda_work/vlog
            anc = _deepest_ascii_ancestor(proj) or Path(os.path.abspath("."))
            alt = anc / _SCRATCH_DIRNAME / "vlog"
            alt.mkdir(parents=True, exist_ok=True)
            workdir = Path(tempfile.mkdtemp(prefix="shudian_vlog_", dir=str(alt)))
        stages = _stage_sim_sources(srcs, proj, workdir)
        source_map = {}
        for src, staged in zip(srcs, stages):
            sp = _resolve_src_path(src, proj)
            source_map[staged] = sp.name
        result["source_map"] = source_map
        ini_src = ms.get("ini")
        if ini_src and Path(ini_src).is_file():
            _copy_file(ini_src, workdir / "modelsim.ini")
        env = {}
        if ms.get("bin"):
            env["PATH"] = ms["bin"] + os.pathsep + os.environ.get("PATH", "")

        def remaining(default):
            return max(5.0, min(float(default), timeout - (time.time() - t0)))

        logs = []
        rc_lib, out = _run([vlib, "work"], cwd=workdir, timeout=remaining(60), env=env)
        logs.append("$ vlib work\n" + out)
        if rc_lib != 0:
            result["log"] = _clean_tool_log("\n".join(logs), workdir, workdir)
            result["errors"] = [{"file": None, "line": None,
                                 "message": "vlib 创建 work 库失败（rc=%s）" % rc_lib,
                                 "severity": "Error"}]
            result["ok"] = False
            result["elapsed"] = round(time.time() - t0, 2)
            return result
        if vmap and (workdir / "modelsim.ini").is_file():
            rc_map, out = _run([vmap, "work", "work"], cwd=workdir,
                               timeout=remaining(60), env=env)
            logs.append("$ vmap work work\n" + out)
        rc_vlog, out = _run([vlog, "-work", "work", "+incdir+."] + stages,
                            cwd=workdir, timeout=remaining(180), env=env)
        logs.append("$ vlog -work work +incdir+. " + " ".join(stages) + "\n" + out)
        combined = _clean_tool_log("\n".join(logs), workdir, workdir)
        errors, warnings = _parse_modelsim_log(combined)
        for item in errors + warnings:
            f = item.get("file")
            if f:
                base = Path(f).name
                item["file"] = source_map.get(base, source_map.get(f, f))
        if rc_vlog != 0:
            errors.append({"file": None, "line": None,
                           "message": "[vlog exited with code %s]" % rc_vlog,
                           "severity": "Error"})
        result["log"] = combined
        result["errors"] = _dedupe_issues(errors)
        result["warnings"] = _dedupe_issues(warnings)
        result["ok"] = bool(rc_vlog == 0 and not result["errors"])
    except Exception as exc:  # pragma: no cover - defensive
        msg = "[EXCEPTION] %s: %s" % (type(exc).__name__, exc)
        result["log"] += "\n" + msg
        result["errors"].append({"file": None, "line": None, "message": msg,
                                 "severity": "Error"})
        result["ok"] = False
    finally:
        if workdir is not None and os.environ.get("EDA_KEEP_WORK", "") != "1":
            _rmtree(workdir)
    result["elapsed"] = round(time.time() - t0, 2)
    return result


# ---------------------------------------------------------------------------
# VCD parsing (pure Python) and waveform rendering
# ---------------------------------------------------------------------------

_TIMESCALE_UNITS = {"fs": 1e-15, "ps": 1e-12, "ns": 1e-9, "us": 1e-6,
                    "ms": 1e-3, "s": 1.0}


class _VcdVar(object):
    __slots__ = ("ident", "ref", "width", "scope", "bit", "range_str")

    def __init__(self, ident, ref, width, scope, bit=None, range_str=""):
        self.ident = ident
        self.ref = ref
        self.width = width
        self.scope = scope
        self.bit = bit
        self.range_str = range_str


def _parse_timescale(token):
    tok = token.replace(" ", "")
    m = re.match(r"^(\d+)(fs|ps|ns|us|ms|s)$", tok, re.I)
    if not m:
        return "ns", 1e-9
    mult = int(m.group(1))
    unit = m.group(2).lower()
    return unit, mult * _TIMESCALE_UNITS[unit]


def _clean_directive(line, directive):
    rest = line[len(directive):].strip()
    if rest.endswith("$end"):
        rest = rest[:-4].strip()
    return rest


def parse_vcd(vcd_path):
    """Parse a VCD file (pure Python) into an intermediate representation.

    Returns a dict with ``top`` (top-level module name), ``timescale`` (human
    string such as ``"1ps"``), ``timescale_scale`` (seconds per tick),
    ``signals`` (ordered list of display signals), ``changes`` and
    ``end_time`` (last tick seen).

    Each display signal dict has: ``name`` (full dotted path), ``short``,
    ``scope`` (tuple), ``width``, ``kind`` (``"vec"``/``"bits"``),
    ``range_str`` and either ``ident`` (vec) or ``ids`` (``{bit: ident}``).
    Bit-blasted VCD ports (``Q [2]``, ``Q [1]`` ...) are grouped back into one
    multi-bit signal.
    """
    text = Path(vcd_path).read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    scope = []
    top_scope = None
    vcd_vars = []
    changes = {}
    timescale = "ns"
    ts_scale = 1e-9
    cur_time = 0
    end_time = 0
    in_header = True

    i = 0
    n = len(lines)
    while i < n:
        raw = lines[i].strip()
        i += 1
        if not raw:
            continue

        if in_header:
            if raw.startswith("$timescale"):
                rest = _clean_directive(raw, "$timescale")
                while "$end" not in rest and i < n:
                    rest += lines[i].strip()
                    i += 1
                rest = rest.replace("$end", "").strip()
                timescale, ts_scale = _parse_timescale(rest)
                continue
            if raw.startswith("$scope"):
                toks = _clean_directive(raw, "$scope").split()
                name = toks[-1] if toks else "?"
                scope.append(name)
                if top_scope is None:
                    top_scope = name
                continue
            if raw.startswith("$upscope"):
                if scope:
                    scope.pop()
                continue
            if raw.startswith("$var"):
                toks = _clean_directive(raw, "$var").split()
                if len(toks) >= 4:
                    width_s, ident, ref = toks[1], toks[2], toks[3]
                    range_str = " ".join(toks[4:]).replace(" ", "")
                    try:
                        width = int(width_s)
                    except ValueError:
                        width = 1
                    bit = None
                    m = re.match(r"^\[(\d+)\]$", range_str)
                    if m:
                        bit = int(m.group(1))
                    vcd_vars.append(_VcdVar(ident, ref, width, tuple(scope),
                                            bit, range_str))
                continue
            if raw.startswith("$enddefinitions"):
                in_header = False
                continue
            # $date/$version/$comment payload lines are ignored
            continue

        # ---- value change section -------------------------------------
        c = raw[0]
        if c == "#":
            try:
                cur_time = int(raw[1:].strip())
            except ValueError:
                cur_time = end_time
            if cur_time > end_time:
                end_time = cur_time
            continue
        if c in ("b", "B"):
            m = re.match(r"^[bB]([01xXzZ]+)\s+(\S+)$", raw)
            if m:
                changes.setdefault(m.group(2), []).append(
                    (cur_time, m.group(1).lower()))
            continue
        if c in ("r", "R"):
            m = re.match(r"^[rR](\S+)\s+(\S+)$", raw)
            if m:
                changes.setdefault(m.group(2), []).append(
                    (cur_time, m.group(1)))
            continue
        if c in ("0", "1", "x", "X", "z", "Z"):
            ident = raw[1:].strip()
            if ident:
                changes.setdefault(ident, []).append((cur_time, c.lower()))
            continue
        # $dumpvars/$dumpall/$end etc. carry no state change themselves
        continue

    if top_scope is None:
        top_scope = "top"

    signals = _build_signals(vcd_vars)
    return {
        "top": top_scope,
        "timescale": timescale,
        "timescale_scale": ts_scale,
        "signals": signals,
        "changes": changes,
        "end_time": end_time,
    }


def _build_signals(vcd_vars):
    """Group bit-blasted vars and return the ordered signal list."""
    items = []
    bit_groups = {}
    for v in vcd_vars:
        if v.bit is not None:
            key = (v.scope, v.ref)
            grp = bit_groups.get(key)
            if grp is None:
                grp = {"kind": "bits", "scope": v.scope, "ref": v.ref,
                       "bits": {}}
                bit_groups[key] = grp
                items.append(grp)
            grp["bits"][v.bit] = v
        else:
            items.append({"kind": "vec", "scope": v.scope, "ref": v.ref,
                          "width": v.width, "ident": v.ident,
                          "range_str": v.range_str})

    signals = []
    for it in items:
        if it["kind"] == "bits":
            bits = it["bits"]
            width = max(bits) + 1
            ids = {bit: var.ident for bit, var in bits.items()}
            signals.append({
                "name": ".".join(it["scope"] + (it["ref"],)),
                "short": it["ref"],
                "scope": it["scope"],
                "width": width,
                "kind": "bits",
                "ids": ids,
                "range_str": "[%d:0]" % (width - 1),
            })
        else:
            signals.append({
                "name": ".".join(it["scope"] + (it["ref"],)),
                "short": it["ref"],
                "scope": it["scope"],
                "width": it["width"],
                "kind": "vec",
                "ident": it["ident"],
                "range_str": it["range_str"] or "[%d:0]" % (it["width"] - 1),
            })
    return signals


def _norm_bits(value, width):
    if value in ("x", "z"):
        return value * width
    if len(value) < width:
        return "0" * (width - len(value)) + value
    return value[-width:]


def _value_series(sig, changes, end_time):
    """Return ``[(tick, label, numeric), ...]`` for one signal.

    ``numeric`` is 0/1 for scalar signals, the integer value for multi-bit
    signals and 0.5 for x/z segments (drawn as an unknown level).
    """
    width = sig["width"]
    events = {}   # time -> {bit_or_'whole': value_char_or_bits}
    if sig["kind"] == "vec":
        for t, val in changes.get(sig["ident"], []):
            events.setdefault(t, {})["whole"] = _norm_bits(val, width)
    else:
        for bit, ident in sig["ids"].items():
            for t, val in changes.get(ident, []):
                events.setdefault(t, {})[bit] = val

    def to_bits(ev, state):
        if "whole" in ev:
            return ev["whole"]
        bits = "".join(state.get(b, "x") for b in range(width - 1, -1, -1))
        return bits

    def label_of(bits):
        if any(ch in "xz" for ch in bits):
            return "x" if width > 4 else bits.upper()
        value = int(bits, 2)
        if width == 1:
            return str(value)
        nibbles = max(1, (width + 3) // 4)
        return "0x%0*X" % (nibbles, value)

    def numeric_of(bits):
        if any(ch in "xz" for ch in bits):
            return 0.5
        return float(int(bits, 2))

    times = sorted(events)
    series = []
    state = {}
    prev_bits = None
    first_time = times[0] if times else 0
    if first_time > 0:
        init_bits = "x" * width
        series.append((0, label_of(init_bits), numeric_of(init_bits)))
        prev_bits = init_bits
    for t in times:
        ev = events[t]
        if "whole" in ev:
            bits = ev["whole"]
        else:
            state.update({k: v for k, v in ev.items()})
            bits = "".join(state.get(b, "x") for b in range(width - 1, -1, -1))
        if bits == prev_bits:
            continue
        series.append((t, label_of(bits), numeric_of(bits)))
        prev_bits = bits
    if not series:
        series.append((0, label_of("x" * width), 0.5))
    return series


_BOOKKEEPING_SIGNAL_RE = re.compile(
    r"^(?:t_\w+|t$|ms$|errors?$|errs?$|rises?$|falls?$|"
    r"pass(?:ed)?$|fail(?:ed)?$|loop\w*|i$|j$|k$|idx$|"
    r"time_\w+|_\w+)$", re.I)


def _select_signals(all_signals, requested, top):
    """Pick signals to render: explicit list or auto (top-level scope).

    Auto mode uses the VCD top scope and drops testbench bookkeeping signals
    (``MS``, ``errors``, ``rises``, ``t_rise`` ...), which would otherwise
    dominate the plot for testbenches that track statistics.
    """
    if requested:
        chosen = []
        names = []
        for want in requested:
            w = str(want).strip()
            if not w:
                continue
            w_norm = w.replace("/", ".").lstrip(".")
            match = None
            for sig in all_signals:
                if sig["name"] == w_norm or sig["name"].endswith("." + w_norm):
                    match = sig
                    break
            if match is None:
                short = w_norm.split(".")[-1]
                for sig in all_signals:
                    if sig["short"] == short:
                        match = sig
                        break
            if match is not None and match not in chosen:
                chosen.append(match)
                names.append(match["name"])
        return chosen, names

    top_scope = (top,)
    chosen = []
    seen = set()
    for sig in all_signals:
        if sig["scope"] != top_scope:
            continue
        if sig["short"] in seen:
            continue
        if _BOOKKEEPING_SIGNAL_RE.match(sig["short"]):
            continue
        chosen.append(sig)
        seen.add(sig["short"])
    if not chosen:
        chosen = [s for s in all_signals if s["scope"] == top_scope][:16]
    if not chosen:
        chosen = all_signals[:16]
    return chosen, [s["name"] for s in chosen]


def _setup_cjk_font(title):
    """Configure matplotlib fonts; degrade non-ASCII titles when no CJK font."""
    import matplotlib
    from matplotlib import font_manager
    rc = matplotlib.rcParams
    has_cjk = any(ord(ch) > 127 for ch in title)
    if has_cjk:
        candidates = ["Microsoft YaHei", "SimHei", "SimSun", "Noto Sans CJK SC",
                      "Source Han Sans SC", "Arial Unicode MS", "WenQuanYi Micro Hei"]
        try:
            installed = {f.name for f in font_manager.fontManager.ttflist}
        except Exception:  # pragma: no cover
            installed = set()
        for name in candidates:
            if name in installed:
                rc["font.sans-serif"] = [name, "DejaVu Sans"]
                rc["font.family"] = "sans-serif"
                rc["axes.unicode_minus"] = False
                return title
        cleaned = re.sub(r"[^\x00-\x7f]", "", title).strip()
        rc["font.sans-serif"] = ["DejaVu Sans"]
        rc["font.family"] = "sans-serif"
        return cleaned or "Waveform"
    rc["font.sans-serif"] = ["DejaVu Sans", "Arial"]
    rc["font.family"] = "sans-serif"
    return title


def _pick_time_unit(end_time, ts_scale):
    span_sec = max(1, int(end_time)) * float(ts_scale)
    for unit in ("s", "ms", "us", "ns", "ps", "fs"):
        scale = _TIMESCALE_UNITS[unit]
        if span_sec / scale >= 1.0:
            return unit, scale
    return "fs", _TIMESCALE_UNITS["fs"]


def render_waveform(vcd_path, out_png, signals=None, title=""):
    """Render a digital waveform PNG from a VCD file.

    Pure-Python VCD parsing; matplotlib (Agg) drawing with square/step waves,
    signal names, time axis, grid and hex labels for multi-bit buses.

    ``signals`` (optional) selects interesting signals by full name, dotted
    suffix (``top.uut.state``), slash path or plain name (``Q``).  ``None``
    auto-selects all signals of the VCD top-level testbench scope.

    Returns::

        {"ok": bool, "png": str, "signals": [str, ...], "error": str|None,
         "timescale": str, "duration": float, "elapsed": float}
    """
    t0 = time.time()
    png = Path(os.path.abspath(str(out_png)))
    result = {"ok": False, "png": str(png), "signals": [], "error": None,
              "timescale": None, "duration": 0.0, "elapsed": 0.0}

    vcd = Path(os.path.abspath(str(vcd_path)))
    if not vcd.is_file():
        result["error"] = "VCD file not found: %s" % vcd
        result["elapsed"] = round(time.time() - t0, 2)
        return result
    try:
        parsed = parse_vcd(vcd)
    except Exception as exc:
        result["error"] = "VCD parse failed: %s: %s" % (type(exc).__name__, exc)
        result["elapsed"] = round(time.time() - t0, 2)
        return result

    result["timescale"] = parsed["timescale"]
    result["duration"] = parsed["end_time"] * parsed["timescale_scale"]
    if not parsed["signals"]:
        result["error"] = "no $var declarations found in VCD: %s" % vcd
        result["elapsed"] = round(time.time() - t0, 2)
        return result

    chosen, names = _select_signals(parsed["signals"], signals, parsed["top"])
    if not chosen:
        result["error"] = "none of the requested signals were found: %r" % (signals,)
        result["elapsed"] = round(time.time() - t0, 2)
        return result
    result["signals"] = names

    try:
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import font_manager  # noqa: F401  (ensures fonts loaded)
        import matplotlib.pyplot as plt
    except Exception as exc:
        result["error"] = ("matplotlib is not available (%s); install matplotlib "
                           "to render waveform PNGs" % exc)
        result["elapsed"] = round(time.time() - t0, 2)
        return result

    display_title = _setup_cjk_font(str(title or ""))
    unit, unit_scale = _pick_time_unit(parsed["end_time"], parsed["timescale_scale"])
    tick_to_disp = parsed["timescale_scale"] / unit_scale
    end_disp = max(parsed["end_time"] * tick_to_disp, 1e-12)

    n = len(chosen)
    fig_w = 13.0
    fig_h = max(2.6, 0.62 * n + 1.7 + (0.4 if display_title else 0.0))
    fig, axes = plt.subplots(nrows=n, ncols=1, sharex=True,
                             figsize=(fig_w, fig_h), squeeze=False)
    for row, sig in enumerate(chosen):
        ax = axes[row][0]
        series = _value_series(sig, parsed["changes"], parsed["end_time"])
        if len(series) == 1 and series[0][0] > 0:
            series = [(0, series[0][1], series[0][2])] + series
        ticks = [p[0] for p in series]
        nums = [p[2] for p in series]
        labels = [p[1] for p in series]
        if ticks[0] != 0:
            ticks = [0] + ticks
            nums = [nums[0]] + nums
            labels = [labels[0]] + labels
        if parsed["end_time"] > ticks[-1]:
            ticks.append(parsed["end_time"])
            nums.append(nums[-1])
            labels.append(labels[-1])
        xs = [t * tick_to_disp for t in ticks]
        color = "#0d47a1" if sig["width"] == 1 else "#6a1b9a"
        ax.step(xs, nums, where="post", linewidth=1.4, color=color,
                solid_joinstyle="miter")
        ax.axhline(0, color="#cccccc", linewidth=0.8, zorder=0)

        label = sig["short"]
        if sig["width"] > 1:
            label = "%s\n%s" % (sig["short"], sig["range_str"])
        ax.set_ylabel(label, rotation=0, fontsize=9, ha="right", va="center",
                      labelpad=6)
        if sig["width"] == 1:
            ax.set_ylim(-0.25, 1.35)
            ax.set_yticks([0, 1])
            ax.set_yticklabels(["0", "1"], fontsize=8)
            ax.set_ylabel("%s\n" % label, rotation=0, fontsize=9,
                          ha="right", va="center", labelpad=6)
        else:
            ymax = max(1.0, max(nums))
            ax.set_ylim(-0.25, ymax * 1.25 + 0.2)
            ax.set_yticks([0, ymax])
            ax.set_yticklabels(["0", "%d" % int(ymax)], fontsize=8)

        # hex labels for buses (skip when too many segments to stay readable)
        if sig["width"] > 1 and len(series) <= 60:
            for seg in range(len(ticks) - 1):
                left, right = xs[seg], xs[seg + 1]
                if right - left <= 0:
                    continue
                text_label = labels[seg] if seg < len(labels) else labels[-1]
                ax.text((left + right) / 2.0, nums[seg] + 0.08,
                        text_label, fontsize=7.5, ha="center", va="bottom",
                        color="#37474f", clip_on=True)
        elif sig["width"] == 1:
            # mark x/z segments lightly so unknowns are visible
            for seg in range(len(ticks) - 1):
                if labels[seg] in ("x", "z", "X", "Z") and xs[seg + 1] > xs[seg]:
                    ax.axvspan(xs[seg], xs[seg + 1], color="#ffcdd2",
                               alpha=0.35, linewidth=0, zorder=0)

        ax.grid(True, axis="x", linestyle=":", linewidth=0.7, color="#90a4ae",
                alpha=0.7)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.tick_params(axis="x", labelsize=8)
        ax.margins(x=0)

    axes[-1][0].set_xlim(0, end_disp)
    axes[-1][0].set_xlabel("Time (%s)" % unit, fontsize=10)
    if display_title:
        fig.suptitle(display_title, fontsize=12)
        top_rect = 0.945
    else:
        top_rect = 0.975
    fig.subplots_adjust(left=0.16, right=0.985, top=top_rect, bottom=0.08,
                        hspace=0.16)
    try:
        png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(png), dpi=150, bbox_inches="tight", facecolor="white")
    except Exception as exc:
        result["error"] = "failed to save PNG: %s: %s" % (type(exc).__name__, exc)
        plt.close(fig)
        result["elapsed"] = round(time.time() - t0, 2)
        return result
    finally:
        plt.close(fig)

    result["ok"] = png.is_file() and png.stat().st_size > 0
    if not result["ok"]:
        result["error"] = "PNG was not written: %s" % png
    result["elapsed"] = round(time.time() - t0, 2)
    result["size"] = png.stat().st_size if png.is_file() else 0
    return result


# Convenience re-export of the parser (handy for tests / the TUI).
__all__ += ["parse_vcd"]
