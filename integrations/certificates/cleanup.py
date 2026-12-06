# The download prepends the shared certificate_archive.py implementation.
import argparse
from datetime import datetime, timezone
import secrets
import shutil
import subprocess
import sys


def candidates():
    for path in sorted(CERTBOT.glob("live/*/cert.pem")):
        yield path, path.parent.name, "Certbot"
    for store in ACME_STORES:
        for folder in sorted(store.glob("*")):
            name = folder.name.removesuffix("_ecc")
            if NAME.fullmatch(name):
                yield folder / (name + ".cer"), name, "acme.sh"


def expires_at(path):
    if path.stat().st_size > 128_000:
        raise ArchiveBlocked("Das Zertifikat ist zu groß.")
    output = subprocess.run(["openssl", "x509", "-in", str(path.resolve(strict=True)), "-noout", "-enddate"],
                            capture_output=True, check=True, text=True, timeout=3).stdout.strip()
    if not output.startswith("notAfter="):
        raise ArchiveBlocked("Das Ablaufdatum ist nicht lesbar.")
    return datetime.strptime(output[9:], "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc)


def select(source, name, expiry):
    matching = []
    for path, label, manager in candidates():
        if label == name and manager == source:
            try:
                if expires_at(path) == expiry:
                    matching.append(path)
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
    if len(matching) != 1:
        raise ArchiveBlocked("Kein eindeutiges Zertifikat auf diesem Server gefunden. Prüfe den Bestand mit list.")
    return matching[0]


def cleanup():
    parser = argparse.ArgumentParser(description="Bereinigt einzelne lokale Certbot- oder acme.sh-Zertifikate ohne Agent.")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="Standardbestände und Ablaufdaten anzeigen")
    for action in ("check", "archive", "delete"):
        command = actions.add_parser(action)
        command.add_argument("source", choices=("Certbot", "acme.sh"))
        command.add_argument("name")
        command.add_argument("expiry", help="Ablaufdatum mit Zeitzone aus der Liste")
        command.add_argument("--allow-valid", action="store_true", help="Nur für ein nach eigener Prüfung ungenutztes Zertifikat")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise ArchiveBlocked("Mit sudo auf dem Server ausführen, auf dem die Zertifikate liegen.")
    if not shutil.which("openssl"):
        raise ArchiveBlocked("OpenSSL wurde nicht gefunden.")
    if args.action == "list":
        for path, label, source in candidates():
            try:
                if key(path, source):
                    print(f"{source}\t{label}\t{expires_at(path).isoformat()}")
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
        return

    if not NAME.fullmatch(args.name):
        raise ArchiveBlocked("Ungültiger Zertifikatsname.")
    expiry = datetime.fromisoformat(args.expiry)
    if expiry.tzinfo is None:
        raise ArchiveBlocked("Das Ablaufdatum muss eine Zeitzone enthalten.")
    path = select(args.source, args.name, expiry)
    expected = key(path, args.source)
    if not expected:
        raise ArchiveBlocked("Ablage entspricht keinem unterstützten geschützten Zertifikatsspeicher.")
    if expiry >= datetime.now(timezone.utc) and not args.allow_valid:
        raise ArchiveBlocked("Das Zertifikat ist noch gültig. Für nachweislich ungenutzte Zertifikate ist --allow-valid erforderlich.")
    if args.action == "check":
        _, paths, _ = standard_paths(path, args.source)
        require_no_references(paths)
        print(f"Gefunden: {path}\nDie bekannten Dienstkonfigurationen enthalten keinen Verweis. Vor dem Verschieben wird erneut geprüft.")
        return

    if args.action == "delete":
        if not sys.stdin.isatty():
            raise ArchiveBlocked("Endgültiges Löschen benötigt eine interaktive Bestätigung.")
        if not shutil.rmtree.avoids_symlink_attacks:
            raise ArchiveBlocked("Endgültiges Löschen wird auf diesem System nicht unterstützt.")
        if input(f"{args.source} {args.name} ({expiry.isoformat()}) endgültig löschen? Tippe den Zertifikatsnamen: ") != args.name:
            raise ArchiveBlocked("Löschen abgebrochen.")
    os.umask(0o077)
    destination = archive(path, args.source, expected, secrets.token_hex(12),
                          lambda candidate: expires_at(candidate) == expiry and
                          (args.allow_valid or expiry < datetime.now(timezone.utc)))
    if args.action == "delete":
        try:
            shutil.rmtree(destination)
        except OSError as error:
            raise ArchiveBlocked(f"Aus dem aktiven Speicher entfernt, Archiv nur teilweise gelöscht: {destination}. {error}") from error
        print("Zertifikat, Schlüssel und Erneuerungskonfiguration wurden gelöscht.")
    else:
        print(f"Zertifikat aus dem aktiven Speicher entfernt. Archiv: {destination}")


if __name__ == "__main__":
    try:
        cleanup()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, EOFError) as error:
        sys.exit(str(error))
