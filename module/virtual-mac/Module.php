<?php
if (PHP_SAPI !== 'cli' && (realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__ || (get_included_files()[0] ?? null) === __FILE__)) { http_response_code(404); exit; }

/**
 * Virtual MAC Module
 * Verwaltung von Virtual MAC Adressen
 */

require_once dirname(dirname(__FILE__)) . '/ModuleBase.php';

// ServiceManager sicherstellen, dass er geladen ist
if (!class_exists('ServiceManager')) {
    require_once dirname(dirname(__FILE__)) . '/../framework.php';
}

class VirtualMacModule extends ModuleBase {
    
    public function getContent() {
        ResourceAccess::requireLegacyModule($this->module_key);
        $translations = $this->tMultiple([
            'module_title', 'virtual_mac_management', 'overview', 'create', 'ip_management',
            'reverse_dns', 'virtual_mac_overview', 'total_virtual_macs', 'assigned_ips',
            'dedicated_servers', 'search_virtual_macs', 'refresh', 'mac_address', 'vm_name',
            'ip_address', 'service_name', 'type', 'created_at', 'actions', 'create_new_virtual_mac',
            'service_name_dedicated_server', 'select_server', 'mac_type', 'ovh_standard', 'vmware',
            'virtual_network_interface', 'create_virtual_mac', 'assign_ip_to_virtual_mac',
            'virtual_machine_name', 'assign_ip_address', 'remove_ip_address', 'remove_ip_from_virtual_mac',
            'reverse_dns_management', 'hostname', 'create_reverse_dns', 'query_reverse_dns',
            'query_reverse_dns_button', 'reverse_dns_information', 'save', 'cancel', 'edit',
            'delete', 'create', 'refresh', 'actions', 'status'
        ]);
        
        // Lade Dedicated Servers für Dropdowns
        try {
            $virtualMacOverview = $this->loadVirtualMacOverviewData();
        } catch (Throwable $error) {
            $this->log('Error loading virtual MAC overview: ' . $error::class, 'ERROR');
            $virtualMacOverview = ['error' => 'OVH Virtual MAC konnte nicht vollständig geladen werden.',
                'macs' => [], 'stats' => ['total_macs' => 0, 'total_ips' => 0, 'total_servers' => 0, 'servers' => []]];
        }
        $servers = $virtualMacOverview['stats']['servers'];
        
        return $this->render('main', [
            'servers' => $servers,
            'translations' => $translations,
            'virtualMacOverview' => $virtualMacOverview
        ]);
    }
    
    /**
     * Gibt den Modul-Inhalt für AJAX-Requests zurück
     */
    private function getContentResponse() {
        return ['success' => true, 'content' => $this->getContent()];
    }
    
    /**
     * Lädt Virtual MAC Übersicht Daten direkt (ohne AJAX)
     */
    private function loadVirtualMacOverviewData(): array {
        $service = new ServiceManager();
        $inventory = $service->getCompleteVirtualMacInfo();
        if (!is_array($inventory) || !ProviderResult::succeeded($inventory)) {
            throw new RuntimeException('OVH MAC-Liste nicht verfügbar.');
        }
        $servers = array_keys($inventory);
        $rows = [];
        $ipCount = 0;
        foreach ($inventory as $server => $entry) {
            $macs = $entry['virtualMacs'];
            foreach ($macs as $mac) {
                $row = is_object($mac) && method_exists($mac, 'toArray') ? $mac->toArray() : (array) $mac;
                if (!is_string($row['macAddress'] ?? null)) continue;
                $addresses = [];
                $vmName = $row['virtualNetworkInterface'] ?? '';
                foreach ($row['ips'] ?? [] as $address) {
                    $item = (array) $address;
                    $ip = $item['ipAddress'] ?? $item['ip'] ?? (is_string($address) ? $address : null);
                    if (is_string($ip)) $addresses[] = $ip;
                    $vmName = $vmName ?: ($item['virtualMachineName'] ?? '');
                }
                $row['service_name'] = $server;
                $row['ipAddresses'] = array_values(array_unique($addresses));
                $row['virtualMachineName'] = $vmName;
                $row['createdAt'] = is_string($row['created_at'] ?? null) ? $row['created_at'] : '';
                $rows[] = $row;
                $ipCount += count($row['ipAddresses']);
            }
        }
        return ['macs' => $rows, 'stats' => ['total_macs' => count($rows), 'total_ips' => $ipCount,
            'servers' => $servers, 'total_servers' => count($servers)]];
    }

