<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli' && realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__) {
    http_response_code(404);
    exit;
}

require_once dirname(__DIR__) . '/ModuleBase.php';
require_once dirname(__DIR__, 2) . '/core/FrameworkServices.php';

final class PortainerModule extends ModuleBase
{
    public function getContent(): string
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        return $this->render('main');
    }

    public function handleAjaxRequest($action, $data): array
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        if (!in_array($action, ['inventory', 'configure', 'versions', 'check-update', 'apply-update'], true)) {
            return ['success' => false, 'error' => 'Unbekannte Portainer-Aktion.'];
        }
        HttpSecurity::requireCsrf();
        $identity = Identity::requireIdentity('backend', true);
        session_write_close();
        $provider = FrameworkServices::portainer();
        $result = match ($action) {
            'inventory' => $provider->inventory(),
            'configure' => $provider->configure($data['origin'] ?? null, $data['portainer_token'] ?? null),
            default => $provider->updates($action, $data, $identity['id']),
        };
        return ['success' => true, 'data' => $result];
    }
}
