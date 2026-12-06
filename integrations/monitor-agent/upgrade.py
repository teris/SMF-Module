"""Install a host-specific update request only after offline signature verification."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import tempfile
import time
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from agent import NoRedirect, server_origin

APP = Path("/opt/framework-monitor-agent")
CONFIG = Path("/etc/framework-monitor-agent/config.json")
TRUST = CONFIG.with_name("release-public.pem")
REQUEST = Path("/run/framework-monitor-agent/upgrade-request.json")
RESULT = Path("/run/framework-monitor-update/result.json")
MAX_RELEASE = 512_000
FILES = ("agent.py", "tls.py", "host_probes.py", "certificate_archive.py", "manage.sh", "upgrade.py",
         "framework-monitor-agent.service", "framework-monitor-probes.service", "framework-monitor-probes.timer",
         "framework-monitor-update.service", "framework-monitor-update.timer", "version.txt")


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", value):
        raise ValueError("Ungültige Agentenversion.")
    return tuple(map(int, value.split(".")))


def read_request(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Ungültige Auftragsdatei.")
        raw = stream.read(1025)
    path.unlink(missing_ok=True)
    job = json.loads(raw)
    if (len(raw) > 1024 or not isinstance(job, dict)
            or not re.fullmatch(r"[a-f0-9]{24}", job.get("id", ""))
            or not re.fullmatch(r"[a-f0-9]{64}", job.get("target", ""))
            or not isinstance(job.get("expires"), int) or not time.time() <= job["expires"] <= time.time() + 180):
        raise ValueError("Auftrag ungültig oder abgelaufen.")
    return job


def fetch_release(config, digest, job_id):
    origin = server_origin(config)
    if not config.get("framework_gateway") or not origin.startswith("https://"):
        raise ValueError("Agenten-Updates benötigen den Framework-Zugang per HTTPS.")
    context = ssl.create_default_context(cafile=config.get("server_ca"))
    client = build_opener(NoRedirect(), ProxyHandler({}), HTTPSHandler(context=context))
    url = origin + "/src/api/monitor-ingest.php?download=release&digest=" + digest + "&job=" + job_id
    with client.open(Request(url, headers={"X-SMF-Agent-Token": config["token"]}), timeout=20) as response:
        return response.read(MAX_RELEASE + 1)


def stage_release(envelope, digest, trust, installed, stage):
    if len(envelope) > MAX_RELEASE:
        raise ValueError("Agentenpaket zu groß.")
    attributes = trust.lstat()
    if not stat.S_ISREG(attributes.st_mode) or attributes.st_uid != 0 or attributes.st_mode & 0o022:
        raise ValueError("Der lokale Signaturschlüssel ist nicht geschützt.")
    signed = json.loads(envelope)
    payload = base64.b64decode(signed["payload"], validate=True)
    proof = base64.b64decode(signed["signature"], validate=True)
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("Das Paket entspricht nicht dem bestätigten Updateziel.")
    signature = stage / "signature.bin"
    signature.write_bytes(proof)
    verified = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(trust), "-signature", str(signature)],
                              input=payload, capture_output=True, timeout=10)
    if verified.returncode:
        raise ValueError("Die Paket-Signatur wurde abgelehnt.")
    release = json.loads(payload)
    if release["component"] != "framework-monitor-agent" or version(release["version"]) <= version(installed):
        raise ValueError("Agentenpaket passt nicht oder ist bereits installiert.")
    files = release["files"]
    if set(files) != set(FILES):
        raise ValueError("Das Paket enthält eine abweichende Dateiliste.")
    for name in FILES:
        (stage / name).write_bytes(base64.b64decode(files[name], validate=True))
    if (stage / "version.txt").read_text().strip() != release["version"]:
        raise ValueError("Versionsangaben im Paket stimmen nicht überein.")
    return release["version"]


def run():
    try:
        job = read_request(REQUEST)
    except FileNotFoundError:
        return
    except (OSError, ValueError, TypeError) as error:
        print(f"Agentenauftrag abgelehnt: {error}")
        return
    result = {"id": job["id"], "status": "failed"}
    try:
        config = json.loads(CONFIG.read_text())
        with tempfile.TemporaryDirectory(prefix="smf-agent-release-") as directory:
            stage = Path(directory)
            release = fetch_release(config, job["target"], job["id"])
            installed = (APP / "version.txt").read_text().strip()
            target = stage_release(release, job["target"], TRUST, installed, stage)
            config_copy = stage / "agent.json"
            config_copy.write_bytes(CONFIG.read_bytes())
            try:
                subprocess.run(["/bin/sh", str(stage / "manage.sh"), "install", str(config_copy), installed], check=True)
            except subprocess.CalledProcessError:
                raise ValueError("Installation fehlgeschlagen. Prüfe den bisherigen Dienstzustand.") from None
        result.update(status="succeeded", detail=f"Agent {target} installiert.")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        result["detail"] = str(error)[:200]
    temporary = RESULT.with_suffix(".tmp")
    temporary.write_text(json.dumps(result))
    temporary.chmod(0o640)
    temporary.replace(RESULT)


if __name__ == "__main__":
    run()
