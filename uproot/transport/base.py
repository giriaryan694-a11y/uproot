"""Transport interface + shared raw interactive pipe."""
import os
import select
import sys
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass


class TransportError(Exception):
    pass


class TransportTimeout(TransportError):
    pass


class ConnectionLost(TransportError):
    pass


@dataclass
class ExecResult:
    output: str
    exit_code: int = None


class Transport(ABC):
    os_type = "unknown"
    label = ""
    peer = None

    @abstractmethod
    def connect(self): ...

    @abstractmethod
    def exec(self, cmd: str, timeout: int = 60) -> ExecResult: ...

    @abstractmethod
    def interactive(self): ...

    @abstractmethod
    def close(self): ...


def interactive_pipe(fd_obj, send, recv):
    print("[interactive shell - Ctrl+] to detach (line mode: ']]')]", flush=True)
    if os.name == "posix" and sys.stdin.isatty():
        import termios, tty
        old = termios.tcgetattr(0)
        tty.setraw(0)
        try:
            while True:
                r, _, _ = select.select([0, fd_obj], [], [], 0.2)
                if 0 in r:
                    b = os.read(0, 1024)
                    if b"\x1d" in b:
                        break
                    send(b)
                if fd_obj in r:
                    b = recv(4096)
                    if not b:
                        break
                    os.write(1, b)
        finally:
            termios.tcsetattr(0, termios.TCSADRAIN, old)
            print()
    else:
        stop = threading.Event()

        def pump():
            while not stop.is_set():
                try:
                    r, _, _ = select.select([fd_obj], [], [], 0.2)
                    if r:
                        b = recv(4096)
                        if not b:
                            break
                        sys.stdout.write(b.decode(errors="replace"))
                        sys.stdout.flush()
                except Exception:
                    break

        t = threading.Thread(target=pump, daemon=True)
        t.start()
        try:
            while True:
                line = input()
                if line.strip() == "]]":
                    break
                send((line + "\n").encode())
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            stop.set()
