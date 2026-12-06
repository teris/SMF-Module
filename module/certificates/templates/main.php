<?php
if (!defined('FRAMEWORK_LOADED')) {
    http_response_code(404);
    exit;
}
?>
<section class="dashboard-intro">
    <div><h1>Zertifikate</h1><p>Öffentliche HTTPS-Zertifikate und lokale Zertifikatsbestände</p></div>
    <button class="btn dashboard-primary-button" type="button" id="cert-refresh">
        <i class="bi bi-arrow-clockwise" aria-hidden="true"></i> Aktualisieren
    </button>
</section>
<section class="dashboard-panel mb-3">
    <h2>Öffentliches HTTPS-Zertifikat prüfen</h2>
    <form id="cert-probe-form" class="d-flex flex-wrap gap-2 align-items-end">
        <label class="form-label mb-0">Domain
            <input id="cert-probe-host" class="form-control" type="text" inputmode="url"
                spellcheck="false" autocomplete="off" maxlength="253" required>
        </label>
        <button class="btn dashboard-primary-button" type="submit">Prüfen</button>
    </form>
    <p id="cert-probe-status" class="mt-2 mb-0" role="status"></p>
    <div id="cert-probe-result" class="mt-2" hidden></div>
</section>
<details class="dashboard-panel mb-3">
    <summary class="fw-semibold">Zertifikate ohne Agent bereinigen</summary>
    <p class="mt-2">Lade das Werkzeug herunter und kopiere es auf den Server, auf dem die Zertifikate liegen. Es benötigt dort sudo und OpenSSL.</p>
    <a class="btn btn-sm btn-outline-secondary" href="api/certificates.php?download=cleanup" download>Bereinigungswerkzeug herunterladen</a>
    <p class="mt-2 mb-0">Bestand auf dem Server anzeigen <code>sudo python3 smf-certificate-cleanup.py list</code></p>
</details>
<dialog id="cert-cleanup-dialog" aria-labelledby="cert-cleanup-title">
    <form method="dialog">
        <h2 id="cert-cleanup-title">Zertifikat auf dem Server bereinigen</h2>
        <p id="cert-cleanup-target"></p>
        <p id="cert-cleanup-valid" hidden>Verwende diese Befehle für ein gültiges Zertifikat erst, wenn du geprüft hast, dass es nicht benötigt wird.</p>
        <p><a href="api/certificates.php?download=cleanup" download>Bereinigungswerkzeug herunterladen</a> und auf den angegebenen Server kopieren.</p>
        <dl class="small">
            <dt>Vorab prüfen</dt><dd><code class="text-break" id="cert-cleanup-check"></code></dd>
            <dt>Aus dem aktiven Speicher entfernen und archivieren</dt><dd><code class="text-break" id="cert-cleanup-archive"></code></dd>
            <dt>Endgültig löschen</dt><dd><code class="text-break" id="cert-cleanup-delete"></code></dd>
        </dl>
        <p>Beim endgültigen Löschen fragt das Werkzeug zur Bestätigung nach dem Zertifikatsnamen.</p>
        <button class="btn btn-outline-secondary" autofocus>Schließen</button>
    </form>
</dialog>
<p id="cert-feedback" class="dashboard-subtle-link" role="status">Zertifikate werden geladen.</p>
<div id="cert-sections" class="cert-sections" hidden></div>
<dialog id="cert-archive-confirm">
    <form method="dialog">
        <h2>Abgelaufenes Zertifikat archivieren</h2>
        <p id="cert-archive-target"></p>
        <p>Der Agent prüft bekannte Konfigurationsverweise. Bei Erfolg legt er das Zertifikat und seine Erneuerungskonfiguration in einem geschützten Archiv auf demselben Server ab.</p>
        <div class="d-flex flex-wrap gap-2 justify-content-end">
            <button type="submit" class="btn btn-outline-secondary" value="cancel" autofocus>Abbrechen</button>
            <button type="submit" class="btn btn-danger" value="archive">Archivieren</button>
        </div>
    </form>
</dialog>
<dialog id="cert-confirm">
    <form method="dialog">
        <h2>Erneuerung bestätigen</h2>
        <p id="cert-confirm-domain"></p>
        <div class="d-flex gap-2 justify-content-end">
            <button type="submit" class="btn btn-outline-secondary" value="cancel">Abbrechen</button>
            <button type="submit" class="btn dashboard-primary-button" value="renew">Erneuern</button>
        </div>
    </form>
</dialog>
<script src="assets/dashboard-certificates.js?v=<?= hash_file('sha256', dirname(__DIR__, 3) . '/assets/dashboard-certificates.js') ?>" defer></script>
