#!/bin/sh
set -eu

[ "$(id -u)" -eq 0 ] || { echo "Root-Rechte erforderlich." >&2; exit 1; }
component=framework-monitor-agent
probe=framework-monitor-probes
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
app_dir="/opt/$component"
config_dir="/etc/$component"
unit="/etc/systemd/system/$component.service"
probe_service="/etc/systemd/system/$probe.service"
timer="/etc/systemd/system/$probe.timer"
update=framework-monitor-update
update_service="/etc/systemd/system/$update.service"
update_timer="/etc/systemd/system/$update.timer"
trust="$config_dir/release-public.pem"
python_files="agent.py tls.py host_probes.py certificate_archive.py upgrade.py version.txt"
managed_files="$config_dir/config.json $trust $app_dir/agent.py $app_dir/tls.py $app_dir/host_probes.py $app_dir/certificate_archive.py $app_dir/upgrade.py $app_dir/version.txt $unit $probe_service $timer $update_service $update_timer"

if [ "${1:-}" = install ] || [ "${1:-}" = remove ]; then
  exec 9>/run/framework-monitor-agent-install.lock
  flock -w 15 9
fi

case "${1:-}" in
  install)
    [ "$#" -eq 2 ] || [ "$#" -eq 3 ] || { echo "Aufruf: install agent.json [bisherige-version]" >&2; exit 2; }
    if [ "$#" -eq 3 ] && [ "$(cat "$app_dir/version.txt")" != "$3" ]; then
      echo "Die lokale Version wurde bereits geändert." >&2
      exit 1
    fi
    python3 "$source_dir/agent.py" --config "$2" --validate
    if ! id "$component" >/dev/null 2>&1; then
      useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$component"
    fi
    backup=$(mktemp -d)
    was_enabled=0
    was_active=0
    timer_enabled=0
    update_enabled=0
    update_active=0
    systemctl is-enabled --quiet "$component.service" && was_enabled=1
    systemctl is-active --quiet "$component.service" && was_active=1
    systemctl is-enabled --quiet "$probe.timer" && timer_enabled=1
    systemctl is-enabled --quiet "$update.timer" && update_enabled=1
    systemctl is-active --quiet "$update.timer" && update_active=1
    for target in $managed_files; do
      [ ! -f "$target" ] || cp -p "$target" "$backup/"
    done
    rollback() {
      status=$?
      if [ "$status" -ne 0 ]; then
        systemctl disable --now "$probe.timer" "$update.timer" "$component.service" || true
        for target in $managed_files; do
          saved="$backup/$(basename "$target")"
          if [ -f "$saved" ]; then cp -p "$saved" "$target"; else rm -f -- "$target"; fi
        done
        systemctl daemon-reload || true
        if [ "$was_enabled" -eq 1 ]; then systemctl enable "$component.service" || true; fi
        if [ "$timer_enabled" -eq 1 ]; then systemctl enable "$probe.timer" || true; fi
        if [ "$update_enabled" -eq 1 ]; then systemctl enable "$update.timer" || true; fi
        if [ "$update_active" -eq 1 ]; then systemctl start "$update.timer" || true; fi
        if [ "$was_active" -eq 1 ]; then systemctl start "$component.service" || true; fi
      fi
      rm -rf -- "$backup"
    }
    trap rollback EXIT
    install -d -m 0755 "$app_dir"
    install -d -m 0750 -o root -g "$component" "$config_dir"
    install -m 0640 -o root -g "$component" "$2" "$config_dir/config.json"
    if [ ! -e "$trust" ] && [ -f "$source_dir/release-public.pem" ]; then
      install -m 0644 -o root -g root "$source_dir/release-public.pem" "$trust"
    fi
    for file in $python_files; do install -m 0644 "$source_dir/$file" "$app_dir/"; done
    for target in "$unit" "$probe_service" "$timer" "$update_service" "$update_timer"; do
      install -m 0644 "$source_dir/$(basename "$target")" "$target"
    done
    systemctl daemon-reload
    systemctl enable "$component.service" "$probe.timer"
    systemctl restart "$component.service"
    systemctl start "$probe.timer"
    if [ -f "$trust" ]; then
      systemctl enable --now "$update.timer"
      systemctl is-active --quiet "$update.timer"
    fi
    sleep 1
    systemctl is-active --quiet "$component.service"
    systemctl is-active --quiet "$probe.timer"
    ;;
  remove)
    if [ -f "$update_timer" ]; then
      systemctl disable --now "$update.timer"
      systemctl stop "$update.service"
    fi
    if [ -f "$timer" ]; then
      systemctl disable --now "$probe.timer"
      systemctl stop "$probe.service"
    fi
    if [ -f "$unit" ]; then systemctl disable --now "$component.service"; fi
    rm -f -- "$unit" "$timer" "$probe_service" "$update_service" "$update_timer"
    systemctl daemon-reload
    for file in $python_files; do rm -f -- "$app_dir/$file"; done
    rm -f -- /run/framework-monitor-probes/docker.json /run/framework-monitor-probes/cron.json /run/framework-monitor-probes/certificates.json /run/framework-monitor-probes/archive-result.json
    if [ -d /run/framework-monitor-probes ]; then rmdir /run/framework-monitor-probes || true; fi
    rm -f -- /run/framework-monitor-update/result.json
    if [ -d /run/framework-monitor-update ]; then rmdir /run/framework-monitor-update || true; fi
    if [ -d "$app_dir" ]; then rmdir "$app_dir" || true; fi
    echo "Agent entfernt. Die Konfiguration in $config_dir bleibt für eine Neuinstallation erhalten."
    ;;
  status)
    exec systemctl status --no-pager "$component.service"
    ;;
  *)
    echo "Aufruf: sudo sh framework-agent.sh agent.json | --upgrade | --remove | --status" >&2
    exit 2
    ;;
esac
