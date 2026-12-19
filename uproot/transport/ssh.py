"""SSH transport (paramiko): password or private-key auth; deadline-poll exec."""
import shutil
import time
import paramiko

from .base import (Transport, ExecResult, TransportError, TransportTimeout,
                   ConnectionLost, interactive_pipe)


class SSHTransport(Transport):
    def __init__(self, host, port=22, username="root",
                 password=None, key_path=None, passphrase=None):
        self.host, self.port, self.username = host, int(port), username
        self.password, self.key_path, self.passphrase = password, key_path, passphrase
        self.client = None
        self.peer = (host, int(port))
        self.label = f"ssh {username}@{host}:{port}"

    def connect(self):
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs = dict(hostname=self.host, port=self.port, username=self.username,
                      timeout=15, banner_timeout=20, auth_timeout=20,
                      look_for_keys=False, allow_agent=False)
        if self.key_path:
            kwargs["key_filename"] = self.key_path
            if self.passphrase:
                kwargs["passphrase"] = self.passphrase
        else:
            kwargs["password"] = self.password
        try:
            self.client.connect(**kwargs)
        except paramiko.AuthenticationException as e:
            raise TransportError(f"auth failed: {e}")
        except Exception as e:
            raise TransportError(f"connect failed: {e}")
        probe = self.exec("uname -s 2>/dev/null || ver", 10).output.lower()
        if "linux" in probe or "darwin" in probe:
            self.os_type = "linux"
        elif "windows" in probe:
            self.os_type = "windows"

    def exec(self, cmd, timeout=60):
        if not self.client:
            raise ConnectionLost("ssh not connected")
        chan = self.client.get_transport().open_session()
        chan.set_combine_stderr(True)
        chan.exec_command(cmd)
        deadline = time.time() + timeout
        chunks = []
        while True:
            while chan.recv_ready():
                chunks.append(chan.recv(65536))
            if chan.exit_status_ready() and not chan.recv_ready():
                break
            if time.time() > deadline:
                chan.close()
                raise TransportTimeout(f"command exceeded {timeout}s")
            time.sleep(0.05)
        while chan.recv_ready():
            chunks.append(chan.recv(65536))
        code = chan.recv_exit_status()
        chan.close()
        return ExecResult(b"".join(chunks).decode(errors="replace"), code)

    def interactive(self):
        if not self.client:
            raise ConnectionLost("ssh not connected")
        size = shutil.get_terminal_size()
        chan = self.client.get_transport().open_session()
        chan.get_pty(term="xterm-256color", width=size.columns, height=size.lines)
        chan.invoke_shell()

        def recv(n):
            try:
                return chan.recv(n)
            except Exception:
                return b""

        try:
            interactive_pipe(chan, chan.sendall, recv)
        finally:
            chan.close()

    def close(self):
        if self.client:
            self.client.close()
            self.client = None
