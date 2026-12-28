"""Manage only the local llama.cpp process owned by this instance of QwenDive."""
import asyncio
import os
from pathlib import Path
import secrets
import socket

import httpx

from server import gateway


class LocalModel:
    def __init__(self) -> None:
        self.process: asyncio.subprocess.Process | None = None
        self.startup: asyncio.Task[None] | None = None

    async def ready(self) -> bool:
        """Return whether the caller needs a fresh frame after waiting for startup."""
        if self.process is not None and self.process.returncode is not None:
            self.startup = None
            self.process = None
        if self.startup is None:
            self.startup = asyncio.create_task(self._boot())
        cold = not self.startup.done()
        await asyncio.shield(self.startup)
        if self.process is None or self.process.returncode is not None:
            raise RuntimeError("本地推理进程已退出")
        return cold

    async def _boot(self) -> None:
        try:
            await self._start()
        except (Exception, asyncio.CancelledError):
            await self._terminate()
            self.startup = None
            raise

    async def _start(self) -> None:
        if not os.environ.get("QWENDIVE_LLAMA"):
            raise RuntimeError("请设置 QWENDIVE_LLAMA 或用 --server 连接已有网关")
        server = Path(os.environ["QWENDIVE_LLAMA"]).expanduser()
        if os.environ.get("QWENDIVE_MODEL") and os.environ.get("QWENDIVE_MMPROJ"):
            parts = [Path(os.environ["QWENDIVE_MODEL"]).expanduser()]
            vision = Path(os.environ["QWENDIVE_MMPROJ"]).expanduser()
        elif os.environ.get("QWENDIVE_SNAPSHOT"):
            folder = Path(os.environ["QWENDIVE_SNAPSHOT"]).expanduser()
            parts = [folder / "UD-Q4_K_M" / f"Qwen4-35B-A3B-UD-Q4_K_M-0000{i}-of-00002.gguf" for i in (1, 2)]
            vision = folder / "mmproj-BF16.gguf"
        else:
            raise RuntimeError("请指定 QWENDIVE_MODEL 和 QWENDIVE_MMPROJ，或配置 QWENDIVE_SERVER")
        for file in (server, *parts, vision):
            if not file.is_file():
                raise FileNotFoundError(f"本地文件缺失：{file.name}")
        key = secrets.token_urlsafe(32)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        # Drafts from the model's own MTP head. Weights without one need QWENDIVE_MTP=0.
        mtp = [] if os.environ.get("QWENDIVE_MTP", "1") == "0" else [
            "--spec-type", "draft-mtp", "--spec-draft-n-max", "2"]
        base = f"http://127.0.0.1:{port}"
        alias = "Qwen4-local"
        self.process = await asyncio.create_subprocess_exec(
            str(server), "--offline", "--no-ui", "--no-agent", "--host", "127.0.0.1",
            "--port", str(port), "--alias", alias, "-m", str(parts[0]), "--mmproj", str(vision),
            "-c", "8192", "-np", "1", "-b", "512", "-ub", "512", "--cache-ram", "0",
            # Halves a step on an M1 Max. Controls still come with exact positions from the AX tree.
            "--image-max-tokens", "1024",
            "--no-warmup", "--reasoning", "off", *mtp,
            env={"LLAMA_API_KEY": key, "HF_HUB_OFFLINE": "1", "PATH": "/usr/bin:/bin",
                 "HOME": str(Path.home()), "TMPDIR": os.getenv("TMPDIR", "/tmp")},
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await gateway._http.aclose()
        gateway._http = httpx.AsyncClient(
            trust_env=False, headers={"Authorization": "Bearer " + key}, timeout=90,
        )
        deadline = asyncio.get_running_loop().time() + 120
        while asyncio.get_running_loop().time() < deadline:
            if self.process.returncode is not None:
                raise RuntimeError(f"llama-server 加载失败，退出码 {self.process.returncode}，请检查权重与可用内存。权重不含 MTP 时请设置 QWENDIVE_MTP=0")
            try:
                response = await gateway._http.get(base + "/health", timeout=1)
            except (httpx.ConnectError, httpx.TimeoutException):
                response = None
            if response is not None and response.status_code == 200:
                models = await gateway._http.get(base + "/v1/models")
                models.raise_for_status()
                if not any(m.get("id") == alias for m in models.json()["data"]):
                    raise RuntimeError("本地模型标识不匹配")
                gateway.SYSTEM2_VLLM_URL = gateway.SYSTEM2_VLLM_URLS[0] = base + "/v1"
                gateway._vllm_pool = gateway.VllmBackendPool([base + "/v1"])
                gateway.SYSTEM2_MODEL = alias
                return
            await asyncio.sleep(0.25)
        raise TimeoutError("本地模型加载超过 120 秒")

    async def _terminate(self) -> None:
        child = self.process
        if child is None or child.returncode is not None:
            return
        child.terminate()
        try:
            await asyncio.wait_for(child.wait(), 5)
        except asyncio.TimeoutError:
            child.kill()
            await child.wait()

    async def close(self) -> None:
        if self.startup is not None:
            if not self.startup.done():
                self.startup.cancel()
            await asyncio.gather(self.startup, return_exceptions=True)
        await self._terminate()
        await gateway._http.aclose()
