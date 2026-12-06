"""Read local inventory. The privileged process never reads the agent key."""
import calendar
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import certificate_archive

RUNTIME = Path("/run/framework-monitor-probes")
PREFERENCES = Path("/run/framework-monitor-agent/probes")
LIMIT = 150
ALIASES = {"@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *",
           "@weekly": "0 0 * * 0", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
           "@hourly": "0 * * * *"}


def result(state, summary, **metrics):
    return {"state": state, "summary": summary, "metrics": metrics}


def command(*args, timeout=7):
    return subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=True,
                          env={**os.environ, "LC_ALL": "C", "TZ": "UTC", "SYSTEMD_COLORS": "0"}).stdout


class DockerConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=2)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def docker_get(path, socket_path=Path("/run/docker.sock")):
    with_socket = DockerConnection(socket_path)
    try:
        with_socket.request("GET", path)
        response = with_socket.getresponse()
        data = response.read(4_000_001)
        if response.status != 200 or len(data) > 4_000_000:
            raise OSError("Docker inventory unavailable")
        return json.loads(data)
    finally:
        with_socket.close()


def docker_sockets():
    default = Path("/run/docker.sock")
    try:
        if stat.S_ISSOCK(default.stat().st_mode):
            yield "System", default
    except OSError:
        pass
    for user in sorted(Path("/run/user").glob("*"))[:64]:
        if not user.name.isdigit() or int(user.name) == 0:
            continue
        path = user / "docker.sock"
        try:
            attributes = path.lstat()
            directory = user.lstat()
            if stat.S_ISDIR(directory.st_mode) and stat.S_ISSOCK(attributes.st_mode) and (
                    directory.st_uid == attributes.st_uid == int(user.name)):
                yield f"Rootless · UID {user.name}", path
        except OSError:
            continue


def timestamp(value):
    if not isinstance(value, str) or value.startswith("0001-"):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return int(stamp.timestamp()) if stamp.tzinfo else None
    except (ValueError, OverflowError):
        return None


def docker():
    engines = list(docker_sockets())
    if not engines:
        state = "warning" if shutil.which("docker") else "absent"
        return result(state, "Kein aktiver lokaler Docker-Socket gefunden", inventory_version=3)
    containers = []
    statuses = []
    deadline = time.monotonic() + 15
    for engine, socket_path in engines[:10]:
        if time.monotonic() >= deadline:
            statuses.append({"engine": engine, "state": "warning", "summary": "Zeitlimit erreicht"})
            continue
        try:
            rows = docker_get("/containers/json?all=true", socket_path)
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError("Invalid container list")
        except (OSError, ValueError, http.client.HTTPException):
            statuses.append({"engine": engine, "state": "warning", "summary": "Docker-Daemon antwortet nicht"})
            continue
        statuses.append({"engine": engine, "state": "ok", "summary": f"{len(rows)} Container"})
        containers.extend((engine, socket_path, row) for row in rows)
    # List each engine before reading container details so a slow engine cannot hide all others.
    containers.sort(key=lambda item: (item[2].get("State") != "running", item[0]))
    rows = []
    for engine, socket_path, entry in containers[:LIMIT]:
        identifier = str(entry.get("Id", ""))
        names = entry.get("Names")
        name = next((name.lstrip("/") for name in names if isinstance(name, str)), "") if isinstance(names, list) else ""
        row = {"name": (name or identifier[:12])[:180], "engine": engine, "image": str(entry.get("Image", ""))[:180],
               "state": str(entry.get("State", "unknown"))[:32], "detail": str(entry.get("Status", ""))[:140],
               "health": "unknown"}
        if re.fullmatch(r"[a-f0-9]{64}", identifier) and time.monotonic() < deadline:
            try:
                info = docker_get("/containers/" + identifier + "/json", socket_path)
                state = info.get("State", {})
                row.update(health=state.get("Health", {}).get("Status", "none"), started=timestamp(state.get("StartedAt")),
                           finished=timestamp(state.get("FinishedAt")), created=timestamp(info.get("Created")),
                           exit_code=state.get("ExitCode") if row["state"] in {"exited", "dead"} else None,
                           restarts=info.get("RestartCount"), restart_policy=info.get("HostConfig", {}).get("RestartPolicy", {}).get("Name"))
            except (OSError, ValueError, AttributeError, http.client.HTTPException):
                pass
        rows.append(row)
    running = sum(row[2].get("State") == "running" for row in containers)
    bad = sum(row[2].get("State") in {"restarting", "dead"} or "unhealthy" in str(row[2].get("Status", "")).lower()
              for row in containers)
    unavailable = sum(row["state"] != "ok" for row in statuses)
    stopped = len(containers) - running
    summary = f"{running} aktiv · {stopped} inaktiv · {bad} auffällig"
    if unavailable:
        summary += f" · {unavailable} Docker-Daemons nicht erreichbar"
    return result("critical" if bad else "warning" if unavailable else "ok", summary,
                  containers=rows, engines=statuses, running=running, stopped=stopped, unhealthy=bad,
                  total=len(containers), detail_version=2, inventory_version=3)


