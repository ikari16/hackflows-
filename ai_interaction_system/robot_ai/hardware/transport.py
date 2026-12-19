"""ESP32-S3 物理通信抽象层：支持 UART 串口（115200 JSON Lines）、局域网 TCP Socket 及内存虚拟仿真器无缝切换."""

from __future__ import annotations

import json
import logging
import os
import select
import socket
import termios
import threading
import time
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Optional

from robot_ai.hardware.esp32_simulator import VirtualEsp32Device
from robot_ai.protocol.schemas import Esp32CommandFrame

logger = logging.getLogger(__name__)


class BaseEsp32Transport(ABC):
    """ESP32-S3 通信传输抽象基类."""

    @abstractmethod
    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        """发送标准控制帧并返回下位机 ACK 或发送状态."""

    @abstractmethod
    def close(self) -> None:
        """关闭底层连接资源."""


class SimulatedEsp32Transport(BaseEsp32Transport):
    """内置虚拟硬件传输层（开发联调与自动化测试默认模式）."""

    def __init__(self, on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self.device = VirtualEsp32Device(on_upstream_msg=on_sensor_msg)

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        return self.device.process_json_line(frame.to_json_line())

    def get_simulator_state(self) -> Dict[str, Any]:
        return self.device.get_state()

    def close(self) -> None:
        pass


class _PosixSerialPort:
    """零第三方依赖 POSIX termios 串口封装（松果 CAM / macOS / Linux 未装 pyserial 时自动接管）."""

    _BAUD_MAP = {
        9600: termios.B9600,
        19200: termios.B19200,
        38400: termios.B38400,
        57600: termios.B57600,
        115200: termios.B115200,
        230400: termios.B230400,
    }

    def __init__(self, port: str, baudrate: int = 115200, timeout: float = 0.5) -> None:
        self.port = port
        self.timeout = timeout
        self._buf = bytearray()
        self._fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(self._fd)
        baud_const = self._BAUD_MAP.get(baudrate, termios.B115200)
        attrs[0] = 0  # iflag: raw input
        attrs[1] = 0  # oflag: raw output
        attrs[2] = (attrs[2] & ~(termios.CSIZE | termios.PARENB | termios.CSTOPB)) | termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0  # lflag: non-canonical, no echo
        attrs[4] = baud_const
        attrs[5] = baud_const
        termios.tcsetattr(self._fd, termios.TCSANOW, attrs)
        try:
            termios.tcflush(self._fd, termios.TCIOFLUSH)
        except OSError:
            pass

    def readline(self) -> bytes:
        deadline = time.monotonic() + self.timeout
        while True:
            idx = self._buf.find(b"\n")
            if idx != -1:
                line = bytes(self._buf[: idx + 1])
                del self._buf[: idx + 1]
                return line
            rem = deadline - time.monotonic()
            if rem <= 0:
                return b""
            r, _, _ = select.select([self._fd], [], [], min(rem, 0.1))
            if r:
                try:
                    chunk = os.read(self._fd, 1024)
                    if chunk:
                        self._buf.extend(chunk)
                except BlockingIOError:
                    pass

    def write(self, data: bytes) -> int:
        total = 0
        view = memoryview(data)
        while total < len(data):
            _, w, _ = select.select([], [self._fd], [], 0.5)
            if not w:
                break
            written = os.write(self._fd, view[total:])
            if written <= 0:
                break
            total += written
        return total

    def flush(self) -> None:
        try:
            termios.tcdrain(self._fd)
        except OSError:
            pass

    def close(self) -> None:
        try:
            os.close(self._fd)
        except OSError:
            pass


class SerialEsp32Transport(BaseEsp32Transport):
    """UART 串口 JSON Lines 传输层（支持 pyserial 与零依赖 POSIX termios，内置断线自动重连）."""

    def __init__(
        self,
        port: str = "/dev/ttyS2",
        baudrate: int = 115200,
        timeout_sec: float = 0.5,
        on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()
        self._running = True
        self._on_sensor_msg = on_sensor_msg
        self._last_ack: Optional[Dict[str, Any]] = None
        self._ser: Any = None
        self._open_port()

        self._reader_thread = threading.Thread(
            target=self._read_loop, name="Esp32SerialReader", daemon=True
        )
        self._reader_thread.start()

    def _open_port(self) -> None:
        try:
            import serial  # type: ignore

            self._ser = serial.Serial(port=self.port, baudrate=self.baudrate, timeout=self.timeout_sec)
            logger.info("已通过 pyserial 打开 ESP32-S3 串口: %s @ %d", self.port, self.baudrate)
        except ImportError:
            self._ser = _PosixSerialPort(port=self.port, baudrate=self.baudrate, timeout=self.timeout_sec)
            logger.info("已通过零依赖 termios 打开 ESP32-S3 串口: %s @ %d", self.port, self.baudrate)

    def _read_loop(self) -> None:
        while self._running:
            if self._ser is None:
                time.sleep(1.0)
                try:
                    with self._lock:
                        self._open_port()
                except Exception:
                    continue
            try:
                raw_line = self._ser.readline()
                if not raw_line:
                    continue
                text = raw_line.decode("utf-8", errors="ignore").strip()
                if not text or not text.startswith("{"):
                    continue
                msg = json.loads(text)
                if msg.get("type") == "ack":
                    self._last_ack = msg
                elif msg.get("type") == "boot":
                    logger.info("收到 ESP32-S3 启动自检帧: %s", msg)
                elif self._on_sensor_msg is not None:
                    self._on_sensor_msg(msg)
            except Exception as exc:
                if self._running:
                    logger.debug("串口读取循环异常，准备重连: %s", exc)
                    with self._lock:
                        try:
                            if self._ser is not None:
                                self._ser.close()
                        except Exception:
                            pass
                        self._ser = None
                    time.sleep(0.8)

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        line_bytes = frame.to_json_line().encode("utf-8")
        with self._lock:
            if self._ser is None:
                try:
                    self._open_port()
                except Exception as exc:
                    return {"ok": False, "transport": "serial", "error": str(exc)}
            try:
                self._ser.write(line_bytes)
                self._ser.flush()
                return {"ok": True, "transport": "serial", "seq": frame.seq}
            except Exception as exc:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
                return {"ok": False, "transport": "serial", "error": str(exc)}

    def close(self) -> None:
        self._running = False
        with self._lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None


class TcpEsp32Transport(BaseEsp32Transport):
    """局域网 Wi-Fi TCP JSON Lines 传输层（适用于 GX10 超算与 ESP32-S3 处于同一 Wi-Fi 热点无线通信）."""

    def __init__(
        self,
        host: str,
        port: int = 9000,
        timeout_sec: float = 1.5,
        on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_sec = timeout_sec
        self._on_sensor_msg = on_sensor_msg
        self._lock = threading.Lock()
        self._sock: Optional[socket.socket] = None
        self._running = True
        self._connect()
        self._reader_thread = threading.Thread(
            target=self._read_loop, name="Esp32TcpReader", daemon=True
        )
        self._reader_thread.start()

    def _connect(self) -> None:
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout_sec)
            sock.settimeout(0.5)
            self._sock = sock
            logger.info("已连接 ESP32-S3 局域网 TCP 节点: %s:%d", self.host, self.port)
        except OSError as exc:
            logger.warning("暂未连上 ESP32-S3 TCP (%s:%d): %s，将在发送时自动重连", self.host, self.port, exc)
            self._sock = None

    def _read_loop(self) -> None:
        buf = ""
        while self._running:
            if self._sock is None:
                threading.Event().wait(1.0)
                continue
            try:
                chunk = self._sock.recv(1024)
                if not chunk:
                    self._sock.close()
                    self._sock = None
                    continue
                buf += chunk.decode("utf-8", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if line.startswith("{"):
                        msg = json.loads(line)
                        if msg.get("type") != "ack" and self._on_sensor_msg:
                            self._on_sensor_msg(msg)
            except socket.timeout:
                continue
            except Exception as exc:
                logger.debug("ESP32 TCP 读取重连: %s", exc)
                self._sock = None

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        data = frame.to_json_line().encode("utf-8")
        with self._lock:
            if self._sock is None:
                self._connect()
            if self._sock is None:
                return {"ok": False, "transport": "tcp", "error": "esp32_unreachable"}
            try:
                self._sock.sendall(data)
                return {"ok": True, "transport": "tcp", "seq": frame.seq}
            except OSError as exc:
                self._sock = None
                return {"ok": False, "transport": "tcp", "error": str(exc)}

    def close(self) -> None:
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass


class NativePinecamTransport(BaseEsp32Transport):
    """松果 CAM 单机原生板载传感器传输层（ST LSM6DSOW 6轴 IMU + cw2015 电池 + 板载警示灯，免 ESP32）."""

    def __init__(self, on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        from robot_ai.hardware.pinecam_sensors import NativePinecamSensorDriver

        self._driver = NativePinecamSensorDriver(on_sensor_msg=on_sensor_msg)

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        return self._driver.send_frame(frame)

    def close(self) -> None:
        self._driver.close()


def create_esp32_transport(
    cfg: Dict[str, Any],
    on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> BaseEsp32Transport:
    """按配置创建对应的硬件传输实例（支持 native 松果板载 IMU / serial / tcp / simulator）."""
    hw_cfg = cfg.get("hardware", {})
    mode = str(hw_cfg.get("esp32_transport", "simulator")).strip().lower()

    if mode == "native":
        try:
            return NativePinecamTransport(on_sensor_msg=on_sensor_msg)
        except Exception as exc:
            logger.warning("初始化松果原生板载 IMU 失败 (%s)，自动降级为虚拟仿真器运行！", exc)
            return SimulatedEsp32Transport(on_sensor_msg=on_sensor_msg)

    if mode == "serial":
        s_cfg = hw_cfg.get("serial", {})
        try:
            return SerialEsp32Transport(
                port=s_cfg.get("port", "/dev/ttyUSB0"),
                baudrate=int(s_cfg.get("baudrate", 115200)),
                timeout_sec=float(s_cfg.get("timeout_sec", 0.5)),
                on_sensor_msg=on_sensor_msg,
            )
        except Exception as exc:
            logger.error("打开串口失败 (%s)，自动降级为虚拟 ESP32 仿真器运行！", exc)
            return SimulatedEsp32Transport(on_sensor_msg=on_sensor_msg)

    if mode == "tcp":
        t_cfg = hw_cfg.get("tcp", {})
        return TcpEsp32Transport(
            host=t_cfg.get("host", "192.168.1.50"),
            port=int(t_cfg.get("port", 9000)),
            on_sensor_msg=on_sensor_msg,
        )

    return SimulatedEsp32Transport(on_sensor_msg=on_sensor_msg)
