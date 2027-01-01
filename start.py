"""Sets up and opens Pollen LaunchLab. Run by the two "Start Pollen LaunchLab" files.

Uses only Python's standard library, because nothing else is installed on the first run.
"""
import hashlib
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = HERE / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
READY = ENV / "launchlab-ready.txt"         # written once everything is installed
MARK = HERE / "static" / "launchlab-id.txt"  # the app serves this file, which shows that a running app is this one
PORTS = range(8501, 8521)
MY_ID = hashlib.sha256(str(HERE).encode()).hexdigest()[:20]


class Problem(Exception):
    pass


def running_here(port):
    """Whether this copy of the app already answers on a port."""
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/app/static/{MARK.name}", timeout=2) as page:
            return page.read(100).decode("utf-8", "replace").strip() == MY_ID
    except (OSError, ValueError):
        return False


def is_free(port):
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(1)
                if s.connect_ex((address, port)) == 0:
                    return False
        except OSError:
            pass  # this computer does not use that kind of address
    return True


def works():
    """Whether the virtual environment can still start. It breaks if its Python was removed."""
    try:
        return subprocess.run([str(PYTHON), "-c", "import pip"], capture_output=True, timeout=120).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def set_up():
    """Create the virtual environment and install the packages, if that is not done yet."""
    wanted = hashlib.sha256((HERE / "requirements.txt").read_bytes()).hexdigest()
    usable = PYTHON.exists() and works()
    if usable and READY.exists() and READY.read_text(encoding="utf-8").strip() == wanted:
        return
    print("Setting up for the first time. This needs the internet and takes a few minutes.\n", flush=True)
    if not usable:
        try:
            venv.EnvBuilder(with_pip=True, clear=ENV.exists()).create(ENV)
        except (OSError, subprocess.CalledProcessError) as e:
            raise Problem(f"The app's private Python folder could not be created ({e}).\nCheck that this folder can be "
                          f"written to and that the disk has free space:\n  {HERE}") from e
    done = subprocess.run([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:",
                           "-r", str(HERE / "requirements.txt")], cwd=HERE)
    if done.returncode:
        raise Problem("The packages could not be installed. The reason is in the lines above.\n"
                      "- Check your internet connection, then start this file again.\n"
                      f"- If it says that no matching version was found, your computer ({platform.platform()}, Python "
                      f"{platform.python_version()}) may be too old for one of them.")
    READY.write_text(wanted, encoding="utf-8")
    print("\nSetup is finished.\n", flush=True)


def main():
    print("Pollen LaunchLab\n================\n", flush=True)
    if not (3, 12) <= sys.version_info[:2] <= (3, 15):
        raise Problem(f"This is Python {platform.python_version()}, but the app needs Python 3.12 to 3.15.\n"
                      "Get it from https://www.python.org/downloads/")
    for port in PORTS:
        if not is_free(port) and running_here(port):
            print("The app is already running. Opening its page.", flush=True)
            webbrowser.open(f"http://localhost:{port}")
            return
    set_up()
    MARK.parent.mkdir(exist_ok=True)
    MARK.write_text(MY_ID, encoding="utf-8")
    port = next((p for p in PORTS if is_free(p)), None)
    if port is None:
        raise Problem("No free port was found. Close other programs that show local web pages, then try again.")
    app = subprocess.Popen([str(PYTHON), "-m", "streamlit", "run", str(HERE / "app.py"), "--server.port", str(port),
                            "--server.headless", "true", "--server.address", "localhost"], cwd=HERE, stdin=subprocess.DEVNULL)
    try:
        for _ in range(240):
            if app.poll() is not None:
                raise Problem("The app stopped while starting. The reason is in the lines above.")
            if running_here(port):
                break
            time.sleep(0.5)
        else:
            raise Problem("The app did not start within two minutes.")
        address = f"http://localhost:{port}"
        print(f"\nThe app is open in your browser: {address}\n\nKeep this window open while you use it. To stop the app, "
              "close this window or press Control+C.\n", flush=True)
        webbrowser.open(address)
        if app.wait():
            raise Problem("The app stopped unexpectedly. The reason is in the lines above.")
    except KeyboardInterrupt:
        print("\nStopping the app.", flush=True)
    finally:
        if app.poll() is None:
            app.terminate()
            try:
                app.wait(10)
            except subprocess.TimeoutExpired:
                app.kill()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as e:
        print(f"\nSomething went wrong.\n\n{e if isinstance(e, Problem) else f'{type(e).__name__}: {e}'}", flush=True)
        sys.exit(1)
