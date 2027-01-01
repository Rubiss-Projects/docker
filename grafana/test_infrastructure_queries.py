"""Exercise actual provisioned alert queries for absent telemetry and NAS states."""
import argparse
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    rules = {}
    for name in ['linux-alert-rules.yaml', 'nas-alert-rules.yaml', 'docker-alert-rules.yaml']:
        data = yaml.safe_load((ROOT / 'grafana/provisioning/alerting' / name).read_text())
        rules.update({rule['uid']: rule['data'][0]['model']['expr']
                      for group in data['groups'] for rule in group['rules']})

    def case(name, uid, series, expected, eval_time='2m'):
        return {'name': name, 'interval': '1m',
                'input_series': [{'series': labels, 'values': value if isinstance(value, str) else f'{value}+0x3'}
                                 for labels, value in series],
                'promql_expr_test': [{'expr': rules[uid], 'eval_time': eval_time,
                                     'exp_samples': [{'labels': labels, 'value': value}
                                                     for labels, value in expected]}]}

    nas_up = 'up{job="qnap-snmp",instance="qnap-nas"}'
    pool = 'storagepoolStatus{job="qnap-snmp",instance="qnap-nas",storagepoolID="1"}'
    tests = [
        case('NAS scrape removed', 'nas_telemetry_missing', [], [('{}', 1)]),
        case('NAS scrape failing', 'nas_telemetry_missing', [(nas_up, 0)], [('{}', 1)]),
        case('NAS scrape healthy', 'nas_telemetry_missing', [(nas_up, 1)], [('{}', 0)]),
        case('Unknown negative NAS state is actionable', 'nas_pool_not_ready', [(pool, -4)],
             [('{job="qnap-snmp",instance="qnap-nas",storagepoolID="1"}', 4)]),
        case('NAS Ready', 'nas_pool_not_ready', [(pool, 0)],
             [('{job="qnap-snmp",instance="qnap-nas",storagepoolID="1"}', 0)]),
        case('Routine NAS scrub is not actionable', 'nas_pool_not_ready', [(pool, 4)], []),
        case('Collection that began mid-scrub lacks the history to call it stuck', 'nas_pool_scrub_stuck',
             [(pool, 4)], []),
        case('NAS scrub that started a day ago is not stuck', 'nas_pool_scrub_stuck', [(pool, '0x1440 4x1500')],
             [('{job="qnap-snmp",instance="qnap-nas",storagepoolID="1"}', 0)], eval_time='2d5m'),
        case('NAS scrub spanning two full days is stuck', 'nas_pool_scrub_stuck', [(pool, '4x2940')],
             [('{job="qnap-snmp",instance="qnap-nas",storagepoolID="1"}', 1)], eval_time='2d5m'),
        case('No drive identities', 'nas_drive_identity_missing', [], [('{}', 0)]),
        case('Missing UPS recording series', 'ups_telemetry_missing', [], [('{}', 1)]),
        case('Invalid UPS status', 'ups_telemetry_missing', [('nut:telemetry_available', 0)], [('{}', 1)]),
        case('Healthy UPS', 'ups_telemetry_missing', [('nut:telemetry_available', 1)], [('{}', 0)]),
        case('Critical native UPS status is actionable', 'ups_critical_status',
             [('nut:critical_status{job="native-ups",instance="ben-server-ups"}', 1)],
             [('{__name__="nut:critical_status",job="native-ups",instance="ben-server-ups"}', 1)]),
        case('Normal native UPS status', 'ups_critical_status',
             [('nut:critical_status{job="native-ups",instance="ben-server-ups"}', 0)],
             [('{__name__="nut:critical_status",job="native-ups",instance="ben-server-ups"}', 0)]),
        case('Deleted native scrape job remains visible', 'linux_expected_host_missing',
             [('up{job="node-exporter-pi",instance="raspberry-pi"}', 1)],
             [('{job="node-exporter",instance="ben-server"}', 1),
              ('{job="node-exporter-pi",instance="raspberry-pi"}', 0)]),
        case('Both expected Linux scrape jobs exist', 'linux_expected_host_missing',
             [('up{job="node-exporter-pi",instance="raspberry-pi"}', 1),
              ('up{job="node-exporter",instance="ben-server"}', 1)],
             [('{job="node-exporter",instance="ben-server"}', 0),
              ('{job="node-exporter-pi",instance="raspberry-pi"}', 0)]),
        case('Uptime Kuma scrape absent', 'uptime_kuma_telemetry_missing', [], [('{}', 1)]),
        case('Uptime Kuma scrape down', 'uptime_kuma_telemetry_missing',
             [('up{job="uptime-kuma",instance="uptime-kuma:3001"}', 0)], [('{}', 1)]),
        case('Uptime Kuma scrape healthy', 'uptime_kuma_telemetry_missing',
             [('up{job="uptime-kuma",instance="uptime-kuma:3001"}', 1)], [('{}', 0)]),
        case('cAdvisor scrapes missing or down', 'cadvisor_telemetry_missing',
             [('up{job="cadvisor-pi",instance="raspberry-pi"}', 0)],
             [('{job="cadvisor"}', 1),
              ('{job="cadvisor-pi",instance="raspberry-pi"}', 1)]),
        case('Both cAdvisor scrapes healthy', 'cadvisor_telemetry_missing',
             [('up{job="cadvisor",instance="cadvisor:8080"}', 1),
              ('up{job="cadvisor-pi",instance="raspberry-pi"}', 1)],
             [('{job="cadvisor",instance="cadvisor:8080"}', 0),
              ('{job="cadvisor-pi",instance="raspberry-pi"}', 0)]),
        case('Disk warning evaluates root and boot mounts', 'linux_disk_warning',
             [('node_filesystem_avail_bytes{instance="ben-server",mountpoint="/"}', 15),
              ('node_filesystem_size_bytes{instance="ben-server",mountpoint="/"}', 100),
              ('node_filesystem_avail_bytes{instance="ben-server",mountpoint="/boot"}', 50),
              ('node_filesystem_size_bytes{instance="ben-server",mountpoint="/boot"}', 100),
              ('node_filesystem_avail_bytes{instance="ben-server",mountpoint="/srv/Media"}', 5),
              ('node_filesystem_size_bytes{instance="ben-server",mountpoint="/srv/Media"}', 100)],
             [('{instance="ben-server",mountpoint="/"}', 15),
              ('{instance="ben-server",mountpoint="/boot"}', 50)]),
    ]
    storage_series = [(pool, 0),
                      ('storagepoolFreeSize{job="qnap-snmp",instance="qnap-nas"}', 100),
                      ('sharedFolderCapacity{job="qnap-snmp",instance="qnap-nas",sharedFolderName="Media"}', 100)]
    tests += [
        case('Expected storage present without retired Recovery share',
             'nas_storage_metrics_missing', storage_series, []),
        case('Missing Media quota remains actionable', 'nas_storage_metrics_missing',
             storage_series[:2],
             [('{job="qnap-snmp",instance="qnap-nas",sharedFolderName="Media"}', 1)]),
        case('Missing pool free space remains actionable', 'nas_storage_metrics_missing',
             storage_series[::2], [('{job="qnap-snmp",instance="qnap-nas"}', 1)]),
    ]
    for uid in ['docker_container_memory_high', 'docker_container_memory_critical']:
        labels = '{name="plex",job="cadvisor",instance="host",id="current"}'
        usage = ('container_memory_working_set_bytes' + labels, 99)
        rss_low = ('container_memory_rss' + labels, 15)
        rss_high = ('container_memory_rss' + labels, 95)
        limit = ('container_spec_memory_limit_bytes' + labels, 100)
        limit_zero = ('container_spec_memory_limit_bytes' + labels, 0)
        pressure = 'container_pressure_memory_waiting_seconds_total' + labels
        tests += [
            case('Cache without pressure returns low RSS: ' + uid, uid,
                 [usage, rss_low, limit, (pressure, 0)], [(labels, 15)]),
            case('Cache without pressure and missing RSS returns zero: ' + uid, uid,
                 [usage, limit, (pressure, 0)], [(labels, 0)]),
            case('High anonymous RSS alerts without pressure: ' + uid, uid,
                 [usage, rss_high, limit, (pressure, 0)], [(labels, 95)]),
            case('Sustained pressure returns working set: ' + uid, uid,
                 [usage, rss_low, limit, (pressure, '0+6x3')], [(labels, 99)]),
            case('Missing PSI falls back to working set: ' + uid, uid,
                 [usage, rss_low, limit], [(labels, 99)]),
            case('Old container PSI cannot suppress replacement: ' + uid, uid,
                 [usage, rss_low, limit, (pressure.replace('current', 'old'), 0)], [(labels, 99)]),
            case('Unlimited container is excluded: ' + uid, uid,
                 [usage, rss_high, limit_zero, (pressure, 0)], []),
        ]
    return {'evaluation_interval': '1m', 'tests': tests}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--container', help='Use promtool in an existing container without changing its server')
    args = parser.parse_args()
    if args.container:
        command = ['docker', 'exec', '-i', args.container, 'promtool', 'test', 'rules', '/dev/stdin']
    else:
        image = yaml.safe_load((ROOT / 'prometheus/docker-compose.yml').read_text())['services']['prometheus']['image']
        command = ['docker', 'run', '--rm', '-i', '--network', 'none', '--entrypoint', 'promtool',
                   image, 'test', 'rules', '/dev/stdin']
    subprocess.run(command, input=yaml.safe_dump(fixture()).encode(), check=True, timeout=120)
