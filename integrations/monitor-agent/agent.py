#!/usr/bin/env python3
"""Read-only Linux monitoring agent."""
import argparse
import ftplib
import hashlib
from glob import glob
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from tls import inspect_endpoint


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, headers=None, data=None, ca=None):
    handlers = [NoRedirect()]
    if ca:
        handlers.append(HTTPSHandler(context=ssl.create_default_context(cafile=ca)))
    opener = build_opener(*handlers)
    with opener.open(Request(url, data=data, headers=headers or {}), timeout=5) as response:
        return json.loads(response.read(4_000_000))


def command(*args, timeout=5):
    return subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout


def result(state, summary, **metrics):
    return {"state": state, "summary": summary, "metrics": metrics}


def os_release():
    release = Path("/etc/os-release")
    if release.exists():
        for line in release.read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
    return "Linux"


def fpm_worker_limit(config):
    files = [config]
    visited = set()
    pools = {}
    global_limit = 0
    while files and len(visited) < 400:
        path = files.pop()
        try:
            path = path.resolve(strict=True)
            if path in visited:
                continue
            visited.add(path)
            if not path.is_file() or path.stat().st_size > 128_000:
                return None
            section = "global"
            for raw in path.read_text(errors="replace").splitlines():
                line = raw.split(";", 1)[0].strip()
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1].strip()
                    if section != "global":
                        pools.setdefault(section, None)
                    continue
                key, _, value = line.partition("=")
                key, value = key.strip(), value.strip().strip("'\"")
                if key == "include" and value:
                    matches = sorted(glob(str(path.parent / value)))
                    if not matches:
                        return None
                    files.extend(Path(match) for match in reversed(matches[:401]))
                elif section == "global" and key == "process.max" and value.isdigit():
                    global_limit = int(value)
                elif section != "global" and key == "pm.max_children" and value.isdigit() and int(value) > 0:
                    pools[section] = int(value)
        except (OSError, RuntimeError):
            return None
    if files or not pools or any(value is None for value in pools.values()):
        return global_limit or None
    capacity = sum(pools.values())
    return min(global_limit, capacity) if global_limit else capacity


def fpm_version(value):
    match = re.search(r"(?:/php/|/php-|php-fpm)(\d+\.\d+)(?:/|$)", value)
    return match[1] if match else None


