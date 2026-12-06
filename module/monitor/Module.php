<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli' && !defined('FRAMEWORK_LOADED')) {
    http_response_code(404);
    exit;
}

require_once dirname(__DIR__) . '/ModuleBase.php';

final class MonitorModule extends ModuleBase
{
    public function getContent(): string
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        $pluginManager = ModuleLoader::getInstance();
        ob_start();
        try {
            require dirname(__DIR__, 2) . '/inc/monitor.php';
            return ob_get_contents();
        } finally {
            ob_end_clean();
        }
    }

    public function handleAjaxRequest($action, $data): array
    {
        return ['success' => false, 'error' => 'Verwende die Monitor-API.'];
    }
}