    public function handleAjaxRequest($action, $data) {
        ResourceAccess::requireLegacyModule($this->module_key);
        switch ($action) {
            case 'getContent':
                return $this->getContentResponse();
                
            // Virtual MAC Management
            case 'create_virtual_mac':
                return $this->createVirtualMac($data);
                
            case 'get_virtual_mac_details':
                return $this->getVirtualMacDetails($data);
                
            case 'get_all_virtual_macs':
                return $this->getAllVirtualMacs();
                
            case 'delete_virtual_mac':
                return $this->deleteVirtualMac($data);
                
            // IP Management
            case 'assign_ip_to_virtual_mac':
                return $this->assignIPToVirtualMac($data);
                
            case 'remove_ip_from_virtual_mac':
                return $this->removeIPFromVirtualMac($data);
                
            // Reverse DNS
            case 'create_reverse_dns':
                return $this->createReverseDNS($data);
                
            case 'query_reverse_dns':
                return $this->queryReverseDNS($data);
                
            case 'delete_reverse_dns':
                return $this->deleteReverseDNS($data);
                
            // Helper
            case 'get_dedicated_servers':
                return $this->getDedicatedServers();
                
            case 'get_virtual_macs_for_service':
                return $this->getVirtualMacsForService($data);
                
            case 'load_virtual_mac_overview':
                return $this->loadVirtualMacOverview();
                
            case 'get_translations':
                return $this->getTranslations();
                
            default:
                return $this->error($this->t('unknown_action') . ': ' . $action);
        }
    }
    
