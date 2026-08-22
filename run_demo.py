"""Start the two supplied mock systems and the unified API together."""
import sys
import socket
import subprocess
from pathlib import Path


ROOT = Path(__file__).parent
COMMANDS = [
    [sys.executable, "services/rest_service.py", "--port", "8081"],
    [sys.executable, "services/xml_service.py", "--port", "8082"],
    [sys.executable, "app.py", "--port", "8090"],
]
PORTS = (8081, 8082, 8090)


def port_is_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.settimeout(0.2)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def verify_ports_are_free() -> bool:
    busy_ports = [str(port) for port in PORTS if port_is_in_use(port)]
    if not busy_ports:
        return True

    print(f"Cannot start the demo. Port(s) already in use: {', '.join(busy_ports)}.")
    print("Stop the previous demo with Ctrl+C, then run this command again.")
    print("If needed, find the exact process in PowerShell:")
    print("Get-NetTCPConnection -LocalPort 8081,8082,8090 -State Listen | Select LocalPort,OwningProcess")
    return False


def main() -> None:
    if not verify_ports_are_free():
        raise SystemExit(1)

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    processes = [subprocess.Popen(command, cwd=ROOT, creationflags=creationflags)
                 for command in COMMANDS]
    print("Demo running. Open http://127.0.0.1:8090/ (Ctrl+C to stop).")
    try:
        for process in processes:
            process.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            if process.poll() is None:
                process.wait()


if __name__ == "__main__":
    main()
