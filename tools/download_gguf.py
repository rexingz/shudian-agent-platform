# -*- coding: utf-8 -*-
"""通用大文件下载器：多线程分段 + 断点续传（字节级）+ SHA256 校验。

特性：
- 8 线程并发下载，自动重试；
- 字节级断点续传：进度记录在 `<文件>.dlstate.json`（每个分片已下载字节数），
  中断后重跑会从中断位置继续，不必重下整片；
- 可选 SHA256 校验（与 ModelScope 元数据比对）；
- 适配 ModelScope：HEAD 不支持时用 Range 探测大小。

用法:
    python download_gguf.py <url> <输出文件> [--chunks 8] [--sha256 <hex>] [--force]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
from pathlib import Path

try:
    import requests
except Exception:  # pragma: no cover
    print("错误：缺少 requests，请先 pip install requests", file=sys.stderr)
    sys.exit(2)

DEFAULT_CHUNKS = 8


def log(msg: str) -> None:
    print(msg, flush=True)


def _get_size(url: str, sess: requests.Session) -> int:
    try:
        r = sess.get(url, headers={"Range": "bytes=0-0"}, stream=True, timeout=30)
        cr = r.headers.get("Content-Range", "")
        if "/" in cr:
            total = int(cr.rsplit("/", 1)[1])
            r.close()
            return total
    except Exception:
        pass
    r = sess.head(url, allow_redirects=True, timeout=30)
    r.raise_for_status()
    return int(r.headers.get("Content-Length", "0"))


def _sha256_file(path: Path, block: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(block)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _supports_range(url: str, sess: requests.Session) -> bool:
    try:
        r = sess.get(url, headers={"Range": "bytes=0-0"}, stream=True, timeout=20)
        ok = r.status_code == 206 and "Content-Range" in r.headers
        r.close()
        return ok
    except Exception:
        return False


def _download_single(url: str, out: Path, total: int, sha256: str | None,
                     sess: requests.Session) -> bool:
    """服务器不支持 Range 时的单流下载。"""
    log("服务器不支持断点续传，使用单流下载 …")
    got = 0
    t0 = time.time()
    try:
        with sess.get(url, stream=True, timeout=(15, 1800)) as r:
            r.raise_for_status()
            with open(out, "wb") as f:
                for block in r.iter_content(1024 * 512):
                    if block:
                        f.write(block)
                        got += len(block)
                        if got % (10 * 1024 * 1024) < 1024 * 512:
                            dt = max(time.time() - t0, 0.001)
                            sys.stdout.write(f"\r{got*100.0/total:5.1f}%  {got/1e6:.1f} MB  "
                                             f"{got/dt/1e6:5.2f} MB/s   ")
                            sys.stdout.flush()
    except Exception as e:
        log(f"\n下载失败: {e}")
        return False
    print()
    if sha256 and _sha256_file(out).lower() != sha256.lower():
        log("✘ SHA256 不匹配")
        return False
    log(f"✔ 下载完成: {out}")
    return True


def download(url: str, out: Path, chunks: int = DEFAULT_CHUNKS,
             sha256: str | None = None, force: bool = False) -> bool:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    state_path = out.with_suffix(out.suffix + ".dlstate.json")
    sess = requests.Session()
    sess.headers.update({"User-Agent": "shudian-agent-installer/1.0"})

    total = _get_size(url, sess)
    if total <= 0:
        log("错误：无法获取文件大小（网络或 URL 异常）")
        return False
    log(f"目标文件: {out}")
    log(f"大小: {total/1e9:.2f} GB")

    if out.exists() and out.stat().st_size == total and not force and not state_path.exists():
        if sha256:
            log("文件已存在，校验 SHA256 …")
            if _sha256_file(out).lower() == sha256.lower():
                log("✔ 文件完整，跳过下载")
                return True
            log("✘ SHA256 不匹配，将重新下载")
        else:
            log("✔ 文件已存在（未提供 SHA256，跳过下载）")
            return True

    if force:
        for p in (out, state_path):
            try:
                p.unlink()
            except Exception:
                pass

    if not _supports_range(url, sess):
        return _download_single(url, out, total, sha256, sess)

    step = (total + chunks - 1) // chunks
    ranges = [(i * step, min(total - 1, (i + 1) * step - 1)) for i in range(chunks)]
    progress: dict[int, int] = {i: 0 for i in range(chunks)}
    if state_path.exists() and not force:
        try:
            st = json.loads(state_path.read_text(encoding="utf-8"))
            if st.get("size") == total:
                progress.update({int(k): int(v) for k, v in (st.get("progress") or {}).items()})
                log(f"发现断点记录：已下载 {sum(progress.values())/1e6:.1f} MB，继续 …")
        except Exception:
            pass

    with open(out, "ab"):
        pass
    with open(out, "r+b") as f:
        f.truncate(total)

    lock = threading.Lock()
    stop = threading.Event()

    def save_state() -> None:
        with lock:
            st = {"size": total, "chunks": chunks,
                  "progress": {str(k): int(v) for k, v in progress.items()}}
        tmp = state_path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(st), encoding="utf-8")
            tmp.replace(state_path)
        except Exception:
            pass

    def worker(idx: int, start: int, end: int) -> None:
        total_len = end - start + 1
        for attempt in range(8):
            if stop.is_set():
                return
            with lock:
                done = progress.get(idx, 0)
            pos = start + done
            headers = {"Range": f"bytes={pos}-{end}"}
            try:
                with sess.get(url, headers=headers, stream=True, timeout=(15, 120)) as r:
                    if r.status_code not in (200, 206):
                        raise RuntimeError(f"HTTP {r.status_code}")
                    with open(out, "r+b") as f:
                        f.seek(pos)
                        for block in r.iter_content(1024 * 256):
                            if stop.is_set():
                                return
                            if not block:
                                continue
                            f.write(block)
                            pos += len(block)
                            with lock:
                                progress[idx] = pos - start
                with lock:
                    progress[idx] = total_len
                return
            except Exception as e:
                if attempt == 7:
                    log(f"\n[分片 {idx}] 失败: {e}")
                    stop.set()
                    return
                time.sleep(2 * (attempt + 1))

    done_at_start = sum(progress.values())
    t0 = time.time()
    threads = []
    for i, (a, b) in enumerate(ranges):
        if progress.get(i, 0) >= (b - a + 1):
            continue
        t = threading.Thread(target=worker, args=(i, a, b), daemon=True)
        t.start()
        threads.append(t)

    last_save = 0.0
    last_print = 0.0
    while any(t.is_alive() for t in threads) and not stop.is_set():
        time.sleep(0.5)
        now = time.time()
        if now - last_save >= 2:
            last_save = now
            save_state()
        if now - last_print >= 2:
            last_print = now
            with lock:
                got = sum(progress.values())
            dt = max(now - t0, 0.001)
            new_bytes = got - done_at_start
            speed = new_bytes / dt / 1e6
            eta = (total - got) / max(new_bytes / dt, 1) if new_bytes else 0
            sys.stdout.write(f"\r{got*100.0/total:5.1f}%  {got/1e6:8.1f}/{total/1e6:.1f} MB  "
                             f"{speed:5.2f} MB/s  ETA {eta/60:4.1f} min   ")
            sys.stdout.flush()
    print()
    save_state()
    if stop.is_set():
        log("下载被中断。重新运行本命令会从断点继续（字节级续传）。")
        return False
    for t in threads:
        t.join()
    with lock:
        complete = all(progress.get(i, 0) >= (b - a + 1) for i, (a, b) in enumerate(ranges))
    if not complete:
        log("错误：分片未全部完成")
        return False

    if sha256:
        log("校验 SHA256 …")
        got = _sha256_file(out)
        if got.lower() != sha256.lower():
            log(f"✘ SHA256 不匹配\n  期望: {sha256}\n  实际: {got}")
            log("   可加 --force 重新下载")
            return False
        log("✔ SHA256 校验通过")
    try:
        state_path.unlink()
    except Exception:
        pass
    log(f"✔ 下载完成: {out} ({out.stat().st_size/1e9:.2f} GB)")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("out")
    ap.add_argument("--chunks", type=int, default=DEFAULT_CHUNKS)
    ap.add_argument("--sha256", default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    ok = download(args.url, Path(args.out), args.chunks, args.sha256, args.force)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
