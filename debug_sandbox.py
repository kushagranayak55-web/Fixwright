import faulthandler
import logging
import subprocess
import time

faulthandler.dump_traceback_later(45, repeat=True)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def step(name):
    print(f"\n=== {name} ===", flush=True)
    return time.time()


def done(t0):
    print(f"    ok ({time.time() - t0:.1f}s)", flush=True)


t = step("1. Is git installed?")
print(subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=20).stdout.strip())
done(t)

t = step("2. Can Python reach Docker?")
import docker

client = docker.from_env()
print("ping:", client.ping())
done(t)

t = step("3. Is the sandbox image there?")
print(client.images.get("swe-agent-sandbox:latest").short_id)
done(t)

t = step("4. Sandbox.setup(): copy repo, git init, start container")
from servers.sandbox_server import Sandbox

sb = Sandbox()
print(sb.setup("examples/toy_repo"))
done(t)

t = step("5. Run the tests inside the container")
print(sb.run_tests("pytest -x -q -rfE tests", 120))
done(t)

sb.close()
print("\nALL STEPS PASSED")