'use strict';

(() => {
    const form = document.querySelector('#portainer-form');
    if (!form) return;
    const status = document.querySelector('#portainer-status');
    const result = document.querySelector('#portainer-result');
    const refresh = document.querySelector('#portainer-refresh');
    const settings = document.querySelector('#portainer-settings');
    const search = document.querySelector('#portainer-search');
    const environment = document.querySelector('#portainer-environment');
    const state = document.querySelector('#portainer-state');
    const empty = document.querySelector('#portainer-empty');
    const count = document.querySelector('#portainer-result-count');
    const body = document.querySelector('#portainer-containers');
    const warnings = document.querySelector('#portainer-warnings');
    const states = {
        running: 'Läuft', exited: 'Beendet', created: 'Erstellt', paused: 'Pausiert',
        restarting: 'Startet neu', dead: 'Fehler', removing: 'Wird entfernt',
    };
    const versions = document.querySelector('#portainer-versions');
    const versionSummary = document.querySelector('#portainer-version-summary');
    const versionTable = document.querySelector('#portainer-version-table');
    const versionRows = document.querySelector('#portainer-version-rows');
    const versionTarget = document.querySelector('#portainer-version-target');
    const versionButton = document.querySelector('#portainer-version-check');
    const versionStatus = document.querySelector('#portainer-version-status');
    const dialog = document.querySelector('#portainer-update-dialog');
    const updateContext = document.querySelector('#portainer-update-context');
    const updateStatus = document.querySelector('#portainer-update-status');
    const updateDigests = document.querySelector('#portainer-update-digests');
    const updateImpact = document.querySelector('#portainer-update-impact');
    const updateApply = document.querySelector('#portainer-update-apply');
    const updateClose = document.querySelector('#portainer-update-close');
    let confirmation = null;
    let updating = false;
    let checkGeneration = 0;
    let containers = [];

    function text(tag, value) {
        const node = document.createElement(tag);
        node.textContent = value;
        return node;
    }

    async function request(action, fields = {}) {
        const response = await fetch('index.php', {
            method: 'POST',
            body: new URLSearchParams({plugin: 'portainer', action, ...fields}),
        });
        if (response.status === 401) {
            location.assign('login.php');
            throw new Error('Die Sitzung ist abgelaufen.');
        }
        const decoded = await response.json();
        if (!response.ok || !decoded.success) throw new Error(decoded.error || 'Portainer konnte nicht geladen werden.');
        return decoded.data;
    }

    async function checkUpdate(row) {
        const generation = ++checkGeneration;
        confirmation = null;
        updateContext.textContent = row.environment + ' · ' + row.name;
        document.querySelector('#portainer-update-title').textContent = 'Updateprüfung';
        updateStatus.textContent = 'Version und Image werden geprüft …';
        updateApply.hidden = true;
        updateImpact.hidden = true;
        updateDigests.hidden = true;
        dialog.showModal();
        try {
            const info = await request('check-update', {endpoint: row.endpoint, container: row.id});
            if (generation !== checkGeneration || !dialog.open) return;
            const label = {stack: 'Stack', service: 'Swarm-Dienst', container: 'Container'}[info.kind];
            if (info.target && label) updateContext.textContent = row.environment + ' · ' + label + ' ' + info.target;
            const agent = info.scope === 'portainer-agent';
            document.querySelector('#portainer-update-title').textContent = agent ? 'Portainer-Agent-Update' : 'Image-Update';
            const state = {available: agent ? 'Agent-Update verfügbar' : 'Image-Update verfügbar',
                current: agent ? 'Agent-Version aktuell' : 'Image-Tag aktuell',
                unknown: 'Nicht prüfbar', newer: 'Neuer als Portainer Server'}[info.state];
            const versions = agent && info.installedVersion && info.targetVersion
                ? info.installedVersion + ' → ' + info.targetVersion : '';
            const installed = info.currentVersion ? 'Installierte Image-Version ' + info.currentVersion : '';
            const downloaded = info.downloaded ? 'Neues Image ist vorhanden. Der Container verwendet noch das alte Image.' : '';
            updateStatus.textContent = [state, versions, info.targetImage || info.image, installed, downloaded, info.message].filter(Boolean).join(' · ');
            confirmation = info.confirmation || null;
            updateApply.textContent = info.startsContainer ? 'Aktualisieren und starten' : 'Update ausführen';
            document.querySelector('#portainer-update-local').textContent = info.current || '–';
            document.querySelector('#portainer-update-registry').textContent = info.latest || '–';
            updateDigests.hidden = !info.current && !info.latest;
            updateApply.hidden = !confirmation;
            updateImpact.hidden = !confirmation;
        } catch (error) {
            if (generation === checkGeneration && dialog.open) updateStatus.textContent = error.message;
        }
    }

    async function applyUpdate() {
        if (!confirmation || updating) return;
        const proof = confirmation;
        confirmation = null;
        updating = true;
        updateApply.disabled = true;
        updateClose.disabled = true;
        updateStatus.textContent = 'Portainer führt das Update aus …';
        try {
            const outcome = await request('apply-update', {confirmation: proof});
            updateStatus.textContent = outcome.message;
        } catch (error) {
            updateStatus.textContent = error.message;
        } finally {
            updating = false;
            updateClose.disabled = false;
            updateApply.disabled = false;
            updateApply.hidden = true;
            updateImpact.hidden = true;
            requestInventory('inventory');
        }
    }

    dialog.addEventListener('cancel', event => { if (updating) event.preventDefault(); });
    dialog.addEventListener('close', () => { ++checkGeneration; confirmation = null; });
    updateApply.addEventListener('click', applyUpdate);

    async function showVersionSummary() {
        versionSummary.textContent = 'Versionsübersicht wird geladen …';
        versionTable.hidden = true;
        try {
            const info = await request('versions');
            const labels = {
                direct: 'Direkt verbunden', unknown: 'Nicht ermittelbar', outdated: 'Update verfügbar',
                newer: 'Neuer als Portainer', current: 'Aktuell',
            };
            const rows = info.environments || [];
            const outdated = rows.filter(row => row.state === 'outdated').length;
            const portainer = 'Portainer Server ' + (info.portainer || 'unbekannt') + (info.channel ? ' ' + info.channel : '');
            const available = info.updateAvailable === true
                ? 'Server-Update verfügbar' + (info.latest ? ' → ' + info.latest : '')
                : info.updateAvailable === false ? 'Kein Server-Update gemeldet' : 'Server-Update nicht prüfbar';
            const checked = info.observed ? 'Geprüft ' + new Date(info.observed * 1000).toLocaleString() : '';
            versionSummary.textContent = [portainer, available, outdated + ' Agent-Updates', checked].filter(Boolean).join(' · ');
            versionRows.replaceChildren(...rows.map(row => {
                const line = document.createElement('tr');
                line.append(text('td', row.name), text('td', row.agent || '–'), text('td', row.target || '–'),
                    text('td', labels[row.state] || '–'), text('td', row.docker || '–'));
                if (row.state === 'outdated') line.children[3].className = 'text-warning-emphasis';
                return line;
            }));
            versionTable.hidden = rows.length === 0;
        } catch (error) {
            versionSummary.textContent = error.message;
        }
    }

    async function checkVersions() {
        const selected = versionTarget.value;
        versionButton.disabled = true;
        versionStatus.textContent = 'Versionen werden abgefragt …';
        try {
            const info = await request('versions', {endpoint: selected});
            if (versionTarget.value !== selected) return;
            versionStatus.textContent = 'Docker Engine ' + (info.docker || 'unbekannt')
                + (info.api ? ' · API ' + info.api : '');
        } catch (error) {
            versionStatus.textContent = error.message;
        } finally {
            versionButton.disabled = false;
        }
    }

    versionButton.addEventListener('click', checkVersions);
    versionTarget.addEventListener('change', () => { versionStatus.textContent = ''; });

    function showRows() {
        const query = search.value.trim().toLocaleLowerCase();
        const matches = containers.filter(row =>
            (!environment.value || row.environment === environment.value) &&
            (!state.value || (row.state === 'running') === (state.value === 'active')) &&
            [row.name, row.image].some(value => value.toLocaleLowerCase().includes(query)));
        const rows = matches.map(row => {
            const line = document.createElement('tr');
            const stateClass = row.state === 'running' ? 'text-success-emphasis' : 'text-body-secondary';
            line.append(text('td', row.name), text('td', row.environment), text('td', row.image || '–'),
                text('td', states[row.state] || row.state), text('td', row.detail || '–'));
            line.children[3].className = stateClass;
            const action = line.insertCell();
            if (row.endpoint && row.id) {
                const isAgent = /^(?:(?:docker\.io|index\.docker\.io|registry-1\.docker\.io)\/)?portainer\/agent(?=[:@]|$)/.test(row.image);
                const button = text('button', isAgent ? 'Agent-Update prüfen' : 'Image-Tag prüfen');
                button.type = 'button';
                button.className = 'btn btn-sm btn-outline-secondary';
                button.addEventListener('click', () => checkUpdate(row));
                action.append(button);
            } else {
                action.textContent = '–';
            }
            return line;
        });
        body.replaceChildren(...rows);
        empty.hidden = rows.length > 0;
        count.textContent = rows.length + ' von ' + containers.length + ' angezeigt';
    }

    function showInventory(data) {
        result.hidden = !Array.isArray(data.containers);
        if (!data.configured) {
            status.textContent = 'Noch nicht verbunden. Hinterlege die HTTPS-Adresse und den API-Schlüssel.';
            settings.open = true;
            return;
        }
        form.elements.origin.value = data.origin;
        status.textContent = data.error
            ? data.error + (data.observed ? ' Letzter Stand vom ' + new Date(data.observed * 1000).toLocaleString() : '')
            : data.environments + ' Docker-Umgebungen · ' + data.active + ' aktiv · ' + data.inactive + ' inaktiv';
        if (!Array.isArray(data.containers)) return;
        const targets = data.targets || [];
        versions.hidden = targets.length === 0;
        const previousTarget = versionTarget.value;
        versionTarget.replaceChildren(...targets.map(target => new Option(target.name, target.id)));
        if (targets.some(target => String(target.id) === previousTarget)) versionTarget.value = previousTarget;
        else versionStatus.textContent = '';
        containers = data.containers;
        const previous = environment.value;
        const names = [...new Set(containers.map(row => row.environment))].sort((a, b) => a.localeCompare(b));
        environment.replaceChildren(new Option('Alle Umgebungen', ''), ...names.map(name => new Option(name, name)));
        environment.value = names.includes(previous) ? previous : '';
        warnings.replaceChildren(...(data.warnings || []).map(note => {
            const warning = text('p', note);
            warning.className = 'text-warning-emphasis';
            return warning;
        }));
        showRows();
    }

    async function requestInventory(action, fields = {}) {
        const submit = form.querySelector('button');
        submit.disabled = true;
        refresh.disabled = true;
        status.textContent = 'Portainer wird abgefragt …';
        try {
            const data = await request(action, fields);
            showInventory(data);
            if (data.configured) {
                versions.hidden = false;
                versionButton.disabled = !versionTarget.options.length;
                await showVersionSummary();
            }
            if (action === 'configure') {
                form.elements.portainer_token.value = '';
                settings.open = false;
            }
        } catch (error) {
            status.textContent = error.message;
        } finally {
            submit.disabled = false;
            refresh.disabled = false;
        }
    }

    form.addEventListener('submit', event => {
        event.preventDefault();
        requestInventory('configure', Object.fromEntries(new FormData(form)));
    });
    refresh.addEventListener('click', () => requestInventory('inventory'));
    search.addEventListener('input', showRows);
    environment.addEventListener('change', showRows);
    state.addEventListener('change', showRows);
    requestInventory('inventory');
})();
