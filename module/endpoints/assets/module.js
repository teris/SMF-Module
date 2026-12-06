'use strict';

(() => {
    const page = document.querySelector('#endpoints-content');
    if (!page || page.dataset.initialized) return;
    page.dataset.initialized = 'true';

    const form = page.querySelector('.endpoints-custom-form');
    const catalog = JSON.parse(page.querySelector('#endpoint-catalog').textContent);
    const moduleField = form.elements.namedItem('module');
    const actionField = form.elements.namedItem('action');
    const parameterField = form.elements.namedItem('params');
    const actions = page.querySelector('#endpoint-actions');
    const confirmation = form.elements.namedItem('confirmed');
    const confirmLabel = page.querySelector('#endpoint-confirm-write');
    const status = page.querySelector('#endpoint-status');
    const output = page.querySelector('#endpoint-response');
    let running = false;

    function updateForm() {
        actions.replaceChildren(...Object.keys(catalog[moduleField.value] || {}).map(action => {
            const option = document.createElement('option');
            option.value = action;
            return option;
        }));
        confirmation.checked = false;
        confirmLabel.classList.toggle('d-none', !catalog[moduleField.value]?.[actionField.value]?.writes);
    }

    function display(module, action, result) {
        status.textContent = result.success ? 'Erfolgreich' : 'Fehlgeschlagen';
        status.className = result.success ? 'fw-bold text-success-emphasis' : 'fw-bold text-danger-emphasis';
        output.textContent = JSON.stringify({ module, action, timestamp: new Date().toISOString(), response: result }, null, 2);
    }

    async function run(module, action, params = {}, confirmed = false) {
        if (running) return;
        running = true;
        status.textContent = 'Anfrage läuft …';
        const heartbeat = module === 'system' && action === 'heartbeat';
        try {
            const response = heartbeat
                ? await fetch('index.php?heartbeat=1')
                : await fetch('index.php', {
                    method: 'POST',
                    body: new URLSearchParams({
                        plugin: 'endpoints',
                        action: 'proxy_endpoint',
                        target_module: module,
                        target_action: action,
                        parameters: JSON.stringify(params),
                        confirmed: confirmed ? '1' : '0',
                        csrf_token: document.querySelector('meta[name="csrf-token"]').content,
                    }),
                });
            const result = await response.json();
            display(module, action, result);
        } catch (error) {
            display(module, action, { success: false, error: 'Keine gültige Antwort vom Framework.' });
        } finally {
            running = false;
        }
    }

    page.addEventListener('click', async event => {
        const button = event.target.closest('.endpoints-test-btn');
        if (!button) return;
        event.preventDefault();
        if (button.dataset.action === 'copyResponse') {
            try {
                await navigator.clipboard.writeText(output.textContent);
                status.textContent = 'Antwort kopiert';
            } catch {
                status.textContent = 'Antwort konnte nicht kopiert werden';
            }
            return;
        }
        if (button.dataset.action === 'testHeartbeat') return run('system', 'heartbeat');

        const { module, action, ...params } = JSON.parse(button.dataset.params || '{}');
        if (catalog[module]?.[action]?.writes || Object.keys(params).length > 0) {
            moduleField.value = module;
            actionField.value = action;
            parameterField.value = JSON.stringify(params, null, 2);
            updateForm();
            parameterField.focus();
            return;
        }
        return run(module, action, params);
    });

    moduleField.addEventListener('change', updateForm);
    actionField.addEventListener('input', updateForm);
    parameterField.addEventListener('input', () => { confirmation.checked = false; });
    form.addEventListener('submit', event => {
        event.preventDefault();
        let params;
        try {
            params = JSON.parse(parameterField.value || '{}');
            if (!params || typeof params !== 'object' || Array.isArray(params)) throw new Error();
        } catch {
            display(moduleField.value, actionField.value, { success: false, error: 'Parameter müssen ein gültiges JSON-Objekt sein.' });
            return;
        }
        if (catalog[moduleField.value]?.[actionField.value]?.writes && !confirmation.checked) {
            display(moduleField.value, actionField.value, { success: false, error: 'Bestätige die Änderung am Provider.' });
            return;
        }
        const confirmed = confirmation.checked;
        confirmation.checked = false;
        run(moduleField.value, actionField.value, params, confirmed);
    });
})();
