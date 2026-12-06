"""Fixed systemd operations over a local peer-credential-checked socket."""

import os
import pwd
import socket
import struct
import subprocess
import time
from pathlib import Path

COMMANDS = {
    b"reboot\n": ("/usr/bin/systemctl", "--no-block", "reboot"),
    b"restart-vpn\n": ("/usr/bin/systemctl", "--no-block", "restart", "tailscaled.service"),
}
ENABLE = Path("/etc/littlegateway/enable-controls")


def main():
    if int(os.environ.get("LISTEN_PID", 0)) != os.getpid() or os.environ.get("LISTEN_FDS") != "1":
        raise SystemExit("Expected one systemd socket.")
    account = pwd.getpwnam("littlegateway").pw_uid
    cooldown = 0.0
    with socket.socket(fileno=3) as listener:
        while True:
            peer, _ = listener.accept()
            with peer:
                peer.settimeout(1)
                _, uid, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != account:
                    continue
                try:
                    with peer.makefile("rb") as stream:
                        command = stream.readline(32)
                    if command not in COMMANDS or not ENABLE.is_file() or time.monotonic() < cooldown:
                        peer.sendall(b"denied\n")
                        continue
                    peer.sendall(b"accepted\n")
                except OSError:
                    continue
            cooldown = time.monotonic() + 120
            # Give the HTTP response and audit transaction time to complete.
            time.sleep(2)
            if ENABLE.is_file():
                print(f"Executing fixed control: {command.decode('ascii').strip()}", flush=True)
                try:
                    subprocess.run(COMMANDS[command], check=True, timeout=5, stdin=subprocess.DEVNULL)
                except (OSError, subprocess.SubprocessError):
                    print("The fixed control command failed.", flush=True)


if __name__ == "__main__":
    main()
