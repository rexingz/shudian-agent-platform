# -*- coding: utf-8 -*-
"""Ollama 本地服务客户端：健康检查/自动启动、模型列表、流式对话、拉取与导入模型。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterator

try:
    import requests  # type: ignore
except Exception:  # pragma: no cover
    requests = None


class OllamaError(RuntimeError):
    pass


QWEN_CODER_TEMPLATE = (
    "{{- if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}"
    "{{- range .Messages }}<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n{{ end }}"
    "<|im_start|>assistant\n"
)


class OllamaClient:
    def __init__(self, host: str = "http://127.0.0.1:11434", exe: str = "",
                 models_dir: str = "", auto_start: bool = True, start_timeout: int = 40,
                 log_dir: str | None = None):
        self.host = host.rstrip("/")
        self.exe = exe
        self.models_dir = models_dir
        self.auto_start = auto_start
        self.start_timeout = start_timeout
        self.log_dir = Path(log_dir) if log_dir else None
        self._proc: subprocess.Popen | None = None
        self._sess = requests.Session() if requests else None

    # ------------------------------------------------------------------ 基础
    def _url(self, path: str) -> str:
        return f"{self.host}{path}"

    def _http(self, method: str, path: str, payload: dict | None = None,
              stream: bool = False, timeout=(10, 600)):
        if self._sess is None:
            req = urllib.request.Request(self._url(path), method=method,
                                         data=json.dumps(payload).encode() if payload else None,
                                         headers={"Content-Type": "application/json"})
            try:
                return urllib.request.urlopen(req, timeout=timeout[1])
            except Exception as e:
                raise OllamaError(str(e)) from e
        try:
            return self._sess.request(method, self._url(path), json=payload,
                                      stream=stream, timeout=timeout)
        except Exception as e:
            raise OllamaError(str(e)) from e

    def is_alive(self) -> bool:
        try:
            r = self._http("GET", "/api/version", timeout=(3, 5))
            return getattr(r, "status_code", 200) < 500
        except Exception:
            return False

    def version(self) -> str | None:
        try:
            r = self._http("GET", "/api/version", timeout=(3, 5))
            data = r.json() if self._sess else json.loads(r.read().decode())
            return data.get("version")
        except Exception:
            return None

    # -------------------------------------------------------- 服务自动启动
    def ensure_server(self, on_status=None) -> bool:
        if self.is_alive():
            return True
        if not self.auto_start:
            raise OllamaError(f"Ollama 服务未运行，请先执行: {self.exe or 'ollama'} serve")
        exe = self._find_exe()
        if not exe:
            raise OllamaError("找不到 ollama.exe，请在 config/settings.json 的 ollama.exe 中配置路径")
        env = os.environ.copy()
        if self.models_dir:
            env["OLLAMA_MODELS"] = self.models_dir
            Path(self.models_dir).mkdir(parents=True, exist_ok=True)
        env.setdefault("OLLAMA_KEEP_ALIVE", "30m")
        if on_status:
            on_status(f"启动 Ollama 服务 ({exe}) …")
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        log_f = None
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            log_f = open(self.log_dir / "ollama-serve.log", "a", encoding="utf-8", errors="replace")
        self._proc = subprocess.Popen(
            [exe, "serve"], env=env,
            stdout=log_f or subprocess.DEVNULL, stderr=log_f or subprocess.DEVNULL,
            **kwargs,
        )
        deadline = time.time() + self.start_timeout
        while time.time() < deadline:
            time.sleep(0.8)
            if self.is_alive():
                if on_status:
                    on_status(f"Ollama 服务已就绪 (v{self.version()})")
                return True
        raise OllamaError(f"Ollama 启动超时（{self.start_timeout}s），请手动运行 ollama serve")

    def _find_exe(self) -> str | None:
        candidates = [self.exe,
                      shutil.which("ollama") or "",
                      r"D:\Ollama_Models\minghz123\ollama\ollama-windows-amd64\ollama.exe",
                      os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")]
        for c in candidates:
            if c and Path(c).exists():
                return c
        return None

    # ------------------------------------------------------------------ 模型
    def list_models(self) -> list[dict]:
        try:
            r = self._http("GET", "/api/tags", timeout=(5, 20))
            data = r.json() if self._sess else json.loads(r.read().decode())
            return data.get("models", []) or []
        except Exception as e:
            raise OllamaError(f"获取模型列表失败: {e}") from e

    def has_model(self, name: str) -> bool:
        try:
            short = name.split(":")[0]
            return any(m.get("name") in (name, f"{name}:latest") or m.get("name", "").split(":")[0] == short
                       and (":" not in name or m.get("name") == name)
                       for m in self.list_models())
        except Exception:
            return False

    def show(self, name: str) -> dict:
        r = self._http("POST", "/api/show", {"model": name}, timeout=(10, 30))
        return r.json() if self._sess else json.loads(r.read().decode())

    def delete(self, name: str) -> dict:
        r = self._http("DELETE", "/api/delete", {"model": name}, timeout=(10, 30))
        return r.json() if self._sess else {}

    def ps(self) -> list[dict]:
        try:
            r = self._http("GET", "/api/ps", timeout=(5, 10))
            data = r.json() if self._sess else json.loads(r.read().decode())
            return data.get("models", []) or []
        except Exception:
            return []

    # ------------------------------------------------------------------ 对话
    def chat_stream(self, messages: list[dict], model: str, options: dict | None = None,
                    cancel=None, think: bool | None = None) -> Iterator[dict]:
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": options or {},
        }
        if think is not None:
            payload["think"] = bool(think)
        try:
            if self._sess is None:
                r = self._http("POST", "/api/chat", payload, stream=True, timeout=(10, 600))
                for line in r:
                    if cancel is not None and cancel.is_set():
                        break
                    line = line.decode("utf-8", "replace").strip()
                    if line:
                        yield json.loads(line)
                return
            with self._sess.post(self._url("/api/chat"), json=payload, stream=True,
                                 timeout=(10, 1800)) as resp:
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if cancel is not None and cancel.is_set():
                        break
                    if not raw:
                        continue
                    try:
                        j = json.loads(raw)
                    except Exception:
                        continue
                    if "error" in j:
                        raise OllamaError(j["error"])
                    yield j
        except OllamaError:
            raise
        except Exception as e:
            raise OllamaError(f"对话请求失败: {e}") from e

    # -------------------------------------------------------------- 拉取/导入
    def pull(self, model: str) -> Iterator[dict]:
        payload = {"model": model, "stream": True}
        try:
            with self._sess.post(self._url("/api/pull"), json=payload, stream=True,
                                 timeout=(10, 3600)) as resp:
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    j = json.loads(raw)
                    if "error" in j:
                        raise OllamaError(j["error"])
                    yield j
        except OllamaError:
            raise
        except Exception as e:
            raise OllamaError(f"拉取模型失败: {e}") from e

    def create(self, name: str, gguf_path: str | None = None, modelfile: str | None = None) -> dict:
        """从 GGUF 或 Modelfile 文本创建模型。返回最终响应。"""
        if modelfile is None:
            if not gguf_path:
                raise OllamaError("create 需要 gguf_path 或 modelfile")
            gguf = str(Path(gguf_path).resolve()).replace("\\", "/")
            modelfile = (
                f"FROM {gguf}\n"
                f'TEMPLATE """{QWEN_CODER_TEMPLATE}"""\n'
                'PARAMETER stop "<|im_end|>"\n'
                "PARAMETER num_ctx 8192\n"
                "PARAMETER temperature 0.2\n"
                'PARAMETER repeat_penalty 1.05\n'
            )
        payload = {"model": name, "modelfile": modelfile, "stream": True}
        last = {}
        try:
            with self._sess.post(self._url("/api/create"), json=payload, stream=True,
                                 timeout=(10, 1800)) as resp:
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    j = json.loads(raw)
                    if "error" in j:
                        raise OllamaError(j["error"])
                    last = j
                    yield_ = j.get("status")
                    if yield_:
                        last = j
        except OllamaError:
            raise
        except Exception as e:
            raise OllamaError(f"创建模型失败: {e}") from e
        return last