    private function createVirtualMac($data) {
        $errors = $this->validate($data, [
            'service_name' => 'required',
            'virtual_network_interface' => 'required',
            'type' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            
            $result = $serviceManager->createVirtualMac(
                $data['service_name'],
                $data['virtual_network_interface'],
                $data['type'] ?? 'ovh',
                $data['ip_address'] ?? null
            );
            
            if (!ProviderResult::succeeded($result) || $result === []) {
                return $this->error('OVH hat den Auftrag abgelehnt. IPv4-Adresse, Typ und Berechtigung prüfen.');
            }
            $this->log("Virtual MAC created for service {$data['service_name']}");
            
            return $this->success($result, 'OVH hat die Erstellung angenommen. Der Auftrag kann noch laufen.');
            
        } catch (Exception $e) {
            $this->log('Error creating virtual MAC: ' . $e->getMessage(), 'ERROR');
            return $this->error($this->t('error_creating_virtual_mac') . ': ' . $e->getMessage());
        }
    }
    
    private function getVirtualMacDetails($data) {
        $errors = $this->validate($data, [
            'service_name' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            $address = $data['mac_address'] ?? '';
            if ($address !== '' && !filter_var($address, FILTER_VALIDATE_MAC)) {
                return $this->error('Ungültige MAC-Adresse.');
            }
            $details = $address === '' ? $serviceManager->getVirtualMacAddresses($data['service_name'])
                : $serviceManager->getVirtualMacDetails($data['service_name'], $address);
            if (!ProviderResult::succeeded($details)) {
                return $this->error('OVH hat keine bestätigten MAC-Daten geliefert.');
            }
            
            return $this->success($details);
            
        } catch (Exception $e) {
            $this->log('Error getting virtual MAC details: ' . $e->getMessage(), 'ERROR');
            return $this->error($this->t('error_getting_virtual_mac_details') . ': ' . $e->getMessage());
        }
    }
    
    private function getAllVirtualMacs() {
        try {
            return $this->success($this->loadVirtualMacOverviewData()['macs']);
        } catch (Throwable $error) {
            return $this->error('OVH Virtual MAC konnte nicht geladen werden.');
        }
    }

    private function deleteVirtualMac($data) {
        $errors = $this->validate($data, [
            'service_name' => 'required',
            'mac_address' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            $result = $serviceManager->deleteVirtualMac(
                $data['service_name'],
                $data['mac_address']
            );
            
            $this->log("Virtual MAC {$data['mac_address']} deleted from {$data['service_name']}");
            
            return $this->success($result, 'Virtual MAC erfolgreich gelöscht');
            
        } catch (Exception $e) {
            $this->log('Error deleting virtual MAC: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function assignIPToVirtualMac($data) {
        $errors = $this->validate($data, [
            'service_name' => 'required',
            'mac_address' => 'required',
            'ip_address' => 'required',
            'virtual_machine_name' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            
            $result = $serviceManager->addIPToVirtualMac(
                $data['service_name'],
                $data['mac_address'],
                $data['ip_address'],
                $data['virtual_machine_name']
            );
            
            if (!ProviderResult::succeeded($result) || $result === []) {
                return $this->error('OVH hat die IP-Zuordnung nicht angenommen.');
            }
            $this->log("IP {$data['ip_address']} assigned to MAC {$data['mac_address']}");
            
            return $this->success($result, 'OVH hat den Auftrag zur IP-Zuordnung angenommen.');
            
        } catch (Exception $e) {
            $this->log('Error assigning IP to virtual MAC: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function removeIPFromVirtualMac($data) {
        $errors = $this->validate($data, [
            'service_name' => 'required',
            'mac_address' => 'required',
            'ip_address' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            $result = $serviceManager->removeIPFromVirtualMac(
                $data['service_name'],
                $data['mac_address'],
                $data['ip_address']
            );
            
            $this->log("IP {$data['ip_address']} removed from MAC {$data['mac_address']}");
            
            return $this->success($result, 'IP-Adresse erfolgreich entfernt');
            
        } catch (Exception $e) {
            $this->log('Error removing IP from virtual MAC: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function createReverseDNS($data) {
        $errors = $this->validate($data, [
            'ip_address' => 'required',
            'reverse' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            
            $result = $serviceManager->createIPReverse($data['ip_address'], $data['reverse']);
            
            $this->log("Reverse DNS created: {$data['ip_address']} -> {$data['reverse']}");
            
            return $this->success($result, 'Reverse DNS erfolgreich erstellt');
            
        } catch (Exception $e) {
            $this->log('Error creating reverse DNS: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function queryReverseDNS($data) {
        $errors = $this->validate($data, [
            'ip_address' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            $result = $serviceManager->getIPReverse($data['ip_address']);
            
            return $this->success($result);
            
        } catch (Exception $e) {
            $this->log('Error querying reverse DNS: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function deleteReverseDNS($data) {
        $errors = $this->validate($data, [
            'ip_address' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            $result = $serviceManager->deleteIPReverse($data['ip_address'], null);
            
            $this->log("Reverse DNS deleted for IP {$data['ip_address']}");
            
            return $this->success($result, 'Reverse DNS erfolgreich gelöscht');
            
        } catch (Exception $e) {
            $this->log('Error deleting reverse DNS: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function getDedicatedServers() {
        try {
            $serviceManager = new ServiceManager();
            $servers = $serviceManager->OvhAPI('get', '/dedicated/server');
            
            return $this->success($servers);
            
        } catch (Exception $e) {
            $this->log('Error getting dedicated servers: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function getDedicatedServersList() {
        try {
            $serviceManager = new ServiceManager();
            $servers = $serviceManager->OvhAPI('get', '/dedicated/server');
            
            // Nur Namen für Dropdowns
            $server_names = [];
            foreach ($servers as $server) {
                $server_names[] = $server['name'] ?? $server;
            }
            
            return $server_names;
            
        } catch (Exception $e) {
            $this->log('Error getting dedicated servers list: ' . $e->getMessage(), 'ERROR');
            return [];
        }
    }
    
    private function getVirtualMacsForService($data) {
        $errors = $this->validate($data, [
            'service_name' => 'required'
        ]);
        
        if (!empty($errors)) {
            return $this->error('Validation failed', $errors);
        }
        
        try {
            $serviceManager = new ServiceManager();
            $macs = $serviceManager->OvhAPI('get', '/dedicated/server/' . $data['service_name'] . '/virtualMac');
            
            return $this->success($macs);
            
        } catch (Exception $e) {
            $this->log('Error getting virtual MACs for service: ' . $e->getMessage(), 'ERROR');
            return $this->error($e->getMessage());
        }
    }
    
    private function loadVirtualMacOverview() {
        try {
            return $this->success($this->loadVirtualMacOverviewData());
        } catch (Throwable $error) {
            return $this->error('OVH Virtual MAC konnte nicht geladen werden.');
        }
    }

    public function getStats() {
        try {
            $result = $this->getAllVirtualMacs();
            
            if ($result['success']) {
                $total_ips = 0;
                foreach ($result['data'] as $mac) {
                    if (isset($mac['ipAddresses'])) {
                        $total_ips += count($mac['ipAddresses']);
                    }
                }
                
                return [
                    'total' => count($result['data']),
                    'assigned_ips' => $total_ips
                ];
            }
            
            return ['total' => 0, 'assigned_ips' => 0];
            
        } catch (Exception $e) {
            return ['total' => 0, 'assigned_ips' => 0];
        }
    }
    
    private function getTranslations() {
        $translations = $this->tMultiple([
            'virtual_mac_created_successfully', 'error_creating_virtual_mac',
            'error_getting_virtual_mac_details', 'error_getting_all_virtual_macs',
            'virtual_mac_deleted_successfully', 'error_deleting_virtual_mac',
            'ip_address_assigned_successfully', 'error_assigning_ip',
            'ip_address_removed_successfully', 'error_removing_ip',
            'reverse_dns_created_successfully', 'error_creating_reverse_dns',
            'error_querying_reverse_dns', 'reverse_dns_deleted_successfully',
            'error_deleting_reverse_dns', 'error_getting_dedicated_servers',
            'error_getting_virtual_macs_for_service', 'error_loading_virtual_mac_overview',
            'network_error', 'unknown_error', 'no_virtual_macs_found',
            'loading_virtual_mac_overview'
        ]);
        
        return $this->success($translations);
    }
}
?>