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
<p id="cert-feedback" class="dashboard-subtle-link" role="status">Zertifikate werden geladen.</p>
<div id="cert-sections" class="cert-sections" hidden></div>
<dialog id="cert-archive-confirm" aria-labelledby="cert-cleanup-title">
    <form method="dialog">
        <h2 id="cert-cleanup-title">Zertifikat über den Agenten bereinigen</h2>
        <p id="cert-archive-target"></p>
        <p>Der Agent prüft das Ablaufdatum und bekannte Konfigurationsverweise auf dem Zielserver. Archivieren entfernt das Zertifikat aus der aktiven Ablage und behält eine Kopie.</p>
        <label id="cert-cleanup-confirmation-label" class="form-label" hidden>
            Zum endgültigen Löschen den Zertifikatsnamen eingeben
            <code class="d-block" id="cert-cleanup-required-name"></code>
            <input id="cert-cleanup-confirmation" class="form-control mt-1" autocomplete="off" spellcheck="false">
        </label>
        <div class="d-flex flex-wrap gap-2 justify-content-end">
            <button type="submit" class="btn btn-outline-secondary" value="cancel" autofocus>Schließen</button>
            <button type="submit" class="btn btn-outline-secondary" value="check" hidden>Auf Server prüfen</button>
            <button type="submit" class="btn btn-outline-secondary" value="archive" hidden>Archivieren</button>
            <button type="submit" class="btn btn-danger" value="delete" hidden disabled>Endgültig löschen</button>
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
