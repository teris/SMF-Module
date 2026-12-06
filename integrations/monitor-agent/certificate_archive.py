"""Reversibly archive one expired certificate in a supported local store."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import shutil

CERTBOT = Path("/etc/letsencrypt")
ACME_STORES = (Path("/root/.acme.sh"), Path("/usr/local/ispconfig/.acme.sh"))
REFERENCES = tuple(Path(path) for path in ("/etc/nginx", "/etc/apache2", "/etc/httpd", "/etc/postfix",
    "/etc/dovecot", "/etc/haproxy", "/etc/lighttpd", "/etc/caddy", "/etc/traefik",
    "/etc/pure-ftpd", "/etc/systemd/system", "/usr/local/ispconfig/interface/ssl"))
NAME = re.compile(r"[A-Za-z0-9*][A-Za-z0-9_.\-*]{0,119}")


class ArchiveBlocked(ValueError):
    pass


def private_source(path, directory=False):
    attributes = path.lstat()
    correct_type = stat.S_ISDIR(attributes.st_mode) if directory else stat.S_ISREG(attributes.st_mode)
    if not correct_type or attributes.st_uid != 0 or attributes.st_mode & 0o022:
        raise ArchiveBlocked("Der Zertifikatspfad ist kein geschützter Standardpfad.")


def standard_paths(path, source):
    lineage = path.parent.name
    if not NAME.fullmatch(lineage):
        raise ArchiveBlocked("Zertifikatsname wird nicht unterstützt.")
    if source == "Certbot" and path == CERTBOT / "live" / lineage / "cert.pem":
        store = CERTBOT
        live, archive = path.parent, store / "archive" / lineage
        renewal = store / "renewal" / (lineage + ".conf")
        for folder in (store, store / "live", store / "archive", store / "renewal", live, archive):
            private_source(folder, True)
        if renewal.exists() or renewal.is_symlink():
            private_source(renewal)
        for link in live.glob("*.pem"):
            # Relative links remain functional with the same layout in the archive.
            if not link.is_symlink() or Path(os.readlink(link)).is_absolute() or link.resolve().parent != archive.resolve():
                raise ArchiveBlocked("Certbot verwendet eine abweichende Zertifikatsablage.")
        if not path.is_symlink():
            raise ArchiveBlocked("Certbot-Zertifikat ist kein Standard-Link.")
        private_source(path.resolve())
        return store, [live, archive] + ([renewal] if renewal.exists() else []), lineage
    if source == "acme.sh" and path.parent.parent in ACME_STORES:
        store = path.parent.parent
        name = lineage.removesuffix("_ecc")
        if path.name != name + ".cer":
            raise ArchiveBlocked("acme.sh verwendet eine abweichende Zertifikatsablage.")
        for folder in (store, path.parent):
            private_source(folder, True)
        private_source(path)
        private_source(path.parent / (name + ".conf"))
        return store, [path.parent], lineage
    raise ArchiveBlocked("Dieser Zertifikatstyp wird nicht archiviert.")


def identity(path, source):
    try:
        if not path.is_file() or path.stat().st_size > 128_000:
            return None
        return hashlib.sha256(source.encode() + b"\0" + os.fsencode(path) + b"\0" + path.read_bytes()).hexdigest()
    except (OSError, ValueError, RuntimeError):
        return None


def key(path, source):
    try:
        standard_paths(path, source)
        return identity(path, source)
    except (OSError, ValueError, RuntimeError):
        return None


def require_no_references(paths):
    prefixes = tuple(os.fsencode(path) + b"/" if path.is_dir() else os.fsencode(path) for path in paths)
    resolved_prefixes = tuple(os.fsencode(path.resolve()) for path in paths if path.is_dir())
    examined = 0

    def inaccessible(error):
        raise error

    for directory in REFERENCES:
        if not directory.is_dir():
            continue
        for parent, directories, filenames in os.walk(directory, followlinks=False, onerror=inaccessible):
            for name in sorted(filenames + directories):
                examined += 1
                if examined > 15000:
                    raise ArchiveBlocked("Zu viele Konfigurationsdateien für eine sichere Prüfung.")
                candidate = Path(parent, name)
                if candidate.is_symlink():
                    target = os.fsencode(candidate.resolve())
                    if any(target == prefix or target.startswith(prefix + b"/") for prefix in resolved_prefixes):
                        raise ArchiveBlocked("Das Zertifikat wird über einen bestehenden Dateilink referenziert.")
                    if not candidate.exists():
                        continue
                if not candidate.is_file() or candidate.suffix.lower() in {".pem", ".key", ".crt", ".cer", ".pfx", ".p12", ".der"}:
                    continue
                with candidate.open("rb") as stream:
                    data = stream.read(2_000_001)
                if len(data) > 2_000_000:
                    raise ArchiveBlocked("Eine Dienstkonfiguration überschreitet das Prüflimit.")
                if any(prefix in data for prefix in prefixes):
                    raise ArchiveBlocked("Das Zertifikat wird in einer bestehenden Dienstkonfiguration referenziert.")


@contextmanager
def lock(store, source):
    path = store / (".certbot.lock" if source == "Certbot" else ".smf-archive.lock")
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        attributes = os.fstat(fd)
        if not stat.S_ISREG(attributes.st_mode) or attributes.st_uid != 0 or attributes.st_mode & 0o022:
            raise ArchiveBlocked("Die Zertifikatssperre ist nicht geschützt.")
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ArchiveBlocked("Eine Zertifikatsoperation läuft bereits.") from error
        yield
    finally:
        os.close(fd)


def verify(path, source, paths, lineage, expected, is_expired):
    require_no_references(paths)
    if source == "acme.sh":
        settings = (path.parent / (lineage.removesuffix("_ecc") + ".conf")).read_text(errors="replace")
        deployed = re.findall(r"^Le_(?:Real\w+Path|ReloadCmd|DeployHook)=(.*)$", settings, re.M)
        if any(value.strip().strip("'\"") for value in deployed):
            raise ArchiveBlocked("acme.sh hat ein Deployment oder einen Reload-Befehl hinterlegt.")
    if key(path, source) != expected or not is_expired(path):
        raise ArchiveBlocked("Zertifikat ist gültig, wurde geändert oder konnte nicht erneut geprüft werden.")


def review(path, source, expected, is_expired):
    try:
        store, paths, lineage = standard_paths(path, source)
    except FileNotFoundError as error:
        raise ArchiveBlocked("Zur Zertifikatsablage fehlt " + str(error.filename)) from error
    with lock(store, source):
        verify(path, source, paths, lineage, expected, is_expired)


def purge(path, source, expected, job, is_expired):
    if not shutil.rmtree.avoids_symlink_attacks:
        raise ArchiveBlocked("Sicheres Löschen ist auf diesem System nicht verfügbar.")
    destination = archive(path, source, expected, job, is_expired)
    try:
        shutil.rmtree(destination)
    except OSError as error:
        raise ArchiveBlocked("Aus der aktiven Ablage entfernt, Archiv konnte nicht vollständig gelöscht werden: " + destination) from error


def archive(path, source, expected, job, is_expired):
    store, paths, lineage = standard_paths(path, source)
    if not re.fullmatch(r"[a-f0-9]{24}", job):
        raise ArchiveBlocked("Ungültige Auftragskennung.")
    with lock(store, source):
        verify(path, source, paths, lineage, expected, is_expired)
        root = store / ".smf-archive"
        root.mkdir(mode=0o700, exist_ok=True)
        private_source(root, True)
        if root.stat().st_mode & 0o077:
            raise ArchiveBlocked("Das Archivverzeichnis muss nur für root lesbar sein.")
        target = root / job
        target.mkdir(mode=0o700)
        rel = [item.relative_to(store) for item in paths]
        # Write the reversal map before moving the first part of the certificate.
        (target / "manifest.json").write_text(json.dumps({"source": source, "store": str(store),
                                                        "paths": [str(item) for item in rel]}, indent=2))
        moved = []
        try:
            for origin, relative in zip(paths, rel):
                destination = target / relative
                destination.parent.mkdir(mode=0o700, exist_ok=True)
                origin.rename(destination)
                moved.append((origin, destination))
        except OSError:
            for origin, destination in reversed(moved):
                if not origin.exists() and not origin.is_symlink():
                    destination.rename(origin)
            raise
        return str(target)
