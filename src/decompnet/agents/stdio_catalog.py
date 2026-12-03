"""Read a CLI catalog through its newline-delimited JSON-RPC protocol."""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from pathlib import Path

from decompnet.hostenv import NO_WINDOW

from . import MODELS_TIMEOUT, cli_argv


class StdioCatalog:
    def __init__(self, command: list[str], *, cwd: Path, env: dict | None = None, jsonrpc: bool = True,
                 server_requests: dict[str, dict] | None = None):
        self.deadline = time.monotonic() + MODELS_TIMEOUT
        self.next_id = 0
        self.envelope = {"jsonrpc": "2.0"} if jsonrpc else {}
        self.server_requests = server_requests or {}
        self.lines: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        self.process = subprocess.Popen(
            cli_argv(command), cwd=cwd, env=env, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        try:
            with self.process.stdout as output:
                for line in output:
                    self.lines.put(line)
        finally:
            self.lines.put(None)

    def __enter__(self) -> StdioCatalog:
        return self

    def __exit__(self, *exc_info) -> None:
        self.process.stdin.close()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def _write(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(self.envelope | message) + "\n")
        self.process.stdin.flush()

    def notify(self, method: str, params: dict | None = None) -> None:
        message: dict = {"method": method}
        if params is not None:
            message["params"] = params
        self._write(message)

    def call(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        request_id = self.next_id
        self._write({"id": request_id, "method": method, "params": params if params is not None else {}})
        while (remaining := self.deadline - time.monotonic()) > 0:
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                break
            if line is None:
                raise ValueError(f"{method} returned no catalog response")
            try:
                response = json.loads(line)
            except ValueError:
                continue
            if not isinstance(response, dict):
                continue
            if response.get("method") in self.server_requests and "id" in response:
                self._write({"id": response["id"], "result": self.server_requests[response["method"]]})
            elif response.get("id") == request_id:
                result = response.get("result")
                if isinstance(result, dict):
                    return result
                raise ValueError(f"{method} failed to return a catalog response")
        raise TimeoutError(f"{method} timed out")
