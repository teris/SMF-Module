<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli' && realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__) {
    http_response_code(404);
    exit;
}

require_once dirname(__DIR__) . '/ModuleBase.php';
require_once dirname(__DIR__, 2) . '/core/FrameworkServices.php';

final class CertificatesModule extends ModuleBase
{
    public function getContent(): string
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        return $this->render('main');
    }

    public function handleAjaxRequest($action, $data): array
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        if (!in_array($action, ['check', 'archive', 'delete', 'renew', 'dry-run'], true)) {
            return ['success' => false, 'error' => 'Unbekannte Zertifikatsaktion.'];
        }
        ResourceAccess::requireLegacyModule('monitor');
        HttpSecurity::requireCsrf();
        session_write_close();
        $job = FrameworkServices::monitorJobs()->queue([
            'id' => $data['host'] ?? null, 'kind' => 'certificates', 'operation' => $action,
            'target' => $data['target'] ?? null, 'confirmed' => $data['confirmed'] ?? null,
            'confirmation_name' => $data['confirmation_name'] ?? null
        ]);
        return ['success' => true, 'data' => $job];
    }
}
