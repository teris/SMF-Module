<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli' && (realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__ || (get_included_files()[0] ?? null) === __FILE__)) {
    http_response_code(404);
    exit;
}

require_once dirname(__DIR__) . '/ModuleBase.php';
require_once dirname(__DIR__, 2) . '/core/FrameworkServices.php';

final class EndpointsModule extends ModuleBase
{
    public function getContent(): string
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        return $this->render('main', ['catalog' => FrameworkServices::endpointTester()::catalog()]);
    }

    public function getStats(): array
    {
        $catalog = FrameworkServices::endpointTester()::catalog();
        return ['total_endpoints' => array_sum(array_map('count', $catalog)), 'active_modules' => count($catalog)];
    }

    public function handleAjaxRequest($action, $data): array
    {
        ResourceAccess::requireLegacyModule($this->module_key);
        HttpSecurity::requireCsrf();
        $tester = FrameworkServices::endpointTester();

        if ($action === 'get_translations') {
            return $this->success($this->tMultiple(['response_copied', 'copy_failed', 'testing', 'invalid_json']));
        }
        if ($action === 'get_stats') {
            return $this->success($this->getStats());
        }
        if ($action !== 'proxy_endpoint') return $this->error('Unbekannte Aktion des Endpoint-Testers.');

        $module = $data['target_module'] ?? null;
        $target = $data['target_action'] ?? null;
        $raw = $data['parameters'] ?? '{}';
        if (!is_string($module) || !is_string($target) || !is_string($raw) || strlen($raw) > 16000) {
            return $this->error('Zielmodul, Zielaktion und JSON-Parameter angeben.');
        }
        try {
            $parameters = json_decode($raw, false, 16, JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            return $this->error('Ungültige JSON-Parameter.');
        }
        if (!$parameters instanceof stdClass) return $this->error('Parameter müssen ein JSON-Objekt sein.');
        session_write_close();
        return $tester->run($module, $target, (array) $parameters, ($data['confirmed'] ?? null) === '1');
    }
}
