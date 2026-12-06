/**
 * Virtual MAC Module JavaScript
 * Verwaltet alle Formulare und UI-Interaktionen für das Virtual-MAC-Modul
 */

window.virtualMacModule = {
    /**
     * Zeigt einen Tab an
     */
    showTab: function(tabName, button) {
        // Alle Tabs ausblenden
        document.querySelectorAll('.virtual-mac-tab-content').forEach(tab => {
            tab.classList.add('hidden');
        });
        
        // Alle Tab-Buttons deaktivieren
        document.querySelectorAll('.tab').forEach(btn => {
            btn.classList.remove('active');
        });
        
        // Gewählten Tab anzeigen
        const targetTab = document.getElementById('virtual-mac-' + tabName);
        if (targetTab) {
            targetTab.classList.remove('hidden');
        }
        
        // Button aktivieren
        if (button) {
            button.classList.add('active');
        }
    },
    
    /**
     * Filtert eine Tabelle
     */
    filterTable: function(tableId, searchTerm) {
        const table = document.getElementById(tableId);
        if (!table) return;
        
        const tbody = table.querySelector('tbody');
        const rows = tbody.querySelectorAll('tr');
        
        rows.forEach(row => {
            const text = row.textContent.toLowerCase();
            if (text.includes(searchTerm.toLowerCase())) {
                row.style.display = '';
            } else {
                row.style.display = 'none';
            }
        });
    },
    
    /**
     * Zeigt ein Ergebnis an
     */
    showResult: function(success, message) {
        const resultDiv = document.getElementById('action-result');
        if (resultDiv) {
            resultDiv.className = `alert alert-${success ? 'success' : 'danger'}`;
            resultDiv.textContent = message;
            resultDiv.style.display = 'block';
            
            // Nach 5 Sekunden ausblenden
            setTimeout(() => {
                resultDiv.style.display = 'none';
            }, 5000);
        }
    },
    
    /**
     * Zeigt Loading-Animation
     */
    showLoading: function() {
        // Loading-Overlay anzeigen
        const overlay = document.createElement('div');
        overlay.id = 'loading-overlay';
        overlay.style.cssText = `
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            background: rgba(0,0,0,0.5);
            display: flex;
            justify-content: center;
            align-items: center;
            z-index: 9999;
        `;
        overlay.innerHTML = '<div class="spinner-border text-light" role="status"><span class="visually-hidden">Laden...</span></div>';
        document.body.appendChild(overlay);
    },
    
    /**
     * Versteckt Loading-Animation
     */
    hideLoading: function() {
        const overlay = document.getElementById('loading-overlay');
        if (overlay) {
            overlay.remove();
        }
    },
    
    /**
     * Initialisiert das Modul
     */
    init: function() {
        const page = document.getElementById('virtual-mac-content');
        if (!page || page.dataset.initialized) return;
        page.dataset.initialized = 'true';

        page.addEventListener('click', event => {
            const tab = event.target.closest('.virtual-mac-tab-btn');
            if (tab) this.showTab(tab.dataset.tab, tab);

            const remove = event.target.closest('[data-delete-mac]');
            if (!remove || !confirm(`Virtual MAC ${remove.dataset.deleteMac} wirklich löschen?`)) return;
            this.send(new URLSearchParams({
                plugin: 'virtual-mac',
                action: 'delete_virtual_mac',
                service_name: remove.dataset.service,
                mac_address: remove.dataset.deleteMac
            }), remove);
        });
        page.addEventListener('submit', event => {
            event.preventDefault();
            this.send(new URLSearchParams(new FormData(event.target)), event.submitter);
        });
        page.querySelector('#virtual-mac-overview-search')?.addEventListener('input', event => {
            this.filterTable('virtual-mac-overview-table', event.target.value);
        });
    },

    send: async function(fields, button) {
        if (this.sending) return;
        this.sending = true;
        if (button) button.disabled = true;
        fields.set('csrf_token', document.querySelector('meta[name="csrf-token"]').content);
        try {
            const response = await fetch('index.php', {method: 'POST', body: fields});
            const result = await response.json();
            const ok = response.ok && result.success;
            const query = fields.get('action') === 'query_reverse_dns';
            const details = query && ok ? ' ' + JSON.stringify(result.data) : '';
            this.showResult(ok, (result.message || result.error || 'Keine bestätigte Antwort vom Framework.') + details);
            if (ok && !query) window.setTimeout(() => window.location.reload(), 700);
        } catch {
            this.showResult(false, 'Keine gültige Antwort vom Framework.');
        } finally {
            if (button) button.disabled = false;
            this.sending = false;
        }
    }
};

window.virtualMacModule.init();
