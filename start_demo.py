"""Build and run the four-department demo on localhost using an isolated database."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
from socket import create_connection
import subprocess
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit
import venv
import webbrowser


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend" / "spa-frontend"
BACKEND = ROOT / "backend"
DEMO = ROOT / ".serenity-demo"
HOST = "127.0.0.1"
FRONTEND_PORT = 3000
API_PORT = 8000


class ReactFiles(SimpleHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        local_file = Path(self.translate_path(path))
        if not local_file.is_file() and not Path(path).suffix:
            self.path = "/index.html"
        super().do_GET()


def run(args, cwd, env=None):
    subprocess.run(args, cwd=cwd, env=env, check=True)


def listening(port):
    try:
        with create_connection((HOST, port), timeout=0.2):
            return True
    except OSError:
        return False


def main():
    if sys.version_info < (3, 10):
        raise RuntimeError("Install Python 3.10 or newer.")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("Install Node.js with npm, then run the script again.")
    if listening(FRONTEND_PORT) or listening(API_PORT):
        raise RuntimeError("Close the existing app using port 3000 or 8000 and run the script again.")

    demo_env = DEMO / "python"
    interpreter = demo_env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not interpreter.exists():
        venv.EnvBuilder(with_pip=True).create(demo_env)
    run([str(interpreter), "-m", "pip", "install", "-r", "requirements.txt"], BACKEND)

    env = dict(
        os.environ, DJANGO_DEBUG="True", DJANGO_ALLOWED_HOSTS="127.0.0.1,localhost",
        DJANGO_SECRET_KEY="local-serenity-demo-only-do-not-use-in-production",
        DATABASE_URL="", SPA_DB_PATH=str(DEMO / "demo.sqlite3"),
        CORS_ALLOWED_ORIGINS=f"http://{HOST}:{FRONTEND_PORT},http://localhost:{FRONTEND_PORT}",
        REACT_APP_API_URL=f"http://{HOST}:{API_PORT}/api", DEMO_PASSWORD="SpaDemo2026!",
        MPESA_CONSUMER_KEY="", MPESA_CONSUMER_SECRET="", FLW_SECRET_KEY="", WHATSAPP_ACCESS_TOKEN="",
    )
    manage = [str(interpreter), "manage.py"]
    run([*manage, "migrate", "--noinput"], BACKEND, env)
    seeded = DEMO / "seeded"
    if not seeded.exists():
        run([*manage, "seed_demo", "--confirm"], BACKEND, env)
        seeded.touch()

    lock = FRONTEND / "package-lock.json"
    installed_lock = DEMO / "package-lock.json"
    cli = ["cmd.exe", "/d", "/c", npm] if os.name == "nt" else [npm]
    if not (FRONTEND / "node_modules").is_dir() or not installed_lock.is_file() or installed_lock.read_bytes() != lock.read_bytes():
        run([*cli, "ci", "--no-audit", "--no-fund"], FRONTEND, env)
        shutil.copyfile(lock, installed_lock)
    run([*cli, "run", "build"], FRONTEND, env)

    files = partial(ReactFiles, directory=str(FRONTEND / "build"))
    with ThreadingHTTPServer((HOST, FRONTEND_PORT), files) as server:
        backend = subprocess.Popen([*manage, "runserver", f"{HOST}:{API_PORT}", "--noreload"], cwd=BACKEND, env=env)
        try:
            deadline = monotonic() + 15
            while not listening(API_PORT):
                if backend.poll() is not None or monotonic() >= deadline:
                    raise RuntimeError("Django did not start. Check the server output above.")
                sleep(0.2)
            url = f"http://{HOST}:{FRONTEND_PORT}"
            print(f"Open {url}/book. Demo owner: owner_demo / SpaDemo2026!", flush=True)
            webbrowser.open(f"{url}/book")
            server.serve_forever()
        finally:
            if backend.poll() is None:
                backend.terminate()
            backend.wait(timeout=10)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDemo stopped.")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