def parse_field(expression, lower, upper, names=()):
    for number, name in enumerate(names, start=lower):
        expression = re.sub(r"(?<![A-Z])" + name + r"(?![A-Z])", str(number), expression)
    values = set()
    for part in expression.split(","):
        match = re.fullmatch(r"(\*|\d+)(?:-(\d+))?(?:/(\d+))?", part)
        if not match:
            raise ValueError("unsupported cron field")
        first, last, step = match.groups()
        start = lower if first == "*" else int(first)
        stop = int(last) if last else (upper if first == "*" else start)
        stride = int(step) if step else 1
        if not lower <= start <= stop <= upper or stride < 1:
            raise ValueError("invalid cron range")
        values.update(range(start, stop + 1, stride))
    return values


def next_run(expression, now, zone):
    fields = ALIASES.get(expression, expression).upper().split()
    if len(fields) != 5:
        return None
    try:
        minutes, hours, month_days, months, week_days = [
            parse_field(field, low, high, names) for field, low, high, names in zip(
                fields, (0, 0, 1, 1, 0), (59, 23, 31, 12, 7),
                ((), (), (), tuple(calendar.month_abbr[i].upper() for i in range(1, 13)), ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")))]
    except ValueError:
        return None
    week_days = {value % 7 for value in week_days}
    start = datetime.fromtimestamp(now, zone)
    at = sorted((hour, minute) for hour in hours for minute in minutes)
    for offset in range(366 * 4 + 2):
        day = start.date() + timedelta(days=offset)
        dom = day.day in month_days
        dow = (day.weekday() + 1) % 7 in week_days
        day_matches = dom and dow if fields[2].startswith("*") or fields[4].startswith("*") else dom or dow
        if day.month not in months or not day_matches:
            continue
        candidates = []
        changes_offset = (datetime(day.year, day.month, day.day, tzinfo=zone).utcoffset() !=
                          datetime(day.year, day.month, day.day, 23, 59, tzinfo=zone).utcoffset())
        for hour, minute in at:
            if offset == 0 and not changes_offset and (hour, minute) < (start.hour, start.minute):
                continue
            wall = datetime(day.year, day.month, day.day, hour, minute)
            first = int(wall.replace(tzinfo=zone).timestamp())
            second = int(wall.replace(tzinfo=zone, fold=1).timestamp()) if changes_offset else first
            if first == second and first > now:
                return min(candidates + [first])
            for stamp in {first, second}:
                if stamp > now and datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == wall:
                    candidates.append(stamp)
        if candidates:
            return min(candidates)
    return None


def job_key(user, shell):
    return user, hashlib.sha256(shell.strip().encode()).digest()


def display_job(shell):
    try:
        parts = shlex.split(shell, comments=False)
    except ValueError:
        return "Cron-Aufgabe"
    while parts and re.match(r"[a-zA-Z_][a-zA-Z0-9_]*=", parts[0]):
        parts.pop(0)
    if not parts:
        return "Cron-Aufgabe"
    executable = Path(parts[0]).name
    if executable in {"sh", "bash", "dash", "php", "php8.2", "php8.3", "php8.4", "php8.5",
                      "python", "python3", "perl", "ruby"}:
        # Show a script name when it is a direct operand. Never send command arguments.
        for operand in parts[1:]:
            if operand.startswith("-"):
                if operand in {"-c", "-r", "-e", "-f", "-m", "-d"}:
                    break
                continue
            if re.fullmatch(r"/[A-Za-z0-9._/+\-]+\.(?:sh|php|py|pl|rb)", operand):
                executable = Path(operand).name
            break
    return executable if re.fullmatch(r"[A-Za-z0-9._+-]{1,48}", executable) else "Cron-Aufgabe"


def cron_log():
    try:
        data = command("journalctl", "--quiet", "--no-pager", "--since=-35 days", "-n", "2000",
                       "-t", "CRON", "-t", "CROND", "-o", "json")
    except (OSError, subprocess.SubprocessError):
        return {}
    launches = {}
    for line in data.splitlines():
        try:
            event = json.loads(line)
            entry = re.fullmatch(r"\(([^)]+)\) CMD \((.*)\)", event.get("MESSAGE", ""))
            if entry:
                key = job_key(*entry.groups())
                launches[key] = max(launches.get(key, 0), int(event["__REALTIME_TIMESTAMP"]) // 1_000_000)
        except (ValueError, KeyError, TypeError):
            continue
    return launches


def cron_entries(now, localized, history):
    files = [(Path("/etc/crontab"), None)]
    files += [(path, None) for path in sorted(Path("/etc/cron.d").glob("*"))
              if re.fullmatch(r"[\w-]+", path.name, re.ASCII)]
    for directory in (Path("/var/spool/cron/crontabs"), Path("/var/spool/cron")):
        files += [(path, path.name) for path in sorted(directory.glob("*"))]
    rows = []
    count = 0
    for path, owner in files[:500]:
        try:
            if not path.is_file() or path.stat().st_size > 128_000:
                continue
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        zone = localized
        for number, line in enumerate(lines, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if re.match(r"^CRON_TZ\s*=", line):
                try:
                    zone = ZoneInfo(line.split("=", 1)[1].strip().strip("'\""))
                except (ValueError, ZoneInfoNotFoundError):
                    zone = None
                continue
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*=", line):
                continue
            size = 1 if line.startswith("@") else 5
            parts = line.split(maxsplit=size + (owner is None))
            if len(parts) != size + 1 + (owner is None):
                continue
            expression = " ".join(parts[:size])
            if not re.fullmatch(r"[@A-Za-z0-9/,* -]{1,100}", expression):
                continue
            user, shell = (parts[-2], parts[-1]) if owner is None else (owner, parts[-1])
            if not re.fullmatch(r"[a-zA-Z0-9_.@$-]{1,64}", user):
                continue
            count += 1
            if len(rows) >= LIMIT:
                continue
            launched = re.split(r"(?<!\\)%", shell, maxsplit=1)[0].strip()
            launches = []
            cursor = now
            if zone:
                # Carry a few upcoming occurrences for jobs that run between reports.
                for _ in range(5):
                    occurrence = next_run(expression, cursor, zone)
                    if occurrence is None:
                        break
                    launches.append(occurrence)
                    if occurrence >= now + 240:
                        break
                    cursor = occurrence
            rows.append({"name": display_job(shell), "user": user, "source": str(path), "line": number,
                         "schedule": expression, "kind": "cron", "last": history.get(job_key(user, launched)),
                         "next": launches[0] if launches else None, "upcoming": launches})
    return rows, count


def systemd_time(value):
    try:
        return int(datetime.strptime(value, "%a %Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        return None


def systemd_duration(value):
    if not value or value == "infinity":
        return None
    if value.isdigit():
        return int(value) / 1_000_000
    units = {"y": 31557600, "month": 2629800, "w": 604800, "d": 86400, "h": 3600,
             "min": 60, "s": 1, "ms": .001, "us": .000001, "µs": .000001}
    total = 0
    for part in value.split():
        match = re.fullmatch(r"(\d+(?:\.\d+)?)([A-Za-zµ]+)", part)
        if not match or match[2] not in units:
            return None
        total += float(match[1]) * units[match[2]]
    return total


def systemd_properties(names, props):
    if not names:
        return []
    output = command("systemctl", "show", "--no-pager", "--property=" + ",".join(props), "--", *names)
    return [dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            for block in output.strip().split("\n\n") if block.strip()]


def timer_firings():
    try:
        output = command("systemctl", "list-timers", "--all", "--no-pager", "--output=json")
        rows = json.loads(output)
        if isinstance(rows, list) and all(isinstance(row, dict) and isinstance(row.get("unit"), str)
                                          and "next" in row and "last" in row for row in rows):
            return {row["unit"]: row for row in rows}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {}


def timer_timestamp(value):
    return value // 1_000_000 if type(value) is int and 0 < value < 253402300800000000 else None


def systemd_timers(now):
    output = command("systemctl", "list-units", "--type=timer", "--all", "--plain", "--no-legend", "--no-pager")
    names = [line.split()[0] for line in output.splitlines() if line.split() and line.split()[0].endswith(".timer")]
    timers = systemd_properties(names[:LIMIT], ("Id", "ActiveState", "SubState", "Unit", "LastTriggerUSec",
                                                "NextElapseUSecRealtime", "NextElapseUSecMonotonic",
                                                "TimersCalendar", "TimersMonotonic"))
    actual = timer_firings()
    services = list(dict.fromkeys(row["Unit"] for row in timers if row.get("Unit", "").endswith(".service")))
    states = {row.get("Id"): row.get("Result") for row in systemd_properties(services, ("Id", "Result"))}
    rows = []
    for timer in timers:
        name = timer.get("Id")
        if not name:
            continue
        state = "running" if timer.get("SubState") == "running" else timer.get("ActiveState")
        last = systemd_time(timer.get("LastTriggerUSec"))
        if name in actual:
            next_at = timer_timestamp(actual[name]["next"])
            last = timer_timestamp(actual[name]["last"]) or last
        else:
            next_at = systemd_time(timer.get("NextElapseUSecRealtime"))
            monotonic = systemd_duration(timer.get("NextElapseUSecMonotonic", ""))
            if monotonic and (scheduled := round(now + monotonic - time.monotonic())) > now:
                next_at = min(next_at, scheduled) if next_at and next_at > now else scheduled
        unit = timer.get("Unit", "")
        schedule = " · ".join(re.findall(r"\b(On[A-Za-z]+=[^;{}]+?)\s*;",
                                         (timer.get("TimersCalendar") or "") + (timer.get("TimersMonotonic") or "")))
        rows.append({"name": name[:180], "source": unit[:180], "kind": "timer", "state": state,
                     "last": last, "next": next_at if next_at and next_at > now else None,
                     "service_result": states.get(unit) if last else None, "schedule": schedule[:150]})
    return rows, len(names)


def cron():
    now = time.time()
    try:
        with open("/etc/localtime", "rb") as file:
            local = ZoneInfo.from_file(file)
    except (OSError, ValueError):
        local = None
    rows, cron_total = cron_entries(now, local, cron_log())
    try:
        services = command("systemctl", "list-units", "--all", "--plain", "--no-legend", "--no-pager",
                           "cron.service", "crond.service")
        states = [fields[2] for line in services.splitlines() if len(fields := line.split()) >= 3 and fields[1] == "loaded"]
        cron_state = "active" if "active" in states else "inactive" if states else "unknown"
    except (OSError, subprocess.SubprocessError):
        cron_state = "unknown"
    for row in rows:
        row["state"] = {"active": "configured", "inactive": "inactive", "unknown": "unknown"}[cron_state]
        if cron_state == "inactive":
            row["next"] = None
            row["upcoming"] = []
    try:
        timers, timer_total = systemd_timers(now)
        timers_available = True
    except (OSError, subprocess.SubprocessError):
        timers, timer_total, timers_available = [], 0, False
    return result("warning" if cron_total and cron_state == "inactive" else "ok",
                  f"{cron_total} Cron-Einträge · {timer_total} systemd-Timer", detail_version=2,
                  jobs=rows + timers, cron_total=cron_total, timer_total=timer_total, cron_state=cron_state,
                  timers_available=timers_available, inventory_at=int(now))


CERTIFICATE_DNS = re.compile(r"(?:\*\.)?[A-Za-z0-9][A-Za-z0-9.-]{0,251}[A-Za-z0-9]|[A-Za-z0-9]")


def public_certificate(path, name, source):
    try:
        target = path.resolve(strict=True)
        if not target.is_file() or target.stat().st_size > 128_000:
            return None
        info = command("openssl", "x509", "-in", str(target), "-noout", "-enddate", "-issuer",
                       "-nameopt", "RFC2253", "-ext", "subjectAltName", timeout=2)
        match = re.search(r"^notAfter=(.+)$", info, re.MULTILINE)
        expires = datetime.strptime(match[1], "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc) if match else None
        if not expires:
            return None
        issuer = re.search(r"^issuer=(.+)$", info, re.MULTILINE)
        domains = [domain for domain in re.findall(r"DNS:([^,\s]+)", info) if CERTIFICATE_DNS.fullmatch(domain)]
        return {"id": name, "domain": domains[0] if domains else name, "domains": domains[:25],
                "source": source, "issuer": issuer[1][:220] if issuer else "",
                "expires": expires.isoformat(), "days": int((expires.timestamp() - time.time()) // 86400)}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None


def certificate_paths():
    paths = [(file, file.parent.name, "Certbot") for file in sorted(Path("/etc/letsencrypt/live").glob("*/cert.pem"))
             if file.is_symlink() or file.is_file()]
    # Only well-known public certificate files are read, never private keys.
    paths += [(Path("/usr/local/ispconfig/interface/ssl/ispserver.crt"), "ISPConfig", "ISPConfig")]
    for store in (Path("/root/.acme.sh"), Path("/usr/local/ispconfig/.acme.sh")):
        for directory in sorted(store.glob("*"))[:150]:
            domain = directory.name.removesuffix("_ecc")
            if CERTIFICATE_DNS.fullmatch(domain):
                paths.append((directory / (domain + ".cer"), domain, "acme.sh"))
    return paths[:150]


def certificates():
    if not shutil.which("openssl"):
        return result("warning", "OpenSSL für die lokale Zertifikatsprüfung fehlt", inventory_version=3)
    items = []
    missing = 0
    deadline = time.monotonic() + 12
    for path, name, source in certificate_paths():
        if not path.exists():
            continue
        if time.monotonic() >= deadline:
            missing += 1
            continue
        cert = public_certificate(path, name, source)
        if cert:
            if cert["days"] < 0 and source in {"Certbot", "acme.sh"} and (check_key := certificate_archive.identity(path, source)):
                cert["check_key"] = check_key
            if cert["days"] < 0 and (archive_key := certificate_archive.key(path, source)):
                cert["archive_key"] = archive_key
            items.append(cert)
        else:
            missing += 1
    expired = sum(cert["days"] < 0 for cert in items)
    soon = sum(0 <= cert["days"] <= 21 for cert in items)
    summary = f"{len(items)} Zertifikate · {expired} abgelaufen · {soon} laufen bald ab" if items else "Keine lokalen Zertifikatsdateien gefunden"
    if missing:
        summary += f" · {missing} Dateien nicht lesbar"
    return result("critical" if expired else "warning" if soon or missing else "ok" if items else "absent",
                  summary, certificates=items, manageable=[], archive_candidates=[item["archive_key"] for item in items if "archive_key" in item],
                  check_candidates=[item["check_key"] for item in items if "check_key" in item],
                  delete_candidates=[item["archive_key"] for item in items if "archive_key" in item],
                  inventory_version=5)


def enabled_checks():
    try:
        with os.fdopen(os.open(PREFERENCES, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)) as source:
            if stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return set(source.read(32).split()) & {"docker", "cron", "certificates"}
    except (OSError, UnicodeError):
        pass
    return set()


def write_snapshot(target, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=RUNTIME, delete=False) as file:
        json.dump(data, file)
        os.fchmod(file.fileno(), 0o640)
    os.replace(file.name, target)


def process_certificate_archive():
    request = PREFERENCES.with_name("archive-request.json")
    target = RUNTIME / "archive-result.json"
    try:
        with os.fdopen(os.open(request, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return
            raw = source.read(2049)
        if len(raw) > 2048:
            return
        job = json.loads(raw)
        identifier = job["id"]
        archive_key = job["target"]
        expiry = job["expires"]
        action = job.get("action", "archive")
        if (not re.fullmatch(r"[a-f0-9]{24}", identifier) or not re.fullmatch(r"[a-f0-9]{64}", archive_key)
                or action not in {"check", "archive", "delete"} or type(expiry) is not int or not time.time() < expiry <= time.time() + 180):
            return
        if target.is_file() and json.loads(target.read_text()).get("id") == identifier:
            return
    except (OSError, ValueError, KeyError, TypeError):
        return
    response = {"id": identifier, "status": "failed", "detail": "Abgelaufenes Zertifikat wurde nicht mehr gefunden."}
    for path, name, source in certificate_paths():
        if source not in {"Certbot", "acme.sh"} or certificate_archive.identity(path, source) != archive_key:
            continue
        def is_expired(candidate):
            record = public_certificate(candidate, name, source)
            return record is not None and record["days"] < 0
        try:
            if action == "check":
                certificate_archive.review(path, source, archive_key, is_expired)
                response.update(status="succeeded", detail="Abgelaufen. In den geprüften Dienstkonfigurationen wurden keine Verweise gefunden.")
            elif action == "delete":
                certificate_archive.purge(path, source, archive_key, identifier, is_expired)
                response.update(status="succeeded", detail="Zertifikat endgültig gelöscht.")
            else:
                destination = certificate_archive.archive(path, source, archive_key, identifier, is_expired)
                response.update(status="succeeded", detail="Archiviert unter " + destination)
        except certificate_archive.ArchiveBlocked as error:
            response["detail"] = str(error)
        except (OSError, RuntimeError):
            response.update(status="unconfirmed", detail="Dateisystemfehler. Zertifikatsablage und Archiv am Host prüfen.")
        break
    write_snapshot(target, response)


def main():
    RUNTIME.mkdir(exist_ok=True)
    enabled = enabled_checks()
    if "certificates" in enabled:
        process_certificate_archive()
    for name, check in (("docker", docker), ("cron", cron), ("certificates", certificates)):
        target = RUNTIME / (name + ".json")
        if name not in enabled:
            target.unlink(missing_ok=True)
            continue
        try:
            data = check()
        except (OSError, ValueError, KeyError, AttributeError, TypeError, http.client.HTTPException):
            data = result("warning", "Lokale Inventarabfrage fehlgeschlagen")
        write_snapshot(target, {"collected": int(time.time()), **data})


if __name__ == "__main__":
    main()
