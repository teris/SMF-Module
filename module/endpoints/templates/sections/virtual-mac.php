<?php
if (PHP_SAPI !== 'cli' && (realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__ || (get_included_files()[0] ?? null) === __FILE__)) { http_response_code(404); exit; }
?>
<div class="card mt-4">
    <div class="card-header">
        <h3 class="mb-0">🔌 <?= t('virtual_mac_api_endpoints') ?></h3>
    </div>
    <div class="card-body">
        <div class="row">
            <div class="col-md-2 mb-2">
                <button class="btn btn-outline-warning w-100 endpoints-test-btn" data-module="endpoints" data-action="proxy_endpoint" data-params='{"module":"virtual-mac","action":"get_all_virtual_macs"}'>📋 <?= t('all_virtual_macs') ?></button>
            </div>
            <div class="col-md-2 mb-2">
                <button class="btn btn-outline-warning w-100 endpoints-test-btn" data-module="endpoints" data-action="proxy_endpoint" data-params='{"module":"virtual-mac","action":"get_dedicated_servers"}'>🖥️ <?= t('dedicated_servers') ?></button>
            </div>
            <div class="col-md-2 mb-2">
                <button class="btn btn-outline-warning w-100 endpoints-test-btn" data-module="endpoints" data-action="proxy_endpoint" data-params='{"module":"virtual-mac","action":"get_virtual_mac_details","service_name":""}'>🔍 <?= t('mac_details') ?></button>
            </div>
            <div class="col-md-2 mb-2">
                <button class="btn btn-outline-warning w-100 endpoints-test-btn" data-module="endpoints" data-action="proxy_endpoint" data-params='{"module":"virtual-mac","action":"create_virtual_mac","service_name":"","virtual_network_interface":"","type":"ovh","ip_address":""}'>➕ <?= t('virtual_mac') ?></button>
            </div>
            <div class="col-md-2 mb-2">
                <button class="btn btn-outline-warning w-100 endpoints-test-btn" data-module="endpoints" data-action="proxy_endpoint" data-params='{"module":"virtual-mac","action":"assign_ip_to_virtual_mac","service_name":"","mac_address":"","ip_address":"","virtual_machine_name":"test-vm"}'>🌐 <?= t('assign_ip') ?></button>
            </div>
            <div class="col-md-2 mb-2">
                <button class="btn btn-outline-warning w-100 endpoints-test-btn" data-module="endpoints" data-action="proxy_endpoint" data-params='{"module":"virtual-mac","action":"create_reverse_dns","ip_address":"","reverse":"test.example.com"}'>🔄 <?= t('reverse_dns') ?></button>
            </div>
        </div>
    </div>
</div>


