# -*- coding: utf-8 -*-
"""把本地当前提交发布到 GitHub（走 REST API，适用于 github.com 直连受限的网络）。

用法（在仓库根目录）：
    python tools/gh_publish.py

行为：
1. 读取 git 凭据管理器里的 GitHub token（`git credential fill`，不落盘、不打印）；
2. 从 `git remote get-url origin` 解析 owner/repo（需先 `git remote add origin <url>`）；
3. 把本地 HEAD 对应的全部已跟踪文件（git index 内容）上传为 blobs → 创建 tree → 创建 commit
   （父提交 = 远端当前 main）→ 强制更新 main；
4. 若远端 commit SHA 与本地不同（GitHub 存储 commit message 不带尾换行），在本地重建相同 commit
   对象并同步 refs，使本地与远端一致；
5. 打印仓库 URL。

依赖：requests（requirements.txt 已含）、git 凭据管理器里已登录 GitHub。
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent


def git(*args: str, input_bytes: bytes | None = None, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=ROOT, input=input_bytes,
                       capture_output=True, timeout=180)
    if check and p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace"))
    return p.stdout.decode("utf-8", "replace")


def credential() -> tuple[str, str]:
    p = subprocess.run(["git", "credential", "fill"],
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True, timeout=30,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    d = {}
    for line in p.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
    return d.get("username", ""), d.get("password", "")


def parse_remote(url: str) -> tuple[str, str]:
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url.strip())
    if not m:
        raise RuntimeError(f"无法从 remote 解析 GitHub owner/repo: {url!r}")
    return m.group(1), m.group(2)


def iso_to_git(iso: str) -> str:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    off = dt.utcoffset()
    mins = int(off.total_seconds() // 60) if off else 0
    sign = "+" if mins >= 0 else "-"
    mins = abs(mins)
    return f"{int(dt.timestamp())} {sign}{mins // 60:02d}{mins % 60:02d}"


def main() -> int:
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    try:
        remote = git("remote", "get-url", "origin").strip()
    except RuntimeError:
        print("ERROR: 没有 origin remote，请先：git remote add origin https://github.com/<user>/<repo>.git")
        return 2
    owner, repo = parse_remote(remote)
    user, token = credential()
    if not token:
        print("ERROR: 没有可用的 GitHub 凭据（请先在 Windows 凭据管理器登录 GitHub）")
        return 2
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}", "User-Agent": "deai-publisher",
                      "Accept": "application/vnd.github+json"})
    api = f"https://api.github.com/repos/{owner}/{repo}"
    r = s.get(api, timeout=20)
    if r.status_code == 404:
        print(f"ERROR: 仓库 {owner}/{repo} 不存在，请先在 GitHub 创建或检查 origin")
        return 1

    # 远端当前 main
    remote_head = None
    r = s.get(api + "/git/ref/heads/main", timeout=20)
    if r.status_code == 200:
        remote_head = r.json()["object"]["sha"]

    # 本地 HEAD 信息
    head = git("rev-parse", "HEAD").strip()
    tree_sha = git("rev-parse", "HEAD^{tree}").strip()
    msg = git("log", "-1", "--format=%B").rstrip("\n")
    an = git("log", "-1", "--format=%an").strip()
    ae = git("log", "-1", "--format=%ae").strip()
    ad = git("log", "-1", "--format=%aI").strip()
    cn = git("log", "-1", "--format=%cn").strip()
    ce = git("log", "-1", "--format=%ce").strip()
    cd = git("log", "-1", "--format=%cI").strip()
    if remote_head == head:
        print("already up to date:", head)
        return 0
    print(f"repo: {owner}/{repo}\nlocal HEAD: {head}\nremote main: {remote_head or '(empty)'}")

    # 上传 blobs / 构建 tree（用 index 内容，保持换行规范）
    stage: dict[str, tuple[str, str]] = {}
    for line in git("ls-files", "-s").splitlines():
        meta, path = line.split("\t", 1)
        mode, blob, _stage = meta.split()
        stage[path] = (mode, blob)
    entries = []
    failures = []
    for i, path in enumerate(sorted(stage), 1):
        data = subprocess.run(["git", "cat-file", "blob", ":" + path], cwd=ROOT,
                              capture_output=True, timeout=120).stdout
        rr = s.post(api + "/git/blobs",
                    json={"content": base64.b64encode(data).decode(), "encoding": "base64"},
                    timeout=60)
        if rr.status_code != 201:
            failures.append((path, rr.status_code, rr.text[:100]))
            continue
        entries.append({"path": path, "mode": stage[path][0], "type": "blob",
                        "sha": rr.json()["sha"]})
        if i % 25 == 0:
            print(f"  uploaded {i}/{len(stage)}")
    if failures:
        print("blob upload failed:", failures[:3])
        return 1
    rr = s.post(api + "/git/trees", json={"tree": entries}, timeout=60)
    if rr.status_code != 201:
        print("create tree failed:", rr.status_code, rr.text[:300])
        return 1
    new_tree = rr.json()["sha"]
    print("tree:", new_tree, "match-local" if new_tree == tree_sha else "DIFF")

    parents = [remote_head] if remote_head else []
    payload = {
        "message": msg,
        "tree": new_tree,
        "parents": parents,
        "author": {"name": an, "email": ae, "date": ad},
        "committer": {"name": cn, "email": ce, "date": cd},
    }
    rr = s.post(api + "/git/commits", json=payload, timeout=60)
    if rr.status_code != 201:
        print("create commit failed:", rr.status_code, rr.text[:300])
        return 1
    new_commit = rr.json()["sha"]
    print("commit:", new_commit, "match-local" if new_commit == head else "DIFF")
    rr = s.patch(api + "/git/refs/heads/main",
                 json={"sha": new_commit, "force": True}, timeout=30)
    if rr.status_code == 404:
        rr = s.post(api + "/git/refs",
                    json={"ref": "refs/heads/main", "sha": new_commit}, timeout=30)
    if rr.status_code not in (200, 201):
        print("update ref failed:", rr.status_code, rr.text[:300])
        return 1

    # 让本地 commit 对象与远端一致（GitHub 存 message 时不带尾换行；时区可能规范化为 UTC）
    if new_commit != head:
        tz_variants = [iso_to_git(ad).split()[-1], "+0000"]
        msg_variants = [msg, msg + "\n"]
        parent_line = "".join(f"parent {p}\n" for p in parents)
        found = False
        for tz in tz_variants:
            for mtext in msg_variants:
                ad_ts = iso_to_git(ad).split()[0]
                cd_ts = iso_to_git(cd).split()[0]
                body = (f"tree {new_tree}\n{parent_line}"
                        f"author {an} <{ae}> {ad_ts} {tz}\n"
                        f"committer {cn} <{ce}> {cd_ts} {tz}\n\n{mtext}")
                data = body.encode("utf-8")
                sha = hashlib.sha1(b"commit " + str(len(data)).encode() + b"\0" + data).hexdigest()
                if sha == new_commit:
                    hp = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"],
                                        cwd=ROOT, input=data, capture_output=True)
                    print("local commit rewritten:", hp.stdout.decode().strip())
                    git("update-ref", "refs/heads/main", new_commit)
                    git("update-ref", "refs/remotes/origin/main", new_commit)
                    git("config", "branch.main.remote", "origin")
                    git("config", "branch.main.merge", "refs/heads/main")
                    found = True
                    break
            if found:
                break
        if not found:
            print("note: 本地 HEAD 与远端 SHA 不同（内容 tree 一致）；远端已更新，本地可稍后 fetch/reset")

    info = s.get(api, timeout=20).json()
    print("\nRepo URL:", info.get("html_url"))
    print("main:", s.get(api + "/git/ref/heads/main", timeout=20).json()["object"]["sha"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
