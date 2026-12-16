"""华硕 GX10 超算端 AI 决策网关 HTTP 服务（零第三方库依赖，支持松果 CAM 与调试台并发调用）."""

from __future__ import annotations

import base64
import json
import logging
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from robot_ai.brain.fsm import InteractionOrchestrator

logger = logging.getLogger(__name__)


class GX10BrainServer:
    """运行在华硕 GX10 超算上的多线程 AI 网关服务."""

    def __init__(
        self,
        orchestrator: InteractionOrchestrator,
        host: str = "0.0.0.0",
        port: int = 8080,
    ) -> None:
        self.orchestrator = orchestrator
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        orch = self.orchestrator

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("GX10 HTTP: " + fmt, *args)

            def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()
                self.wfile.write(raw)

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                raw = self.rfile.read(length).decode("utf-8")
                return json.loads(raw) if raw else {}

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if self.path in ("/health", "/api/v1/state"):
                    self._send_json(orch.get_status_snapshot())
                    return
                self._send_json({"ok": False, "error": "not_found"}, status=HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                try:
                    body = self._read_json()
                except json.JSONDecodeError:
                    self._send_json(
                        {"ok": False, "error": "invalid_json"},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return

                synth = bool(body.get("synthesize_audio", True))

                if self.path == "/api/v1/interact/wake":
                    res = orch.handle_wake(
                        trigger=str(body.get("trigger", "voice")),
                        synthesize_audio=synth,
                    )
                    self._send_json(res)
                    return

                if self.path == "/api/v1/interact/text":
                    res = orch.handle_user_text(
                        text=str(body.get("text", "")),
                        synthesize_audio=synth,
                    )
                    self._send_json(res)
                    return

                if self.path == "/api/v1/interact/voice":
                    wav_b64 = str(body.get("audio_base64", ""))
                    wav_bytes = base64.b64decode(wav_b64) if wav_b64 else b""
                    fallback_text = str(body.get("fallback_text", ""))
                    res = orch.handle_voice_wav(
                        wav_bytes=wav_bytes,
                        fallback_text=fallback_text,
                        synthesize_audio=synth,
                    )
                    self._send_json(res)
                    return

                if self.path == "/api/v1/sensor/event":
                    res = orch.handle_sensor_message(body, synthesize_audio=synth)
                    self._send_json(
                        res if res is not None else {"ok": True, "triggered": False}
                    )
                    return

                if self.path == "/api/v1/demo/trigger":
                    scene = str(body.get("scene", "intro"))
                    res = orch.trigger_demo_scene(scene, synthesize_audio=synth)
                    self._send_json(res)
                    return

                self._send_json({"ok": False, "error": "not_found"}, status=HTTPStatus.NOT_FOUND)

        return Handler

    def start_background(self) -> int:
        """在后台守护线程中启动 HTTP 服务并返回实际绑定端口."""
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="GX10BrainServer",
            daemon=True,
        )
        self._thread.start()
        logger.info("华硕 GX10 AI 决策网关已启动: http://%s:%d", self.host, self.port)
        return self.port

    def serve_forever(self) -> None:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        logger.info("华硕 GX10 AI 决策网关监听中: http://%s:%d", self.host, self.port)
        self._httpd.serve_forever()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