class Agent:
    def __init__(self, config):
        self.config = config
        self.previous_cpu = self.cpu_ticks()
        self.previous_network = self.network_bytes()
        self.previous_time = time.monotonic()
        self.cache = {}
        self.mysql_counter = None
        self.fpm_limits = {}
        self.disabled = set()

    @staticmethod
    def cpu_ticks():
        fields = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(fields), sum(fields[3:5])

    @staticmethod
    def network_bytes():
        counters = [line.partition(":") for line in Path("/proc/net/dev").read_text().splitlines()[2:]]
        rows = [data.split() for device, _, data in counters if device.strip() != "lo"]
        return sum(int(row[0]) for row in rows), sum(int(row[8]) for row in rows)

    def system(self):
        ticks = self.cpu_ticks()
        net = self.network_bytes()
        ts = time.monotonic()
        total, idle = (value - old for value, old in zip(ticks, self.previous_cpu))
        elapsed = ts - self.previous_time
        received, sent = (round(max(0, value - old) / elapsed) for value, old in zip(net, self.previous_network))
        self.previous_cpu, self.previous_network, self.previous_time = ticks, net, ts
        cpu = round(min(100, max(0, 100 * (1 - idle / max(total, 1)))), 1)
        mem = {line.partition(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
               if line.split()[0].rstrip(":") in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}}
        ram = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1)
        load = [round(value, 2) for value in os.getloadavg()]
        uptime = int(float(Path("/proc/uptime").read_text().split()[0]))
        level = "critical" if max(cpu, ram) >= 97 else "warning" if max(cpu, ram) >= 90 else "ok"
        return result(level, f"CPU {cpu:g} % · RAM {ram:g} %", cpu=cpu, ram=ram, joblast=load,
                      ram_bytes=mem["MemTotal"] * 1024, swap_used_bytes=(mem["SwapTotal"] - mem["SwapFree"]) * 1024,
                      net_rx_bytes_s=received, net_tx_bytes_s=sent, uptime_seconds=uptime)

    def disks(self):
        rows = []
        for mount in self.config.get("mounts", ["/"]):
            disk = shutil.disk_usage(mount)
            stat = os.statvfs(mount)
            used = round(100 * disk.used / max(disk.used + disk.free, 1), 1)
            inodes = round(100 * (1 - stat.f_favail / stat.f_files), 1) if stat.f_files else None
            rows.append({"mount": mount, "used_percent": used, "inode_percent": inodes,
                         "free_gib": round(disk.free / 2**30, 2)})
        highest = max(max(row["used_percent"], row["inode_percent"] or 0) for row in rows)
        return result("critical" if highest >= 95 else "warning" if highest >= 85 else "ok",
                      f"Höchste Belegung {highest:g} %", mounts=rows)

    def updates(self):
        if shutil.which("apt-get"):
            lines = [line for line in command("apt-get", "-s", "-o", "Debug::NoLocking=true",
                                               "dist-upgrade", timeout=12).splitlines() if line.startswith("Inst ")]
            lists = list(Path("/var/lib/apt/lists").glob("*_Packages*"))
            if not lists:
                return result("unknown", "Keine lokalen APT-Paketlisten vorhanden")
            stamp = max(file.stat().st_mtime for file in lists)
            if time.time() - stamp > 3 * 86400:
                return result("warning", "APT-Paketlisten älter als drei Tage", last_index_update=int(stamp))
            packages = []
            for line in lines:
                version = re.search(r"\(([^ )]+)", line)
                packages.append({"package": line.split()[1], "version": version[1] if version else None,
                                 "security": bool(re.search(r"(?:-security(?=[/: ,\]]|$)|Debian-Security:)", line, re.I))})
            security = sum(package["security"] for package in packages)
            reboot = Path("/run/reboot-required").exists()
            visible = packages[:300]
            manageable = [entry["package"] for entry in visible if entry["package"] in self.config.get("manage_packages", [])]
            return result("warning" if security or reboot else "ok",
                          f"{len(lines)} OS-Updates · {security} Security" + (" · Neustart nötig" if reboot else ""),
                          total=len(lines), security=security, reboot=reboot, packages=visible, manageable=manageable,
                          truncated=len(packages) > 300)
        if shutil.which("apk"):
            rows = command("apk", "version", "-l", "<", timeout=10).splitlines()
            packages = [{"package": line.split()[0], "version": line.rsplit("<", 1)[-1].strip(), "security": None}
                        for line in rows if re.search(r"\s<\s", line)]
            return result("ok", f"{len(packages)} OS-Updates · Security unbekannt", total=len(packages),
                          security=None, packages=packages[:300], truncated=len(packages) > 300)
        return result("absent", "Unterstützt werden APT und APK")

    def php(self):
        rows = []
        unavailable = False
        for pool, url in self.config.get("php_status", {}).items():
            try:
                status = request(url)
                rows.append({"pool": pool, "active": status["active processes"], "idle": status["idle processes"],
                             "total": status["total processes"], "queue": status["listen queue"]})
            except (OSError, KeyError, ValueError):
                unavailable = True

        configured = {config.parent.parent.name: config for config in sorted(Path("/etc/php").glob("*/fpm/php-fpm.conf"))
                      if re.fullmatch(r"\d+\.\d+", config.parent.parent.name)}
        masters = {}
        workers = []
        visible = shutil.which("ps") is not None
        if visible:
            output = command("ps", "-eo", "pid=,ppid=,args=")
            for line in output.splitlines():
                fields = line.strip().split(maxsplit=2)
                if len(fields) != 3:
                    continue
                pid, parent, args = fields
                match = re.fullmatch(r"php-fpm: master process \((/.+)\)", args)
                if match:
                    config = Path(match[1])
                    version = fpm_version(str(config))
                    if not version:
                        try:
                            version = fpm_version(str(Path(f"/proc/{pid}/exe").readlink()))
                        except OSError:
                            pass
                    masters[pid] = (version, config)
                elif args.startswith("php-fpm: pool "):
                    workers.append((parent, args.removeprefix("php-fpm: pool ")))

        if not (masters or workers or configured or rows or unavailable or shutil.which("php-fpm")):
            return result("absent", "PHP-FPM nicht erkannt")
        counts = {}
        for parent, _ in workers:
            counts[parent] = counts.get(parent, 0) + 1
        versions = []
        stamp = time.monotonic()
        known = sorted(set(configured) | {version for version, _ in masters.values() if version})
        for version in known[:25]:
            instances = [(pid, config) for pid, (release, config) in masters.items() if release == version]
            paths = [config for _, config in instances] or [configured[version]]
            limits = []
            for path in paths:
                cached = self.fpm_limits.get(path)
                if not cached or stamp - cached[0] >= 300:
                    cached = (stamp, fpm_worker_limit(path))
                    self.fpm_limits[path] = cached
                limits.append(cached[1])
            versions.append({"version": version, "workers": sum(counts.get(pid, 0) for pid, _ in instances) if visible else None,
                             "limit": sum(limits) if limits and all(limit is not None for limit in limits) else None,
                             "running": bool(instances) if visible else None})
        unnamed = sum(counts.get(pid, 0) for pid in counts if pid not in masters or not masters[pid][0])
        if unnamed and versions:
            versions.append({"version": None, "workers": unnamed, "limit": None})
        if not rows:
            rows = sorted({pool for _, pool in workers})
        queued = any(row["queue"] for row in rows if isinstance(row, dict))
        state = "warning" if queued or unavailable or (configured and visible and not masters) else "ok" if visible or rows else "unknown"
        return result(state, f"{len(workers)} sichtbare Worker" if visible else "Lokale Worker-Zahl nicht verfügbar",
                      total=len(workers) if visible else None, pools=rows, versions=versions)

    def mysql(self):
        cli = shutil.which("mariadb") or shutil.which("mysql")
        config = self.config.get("mysql_defaults")
        if not config:
            return self.port_check("MySQL", [3306], ("mariadbd", "mysqld"))
        if not cli:
            return result("unknown", "MySQL-Client fehlt")
        output = command(cli, f"--defaults-extra-file={config}", "--connect-timeout=3", "-N", "-e",
                         "SHOW GLOBAL STATUS WHERE Variable_name IN ('Threads_connected','Threads_running','Questions','Slow_queries','Innodb_buffer_pool_bytes_data'); "
                         "SHOW VARIABLES LIKE 'max_connections';")
        vars = {key.lower(): int(value) for key, value in (line.split("\t") for line in output.splitlines())}
        connected = vars.get("threads_connected", 0)
        maximum = vars.get("max_connections", 0)
        stamp, total = time.monotonic(), vars.get("questions")
        if total is not None:
            if self.mysql_counter:
                previous_stamp, previous_total = self.mysql_counter
                if total >= previous_total and stamp > previous_stamp:
                    vars["queries_per_second"] = round((total - previous_total) / (stamp - previous_stamp), 1)
            self.mysql_counter = (stamp, total)
        return result("warning" if maximum and connected / maximum >= .85 else "ok",
                      f"{connected} von {maximum or '?'} Verbindungen", **vars)

    def redis(self):
        if not self.config.get("redis_info"):
            return self.port_check("Redis", [6379], ("redis-server", "valkey-server"))
        cli = shutil.which("redis-cli")
        if not cli:
            return result("unknown", "redis-cli fehlt")
        args = ["-s", self.config["redis_socket"]] if self.config.get("redis_socket") else []
        if self.config.get("redis_user"):
            args += ["--user", self.config["redis_user"]]
        output = command(cli, *args, "INFO")
        known = {"used_memory", "maxmemory", "connected_clients", "instantaneous_ops_per_sec"}
        vars = {key: int(value.strip()) for key, _, value in (line.partition(":") for line in output.splitlines())
                if key in known}
        if "used_memory" not in vars:
            return result("unknown", "Redis INFO nicht verfügbar")
        used, limit = vars["used_memory"], vars.get("maxmemory", 0)
        return result("warning" if limit and used / limit >= .9 else "ok",
                      f"{used / 2**20:.1f} MiB verwendet", **vars)

    @staticmethod
    def port_check(name, ports, executables=()):
        found = []
        for port in ports:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    found.append(port)
            except OSError:
                continue
        installed = any(shutil.which(executable) or Path("/usr/sbin", executable).is_file() for executable in executables)
        if not found:
            return result("warning" if installed else "absent", f"{name} auf erwartetem lokalen Port nicht erreichbar",
                          installed=installed)
        return result("ok", f"{name} TCP erreichbar", ports=found, installed=installed)

    def ftp(self):
        legacy_ports = self.config.get("ftp_ports", [21, 22])
        ftp_port = self.config.get("ftp_port", legacy_ports[0] if legacy_ports else 21)
        ssh_port = self.config.get("ssh_port", legacy_ports[1] if len(legacy_ports) > 1 else 22)
        expectations = set(self.config.get("file_transfer_required", []))
        rows = []
        ftp = ftplib.FTP()
        try:
            greeting = ftp.connect("127.0.0.1", ftp_port, timeout=1)
            rows.append({"name": "FTP", "port": ftp_port, "state": "ok", "detail": greeting[:120]})
        except (OSError, EOFError, ftplib.Error):
            rows.append({"name": "FTP", "port": ftp_port, "state": "absent", "detail": "Keine FTP-Antwort"})
        finally:
            ftp.close()
        probe = self.config.get("sftp_probe")
        if probe:
            args = ["sftp", "-b", "-", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=3",
                    "-oIdentitiesOnly=yes", "-oUserKnownHostsFile=" + probe["known_hosts"],
                    "-i", probe["identity"], "-P", str(ssh_port), "--", probe["user"] + "@127.0.0.1"]
            try:
                subprocess.run(args, input="pwd\n", text=True, capture_output=True, check=True, timeout=6)
                rows.append({"name": "SFTP", "port": ssh_port, "state": "ok", "detail": "Anmeldung und pwd erfolgreich"})
            except (OSError, subprocess.SubprocessError):
                rows.append({"name": "SFTP", "port": ssh_port, "state": "critical", "detail": "Anmeldung oder pwd fehlgeschlagen"})
        else:
            try:
                with socket.create_connection(("127.0.0.1", ssh_port), timeout=1) as ssh:
                    ssh.settimeout(1)
                    banner = ssh.recv(256)
                state = "ok" if banner.startswith(b"SSH-") else "unknown"
                rows.append({"name": "SSH", "port": ssh_port, "state": state, "detail": "SSH-Banner · ohne SFTP-Anmeldung"})
            except OSError:
                rows.append({"name": "SSH", "port": ssh_port, "state": "absent", "detail": "Keine SSH-Antwort"})
        failed = [row["name"] for row in rows if row["state"] == "critical" or
                  (row["name"].lower() in expectations and row["state"] != "ok")]
        if "sftp" in expectations and not probe:
            failed.append("SFTP")
        online = [row["name"] for row in rows if row["state"] == "ok"]
        level = "critical" if failed else "ok" if online else "absent"
        summary = "Fehler: " + ", ".join(failed) if failed else "Erreichbar: " + ", ".join(online) if online else "Kein Dienst erkannt"
        return result(level, summary, services=rows)

    def sync_inventory_checks(self):
        directory = Path("/run/framework-monitor-agent")
        if not directory.is_dir():
            return
        checks = {"docker", "cron"}
        if self.config.get("inspect_certificates"):
            checks.add("certificates")
        selected = " ".join(sorted(checks - self.disabled))
        target = directory / "probes"
        temporary = directory / ".probes-next"
        try:
            if target.is_file() and target.read_text() == selected:
                return
            temporary.write_text(selected)
            temporary.replace(target)
        except OSError:
            pass

    @staticmethod
    def host_inventory(name):
        try:
            data = json.loads((Path("/run/framework-monitor-probes") / (name + ".json")).read_text())
            if time.time() - data.pop("collected") <= (900 if name == "certificates" else 180):
                return data
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def docker(self):
        inventory = self.host_inventory("docker")
        if inventory is not None:
            rows = inventory["metrics"].get("containers", [])
            expected = set(self.config.get("docker_required", []))
            missing = (expected - {row["name"] for row in rows if row["state"] == "running"}
                       if inventory["metrics"].get("total", 0) <= len(rows) else set())
            inventory["metrics"].update(
                missing_required=sorted(missing),
                manageable=sorted(set(self.config.get("manage_containers", [])) &
                                  {row["name"] for row in rows if row.get("engine", "System") == "System"}))
            if missing:
                inventory["state"] = "critical"
                inventory["summary"] += f" · {len(missing)} erwartete Container fehlen"
            return inventory
        if not shutil.which("docker"):
            return result("absent", "Docker-Client nicht erkannt")
        try:
            output = command("docker", "ps", "-a", "--format", "{{json .}}", timeout=6)
        except (OSError, subprocess.SubprocessError):
            return result("warning", "Docker-Inventar wartet auf den lokalen Prüfdienst")
        rows = []
        for line in output.splitlines()[:500]:
            row = json.loads(line)
            rows.append({"name": row["Names"], "state": row["State"], "detail": row["Status"]})
        running = sum(row["state"] == "running" for row in rows)
        bad = sum("unhealthy" in row["detail"].lower() or row["state"] in {"restarting", "dead"} for row in rows)
        expected = set(self.config.get("docker_required", []))
        missing = expected - {row["name"] for row in rows if row["state"] == "running"}
        manageable = sorted(set(self.config.get("manage_containers", [])) & {row["name"] for row in rows})
        return result("critical" if bad or missing else "ok",
                      f"{running} aktiv · {len(rows) - running} inaktiv" + (f" · {bad + len(missing)} auffällig" if bad or missing else ""),
                      running=running, stopped=len(rows) - running, unhealthy=bad,
                      missing_required=sorted(missing), containers=rows, manageable=manageable)

    def cron(self):
        inventory = self.host_inventory("cron")
        if inventory is None:
            inventory = result("unknown", "Cron- und Timer-Inventar wartet auf den lokalen Prüfdienst")
        heartbeats = []
        for item in self.config.get("cron_heartbeats", []):
            path = Path(item["file"])
            try:
                seen = int(path.stat().st_mtime) if path.is_file() else None
            except OSError:
                seen = None
            state = "ok" if seen and time.time() - seen <= item["max_age"] else "warning"
            heartbeats.append({"name": item["name"], "last": seen, "state": state})
        if heartbeats:
            bad = [row["name"] for row in heartbeats if row["state"] == "warning"]
            inventory["metrics"].update(heartbeats=heartbeats, missing_heartbeats=bad)
            if bad:
                inventory["state"] = "warning"
                inventory["summary"] += f" · {len(bad)} Heartbeats fehlen"
        return inventory

    def proxmox(self):
        config = self.config.get("proxmox")
        if not config:
            installed = Path("/etc/pve").is_dir() or shutil.which("pveversion") is not None
            return result("unknown" if installed else "absent", "Proxmox-API nicht konfiguriert")
        url = config["url"].rstrip("/")
        if urlsplit(url).scheme != "https":
            raise ValueError("Proxmox requires HTTPS")
        resources = request(url + "/api2/json/cluster/resources", ca=config.get("ca"),
                            headers={"Authorization": "PVEAPIToken=" + config["token"]})["data"]
        items = []
        targets = set(self.config.get("manage_guests", []))
        manageable = []
        for row in resources[:500]:
            kind = row.get("type")
            if kind not in {"node", "lxc", "qemu", "storage"}:
                continue
            entry = {"name": row.get("name", row["id"]), "type": kind, "state": row.get("status", "unknown")}
            node, vmid = row.get("node"), row.get("vmid")
            if kind in {"qemu", "lxc"} and isinstance(node, str) and type(vmid) is int:
                target = f"{node}/{kind}/{vmid}"
                entry.update(target=target, node=node, vmid=vmid)
                if target in targets:
                    manageable.append(target)
            items.append(entry)
        nodes = [row for row in items if row["type"] == "node"]
        offline = sum(row["state"] != "online" for row in nodes)
        return result("critical" if offline else "ok", f"{len(nodes)} Nodes · {len(items) - len(nodes)} Ressourcen",
                      resources=items, manageable=manageable)

    def certificates(self):
        if not self.config.get("inspect_certificates"):
            return result("absent", "Lokales Zertifikatsinventar ist nicht aktiviert")
        inventory = self.host_inventory("certificates")
        if inventory is not None:
            return inventory
        binary = shutil.which("certbot")
        if not binary:
            return result("unknown", "Certbot ist nicht verfügbar")
        try:
            output = command(binary, "certificates", timeout=12)
        except (OSError, subprocess.SubprocessError):
            return result("unknown", "Zertifikatsinventar wartet auf den lokalen Prüfdienst")
        items = []
        allowed = set(self.config.get("manage_certificates", []))
        for block in re.split(r"^\s*Certificate Name:\s*", output, flags=re.MULTILINE)[1:151]:
            name = block.splitlines()[0].strip()
            domain = re.search(r"^\s*Domains:\s*(\S+)", block, flags=re.MULTILINE)
            expiry = re.search(r"^\s*Expiry Date:\s*(\S+ \S+)", block, flags=re.MULTILINE)
            if not expiry or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", name):
                continue
            try:
                due = datetime.fromisoformat(expiry[1])
                if due.tzinfo is None:
                    due = due.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            items.append({"id": name, "domain": domain[1] if domain else name, "expires": due.isoformat(),
                          "days": int((due.timestamp() - time.time()) // 86400)})
        expired = sum(cert["days"] < 0 for cert in items)
        soon = sum(0 <= cert["days"] <= 21 for cert in items)
        return result("critical" if expired else "warning" if soon else "ok",
                      f"{len(items)} Zertifikate · {expired} abgelaufen · {soon} laufen bald ab",
                      certificates=items, manageable=[item["id"] for item in items if item["id"] in allowed])

    def archive_certificate(self, identifier, target, action="archive"):
        directory = Path("/run/framework-monitor-agent")
        request = directory / "archive-request.json"
        temporary = directory / ".archive-next"
        reply = Path("/run/framework-monitor-probes/archive-result.json")
        deadline = time.monotonic() + 105
        try:
            temporary.write_text(json.dumps({"id": identifier, "target": target, "action": action, "expires": int(time.time()) + 100}))
            temporary.replace(request)
            while time.monotonic() < deadline:
                try:
                    data = json.loads(reply.read_text())
                    if data.get("id") == identifier and data.get("status") in {"succeeded", "failed", "unconfirmed"}:
                        return data
                except (OSError, ValueError):
                    pass
                time.sleep(2)
        except OSError:
            return {"id": identifier, "status": "failed", "detail": "Lokaler Archivierungsdienst ist nicht verfügbar."}
        finally:
            try:
                request.unlink(missing_ok=True)
            except OSError:
                pass
        return {"id": identifier, "status": "unconfirmed", "detail": "Keine Bestätigung vom lokalen Archivierungsdienst."}

    def upgrade_information(self):
        try:
            installed = Path(__file__).with_name("version.txt").read_text().strip()
        except OSError:
            return {}
        info = {"version": installed}
        try:
            public = Path("/etc/framework-monitor-agent/release-public.pem").read_bytes()
            info["release_key"] = hashlib.sha256(public).hexdigest()
        except OSError:
            pass
        return info

    def upgrade_result(self):
        try:
            path = Path("/run/framework-monitor-update/result.json")
            result = json.loads(path.read_text())
            if re.fullmatch(r"[a-f0-9]{24}", result.get("id", "")) and result.get("status") in {"failed", "succeeded"}:
                return result
        except (OSError, ValueError, TypeError):
            pass
        return None

    def request_upgrade(self, identifier, target):
        if not self.config.get("framework_gateway") or not self.upgrade_information().get("release_key"):
            return {"id": identifier, "status": "failed", "detail": "Signierter Updater ist nicht eingerichtet."}
        if not re.fullmatch(r"[a-f0-9]{64}", target):
            return {"id": identifier, "status": "failed", "detail": "Ungültiges Updateziel."}
        path = Path("/run/framework-monitor-agent/upgrade-request.json")
        try:
            # There is at most one running upgrade per agent. Publish it by rename.
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"id": identifier, "target": target, "expires": int(time.time()) + 150}))
            temporary.replace(path)
        except OSError:
            return {"id": identifier, "status": "failed", "detail": "Lokaler Updater nicht erreichbar."}
        return None

    def perform_operation(self, job):
        operation_id = job.get("id")
        completed = {"id": operation_id, "status": "failed"}
        if not isinstance(operation_id, str) or not re.fullmatch(r"[a-f0-9]{24}", operation_id):
            return completed
        target, kind, action = job.get("target"), job.get("kind"), job.get("action")
        if not isinstance(target, str) or kind in self.disabled:
            return completed
        if kind == "agent" and action == "upgrade":
            return self.request_upgrade(operation_id, target)
        if kind == "certificates" and action in {"check", "archive", "delete"}:
            inventory = self.host_inventory("certificates") or {}
            allowed = inventory.get("metrics", {}).get(action + "_candidates", [])
            if self.config.get("inspect_certificates") and re.fullmatch(r"[a-f0-9]{64}", target) and target in allowed:
                return self.archive_certificate(operation_id, target, action)
            return completed
        try:
            if (kind == "docker" and action in ("start", "stop", "restart") and
                    target in self.config.get("manage_containers", []) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", target)):
                command("docker", action, "--", target, timeout=30)
            elif (kind == "proxmox" and action in ("start", "shutdown", "reboot") and
                  target in self.config.get("manage_guests", []) and
                  re.fullmatch(r"[A-Za-z0-9_.-]+/(?:qemu|lxc)/[1-9][0-9]{0,9}", target)):
                config = self.config["proxmox"]
                node, guest_kind, vmid = target.split("/")
                if urlsplit(config["url"]).scheme != "https":
                    return completed
                url = config["url"].rstrip("/") + f"/api2/json/nodes/{quote(node, safe='')}/{guest_kind}/{vmid}/status/{action}"
                reply = request(url, headers={"Authorization": "PVEAPIToken=" + config["token"],
                                             "Content-Type": "application/x-www-form-urlencoded"},
                                data=b"", ca=config.get("ca"))
                if not reply.get("data"):
                    return completed
            elif (kind == "services" and action in ("start", "stop", "restart") and
                  target in self.config.get("manage_services", []) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@:-]{0,90}\.service", target)):
                command("systemctl", action, "--", target, timeout=30)
            elif (kind == "updates" and action in ("simulate", "upgrade") and
                  target in self.config.get("manage_packages", []) and re.fullmatch(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?", target)):
                options = ["-s"] if action == "simulate" else ["-y", "-o", "DPkg::Lock::Timeout=5"]
                output = command("apt-get", *options, "--only-upgrade", "--no-remove", "install", "--", target,
                                 timeout=25 if action == "simulate" else 240)
                plan = re.search(r"(\d+) upgraded, (\d+) newly installed, (\d+) to remove", output)
                if plan:
                    upgraded, installed, removed = plan.groups()
                    completed["detail"] = f"{upgraded} Updates · {installed} Neuinstallationen · {removed} Entfernungen"
            elif (kind == "certificates" and action in ("renew", "dry-run") and self.config.get("inspect_certificates") and
                  target in self.config.get("manage_certificates", []) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", target)):
                args = ["certbot", "renew", "--non-interactive", "--cert-name", target]
                if action == "dry-run":
                    args.append("--dry-run")
                command(*args, timeout=120)
            else:
                return completed
        except (TimeoutError, subprocess.TimeoutExpired):
            completed["status"] = "unconfirmed"
        except (OSError, KeyError, ValueError, subprocess.SubprocessError):
            pass
        else:
            completed["status"] = "accepted" if kind == "proxmox" else "succeeded"
        return completed

    def endpoints(self):
        urls = self.config.get("endpoints", [])
        if not urls:
            return result("absent", "Keine HTTP-/TLS-Ziele konfiguriert")
        rows = [inspect_endpoint(url) for url in urls[:8]]
        failed = sum(row["state"] == "critical" for row in rows)
        warns = sum(row["state"] == "warning" for row in rows)
        return result("critical" if failed else "warning" if warns else "ok",
                      f"{len(rows)} Ziele · {failed + warns} auffällig", targets=rows)

    def services(self):
        names = self.config.get("services", [])
        if not names or not shutil.which("systemctl"):
            return result("absent", "Keine systemd-Dienste ausgewählt")
        output = subprocess.run(["systemctl", "show", "--property=Id,ActiveState", "--", *names],
                                text=True, capture_output=True, timeout=5).stdout
        rows = [dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
                for block in output.strip().split("\n\n")]
        found = {row["Id"]: row.get("ActiveState", "unknown") for row in rows if "Id" in row}
        states = {name: found.get(name, "unknown") for name in names}
        bad = sum(value != "active" for value in states.values())
        managed = sorted(set(self.config.get("manage_services", [])) & set(states))
        return result("critical" if bad else "ok", f"{len(names)} Dienste · {bad} nicht aktiv", units=states, manageable=managed)

    def measure(self, key, check):
        try:
            return check()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            return result("warning", f"Messung fehlgeschlagen ({type(error).__name__})")

    def run(self, once):
        url = server_origin(self.config)
        headers = {"Authorization": f"Bearer {self.config['token']}", "Content-Type": "application/json"}
        if self.config.get("framework_gateway"):
            headers["X-SMF-Agent-Token"] = self.config["token"]

        def route(path):
            if self.config.get("framework_gateway"):
                return url + "/src/api/monitor-ingest.php"
            return url + "/index.php?route=" + quote(path, safe="") if self.config.get("php_gateway") else url + path

        if self.config.get("php_gateway") or self.config.get("framework_gateway"):
            try:
                current = request(route("/api/agent/config"), headers, ca=self.config.get("server_ca"))
                self.disabled = set(current["disabled"])
            except OSError as error:
                print(f"Agentenkonfiguration derzeit nicht abrufbar: {error}", file=sys.stderr, flush=True)
                return 1
        checks = {"system": (self.system, 0), "disks": (self.disks, 180), "updates": (self.updates, 3600),
                  "php": (self.php, 0), "mysql": (self.mysql, 0), "redis": (self.redis, 0),
                  "ftp": (self.ftp, 180), "docker": (self.docker, 60), "cron": (self.cron, 60),
                  "proxmox": (self.proxmox, 180), "endpoints": (self.endpoints, 300),
                  "services": (self.services, 180), "certificates": (self.certificates, 75)}
        time.sleep(0.25)
        delay = 60
        operation_result = None
        with ThreadPoolExecutor(max_workers=3) as pool:
            while True:
                started = time.monotonic()
                self.sync_inventory_checks()
                futures = {key: pool.submit(self.measure, key, check) for key, (check, interval) in checks.items()
                           if key not in self.disabled and
                           (key not in self.cache or started - self.cache[key][0] >= interval)}
                for key, future in futures.items():
                    self.cache[key] = (time.monotonic(), future.result())
                payload = {"os": os_release(), "hostname": socket.gethostname(), "management_protocol": 1,
                           "agent_release": self.upgrade_information(),
                           "operation_result": operation_result or self.upgrade_result(),
                           "checks": {key: value for key, (_, value) in self.cache.items() if key not in self.disabled}}
                try:
                    reply = request(route("/api/agent/report"), headers, json.dumps(payload).encode(),
                                    self.config.get("server_ca"))
                    disabled = set(reply["disabled"])
                    for key in disabled:
                        self.cache.pop(key, None)
                    self.disabled = disabled
                    delay = max(30, min(reply.get("interval", 60), 120))
                    operation_result = None
                    job = reply.get("operation")
                    if isinstance(job, dict):
                        operation_result = self.perform_operation(job)
                        job_kind = job.get("kind")
                        if job_kind in checks and job_kind not in self.disabled:
                            check, _ = checks[job_kind]
                            refreshed = self.measure(job_kind, check)
                            self.cache[job_kind] = (time.monotonic(), refreshed)
                            payload["checks"][job_kind] = refreshed
                        payload["operation_result"] = operation_result
                        payload["claim_operations"] = False
                        request(route("/api/agent/report"), headers, json.dumps(payload).encode(),
                                self.config.get("server_ca"))
                        operation_result = None
                except OSError as error:
                    print(f"Bericht fehlgeschlagen: {error}", file=sys.stderr, flush=True)
                    if once:
                        return 1
                if once:
                    return 0
                time.sleep(max(1, delay - (time.monotonic() - started)))


def server_origin(config):
    if not isinstance(config, dict):
        raise ValueError("Die Konfiguration muss ein JSON-Objekt sein.")
    if not isinstance(config.get("server"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,160}", config.get("token", "")):
        raise ValueError("Eine Monitor-Adresse und ein gültiger Agentenschlüssel werden benötigt.")
    url = config["server"].rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}):
        raise ValueError("Monitor-Adresse muss HTTPS verwenden.")
    if (not parsed.hostname or parsed.query or parsed.fragment or parsed.username or
            (parsed.path and (not (config.get("php_gateway") or config.get("framework_gateway")) or not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)+", parsed.path)))):
        raise ValueError("Erwartet wird eine Monitor-Domain ohne Pfad oder Zugangsdaten.")
    return url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/etc/sentry-agent/config.json"))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--validate", action="store_true", help="Konfiguration prüfen, ohne eine Verbindung aufzubauen")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Der Agent benötigt Linux.")
    try:
        config = json.loads(args.config.read_text())
        server_origin(config)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    if args.validate:
        print("Agent-Konfiguration ist gültig.")
        return 0
    return Agent(config).run(args.once)


if __name__ == "__main__":
    sys.exit(main())
