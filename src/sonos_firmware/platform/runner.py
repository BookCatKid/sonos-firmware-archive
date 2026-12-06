"""Plan locally; execute source adapters in an ephemeral CI worker."""
from __future__ import annotations

import json
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .model import Context
from .registry import providers
from .providers import validate_options
from ..storage import atomic_json
from ..deadline import winding_down


def state_path(root, target):
    return root / 'data/platform/targets' / (target.name + '.json')


def is_due(root, target, now=None):
    if target.manual:
        return False
    path = state_path(root, target)
    if not path.exists():
        return True
    value = json.loads(path.read_text())
    next_due = value.get('next_due')
    if not next_due:
        return True
    due = datetime.fromisoformat(next_due)
    if value.get('status') != 'ok' and (finished := value.get('finished_at')):
        due = max(due, datetime.fromisoformat(finished) + timedelta(hours=target.retry_hours))
    return due <= (now or datetime.now(timezone.utc))


def plan(target, root, repository, options=None, provider_map=None):
    settings = {**target.options, **(options or {})}
    validate_options(target.provider, settings)
    context = Context(root, Path('$RUNNER_TEMP') / target.name, repository, target, True,
                      settings,
                      Path('$RUNNER_TEMP') / 'sonos-discovery-metadata' / target.name)
    implementation = (provider_map or providers()).get(target.provider)
    if implementation is None:
        raise ValueError(f'unknown provider: {target.provider}')
    return {'schema_version': 1, 'target': target.name, 'provider': target.provider,
            'status': 'planned', 'executed': False, 'capabilities': list(target.capabilities),
            'metadata': list(target.metadata), 'steps': [asdict(step) for step in implementation(context)]}


def missing_capabilities(target, options):
    missing = []
    for capability in target.capabilities:
        if capability == 'goopdl' and importlib.util.find_spec('goopdl') is None:
            missing.append(capability)
        if capability in {'java', 'apkeep'} and not shutil.which(options.get(capability, capability)):
            missing.append(capability)
    return missing


def redact(text, environment):
    values = []
    for name, value in environment.items():
        if any(token in name.upper() for token in ('TOKEN', 'PASSWORD', 'PRIVATE_KEY', 'SECRET')) and len(value) >= 8:
            values.extend([value, *(line for line in value.splitlines() if len(line) >= 8)])
    for value in sorted(set(values), key=len, reverse=True):
        text = text.replace(value, '[REDACTED]')
    return text


def run(target, root, repository, *, environment=None, options=None, provider_map=None,
        execute=None, report_path=None):
    environment = dict(os.environ if environment is None else environment)
    if environment.get('GITHUB_ACTIONS') != 'true':
        raise ValueError('artifact acquisition runs in CI; use --plan for local target development')
    options = {**target.options, **(options or {})}
    validate_options(target.provider, options)
    started = datetime.now(timezone.utc)
    report = {'schema_version': 1, 'target': target.name, 'provider': target.provider,
              'status': 'ok', 'executed': True, 'started_at': started.isoformat(),
              'steps': [], 'errors': [], 'pending': []}

    def checkpoint():
        finished = datetime.now(timezone.utc)
        if report['status'] == 'ok' and report['pending']:
            report['status'] = 'partial'
        report['finished_at'] = finished.isoformat()
        interval = target.interval_hours if report['status'] == 'ok' else target.retry_hours
        report['next_due'] = (finished + timedelta(hours=interval)).isoformat()
        atomic_json(state_path(root, target), report)
        if report_path:
            atomic_json(report_path, report)

    try:
        missing = missing_capabilities(target, options)
        if missing:
            report.update(status='blocked', executed=False, pending=missing)
            raise RuntimeError(f'{target.name}: missing required capabilities: {", ".join(missing)}')
        implementation = (provider_map or providers()).get(target.provider)
        if implementation is None:
            raise ValueError(f'unknown provider: {target.provider}')
        parent = environment.get('RUNNER_TEMP')
        with tempfile.TemporaryDirectory(prefix=f'sonos-{target.name}-', dir=parent) as temporary:
            work = Path(temporary)
            child_env = {**environment, 'TMPDIR': str(work), 'TMP': str(work), 'TEMP': str(work)}
            observations = Path(parent) / 'sonos-discovery-metadata' / target.name if parent else work / 'observations'
            context = Context(root, work, repository, target, True, options, observations)
            for step in implementation(context):
                record = {'name': step.name, 'status': 'skipped'}
                label = redact(f'[{target.name}] {step.name}', environment)
                if winding_down():
                    report['steps'].append(record)
                    report['pending'].append({'step': step.name, 'reason': 'four-hour soft wind-down requested'})
                    print(f'{label}: deferred at soft wind-down', file=sys.stderr, flush=True)
                    continue
                print(f'{label}: starting', file=sys.stderr, flush=True)
                try:
                    if execute:
                        code, output = execute(step, context, child_env)
                        output_tail = redact(output, environment)[-4000:]
                        if output_tail:
                            print(output_tail, file=sys.stderr, flush=True)
                    else:
                        # Stream the worker's redacted output into its own failing
                        # Actions step rather than holding it in a temporary file.
                        output_tail = ''
                        with subprocess.Popen(step.command, cwd=root, env=child_env,
                                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                              text=True, errors='replace', bufsize=1) as process:
                            for line in process.stdout:
                                safe = redact(line, environment)
                                print(safe, end='', flush=True)
                                output_tail = (output_tail + safe)[-4000:]
                            code = process.wait()
                    record.update(exit_code=code, output_tail=output_tail)
                    if code:
                        raise subprocess.CalledProcessError(code, step.command)
                    if step.report:
                        path = Path(step.report)
                        if not path.is_file():
                            raise RuntimeError(f'{step.name}: worker did not produce its required source report')
                        native = json.loads(path.read_text())
                        if not isinstance(native, dict):
                            raise ValueError(f'{step.name}: source report must be a JSON object')
                        record['source_status'] = native.get('status')
                        if native.get('status') in {'partial', 'incomplete', 'unavailable'}:
                            record['status'] = 'partial'
                            report['pending'].append({'step': step.name, 'reason': 'source reports incomplete work'})
                        elif native.get('status') in {'failed', 'error', 'blocked'}:
                            raise RuntimeError(f'{step.name}: source report has status {native["status"]} ({path})')
                    if record['status'] == 'skipped':
                        record['status'] = 'ok'
                except Exception as error:
                    record.update(status='failed', failure_kind='exception',
                                  error=redact(str(error), environment))
                    report['errors'].append({'step': step.name, 'kind': 'exception', 'error': record['error']})
                    report['steps'].append(record)
                    report['status'] = 'failed'
                    print(f'{label}: {record["error"]}', file=sys.stderr, flush=True)
                    raise
                report['steps'].append(record)
                print(f'{label}: {record["status"]}', file=sys.stderr, flush=True)
    except Exception:
        if report['status'] == 'ok':
            report['status'] = 'failed'
        raise
    finally:
        checkpoint()
    return report
