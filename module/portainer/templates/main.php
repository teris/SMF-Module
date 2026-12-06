<?php
if (!defined('FRAMEWORK_LOADED')) {
    http_response_code(404);
    exit;
}
?>
<section class="dashboard-intro">
    <div><h1>Portainer</h1><p>Docker-Umgebungen und Container</p></div>
    <button class="btn dashboard-primary-button" type="button" id="portainer-refresh">
        <i class="bi bi-arrow-clockwise" aria-hidden="true"></i> Aktualisieren
    </button>
</section>
<section class="dashboard-panel mb-3" aria-labelledby="portainer-connection-title">
    <h2 id="portainer-connection-title">Portainer-Verbindung</h2>
    <p id="portainer-status" role="status">Portainer-Verbindung wird geprüft …</p>
    <details id="portainer-settings">
        <summary>Verbindung einrichten</summary>
        <form id="portainer-form" class="mt-2">
            <div class="d-flex gap-2 flex-wrap align-items-end">
                <label class="form-label mb-0">HTTPS-Basisadresse
                    <input type="url" name="origin" class="form-control" placeholder="https://docker.example.org" maxlength="270" required>
                </label>
                <label class="form-label mb-0">Portainer-API-Schlüssel
                    <input type="password" name="portainer_token" class="form-control" maxlength="512" autocomplete="off" required>
                </label>
                <button class="btn dashboard-primary-button" type="submit">Verbindung prüfen und speichern</button>
            </div>
        </form>
    </details>
</section>
<section class="dashboard-panel mb-3" aria-labelledby="portainer-versions-title" id="portainer-versions" hidden>
    <h2 id="portainer-versions-title">Update-Übersicht</h2>
    <p id="portainer-version-summary" role="status">Versionsübersicht wird geladen …</p>
    <div class="table-responsive mb-3">
        <table class="table table-sm align-middle mb-0" id="portainer-version-table" hidden>
            <thead><tr><th scope="col">Umgebung</th><th scope="col">Portainer-Agent</th>
                <th scope="col">Zielversion</th><th scope="col">Agent-Status</th><th scope="col">Docker Engine</th></tr></thead>
            <tbody id="portainer-version-rows"></tbody>
        </table>
    </div>
    <div class="d-flex flex-wrap gap-2 align-items-end">
        <label class="form-label mb-0">Docker-Umgebung
            <select id="portainer-version-target" class="form-select"></select>
        </label>
        <button type="button" class="btn btn-outline-secondary" id="portainer-version-check">Docker-Version live prüfen</button>
    </div>
    <p id="portainer-version-status" class="mt-2 mb-0" role="status"></p>
</section>
<section class="dashboard-panel" aria-labelledby="portainer-inventory-title" id="portainer-result" hidden>
    <h2 id="portainer-inventory-title">Container</h2>
    <div class="d-flex flex-wrap gap-2 align-items-end mb-3">
        <label class="form-label mb-0">Suche
            <input id="portainer-search" type="search" class="form-control" placeholder="Container oder Image">
        </label>
        <label class="form-label mb-0">Umgebung
            <select id="portainer-environment" class="form-select"><option value="">Alle Umgebungen</option></select>
        </label>
        <label class="form-label mb-0">Zustand
            <select id="portainer-state" class="form-select">
                <option value="">Alle Zustände</option><option value="active">Laufend</option><option value="inactive">Inaktiv</option>
            </select>
        </label>
        <span class="text-body-secondary mb-2" id="portainer-result-count" aria-live="polite"></span>
    </div>
    <div id="portainer-warnings"></div>
    <div class="table-responsive">
        <table class="table table-sm align-middle mb-0">
            <thead><tr><th scope="col">Container</th><th scope="col">Umgebung</th><th scope="col">Image</th>
                <th scope="col">Zustand</th><th scope="col">Docker-Status</th><th scope="col">Updates</th></tr></thead>
            <tbody id="portainer-containers"></tbody>
        </table>
    </div>
    <p id="portainer-empty" class="text-body-secondary mb-0 mt-2" hidden>Keine passenden Container.</p>
</section>
<dialog id="portainer-update-dialog" class="dashboard-panel" aria-labelledby="portainer-update-title">
    <h2 id="portainer-update-title">Image-Update</h2>
    <p id="portainer-update-context"></p>
    <p id="portainer-update-status" role="status"></p>
    <dl id="portainer-update-digests" class="small text-break" hidden>
        <dt>Aktueller Digest</dt><dd id="portainer-update-local"></dd>
        <dt>Registry-Digest</dt><dd id="portainer-update-registry"></dd>
    </dl>
    <p id="portainer-update-impact" hidden>Die Bereitstellung kann den Dienst vorübergehend unterbrechen.</p>
    <form method="dialog" class="d-flex flex-wrap gap-2 justify-content-end">
        <button class="btn btn-outline-secondary" id="portainer-update-close">Schließen</button>
        <button type="button" id="portainer-update-apply" class="btn dashboard-primary-button" hidden>Update ausführen</button>
    </form>
</dialog>
<script src="module/portainer/assets/module.js?v=<?= hash_file('sha256', __DIR__ . '/../assets/module.js') ?>" defer></script>
