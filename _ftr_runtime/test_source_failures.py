"""Fallos de fuentes: diagnóstico seguro, conservación y recuperación sin red."""
import json
import runpy
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pytest
from _ftr_runtime import config, native_clock, oneoff, worker
from _ftr_runtime import test_source_pipeline as pipeline


@pytest.mark.parametrize('status', [401, 403, 429, 500, 503])
def test_http_error_stops_before_selectors_or_download(status):
    # Cargar el lector sin instalar/lanzar un navegador en el CI sin fuentes.
    api = types.ModuleType('playwright.sync_api')
    api.sync_playwright = Mock()
    api.TimeoutError = TimeoutError
    with patch.dict(sys.modules, {'playwright.sync_api': api}):
        scraper = runpy.run_path(str(worker.ROOT / 'scraper.py'))
    page = Mock()
    page.goto.return_value.status = status
    with pytest.raises(RuntimeError, match=f'^FTR_CNRT_HTTP_{status}$'):
        scraper['descargar_empresa'](page, 9999)
    page.locator.assert_not_called()
    page.wait_for_timeout.assert_not_called()


@pytest.mark.parametrize('newline', [b'\n', b'\r\n'])
def test_access_denied_preserves_every_fleet_and_stamp(tmp_path, newline):
    (tmp_path / 'parques').mkdir()
    (tmp_path / 'parques/linea36.csv').write_bytes(b'previous validated fleet')
    (tmp_path / 'ultima_actualizacion_parque.txt').write_text('old timestamp')
    before = {p.name: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    result = subprocess.CompletedProcess([], 1, b'private stdout',
        newline.join([b'private domain AA111AA and secret', b'RuntimeError: FTR_CNRT_HTTP_403', b'']))
    with patch.object(worker.subprocess, 'run', return_value=result) as command:
        with pytest.raises(ValueError, match='^CNRT_HTTP_403:') as error:
            worker.cnrt_snapshot(tmp_path, config.load(worker.ROOT))
    assert command.call_count == 1
    assert 'private' not in str(error.value) and 'AA111AA' not in str(error.value)
    assert before == {p.name: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}


def test_timeout_and_conversion_failure_are_identifiable(tmp_path):
    with patch.object(worker.subprocess, 'run', side_effect=subprocess.TimeoutExpired(['private'], 2700)):
        with pytest.raises(ValueError, match='plazo de descarga') as error:
            worker.cnrt_snapshot(tmp_path, config.load(worker.ROOT))
    assert 'private' not in str(error.value)
    result = subprocess.CompletedProcess([], 2, stderr=b'secret\nunknown private data')
    message = worker.cnrt_failure('actualizar_parques.py', result)
    assert 'conversión' in message and 'código 2' in message and 'secret' not in message


@pytest.mark.parametrize('code,hours', [('403', 6), ('429', 6), ('500', 1)])
def test_clock_and_scheduler_share_cooldown_without_blocking_drive(code, hours):
    settings = config.load(worker.ROOT)
    start = datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)
    state = {'cnrt': {'status': 'error', 'error': f'CNRT_HTTP_{code}: rechazo',
                      'attempt_utc': start.isoformat()}}
    before = start + timedelta(hours=hours, seconds=-1)
    assert not config.due(settings, state, 'cnrt', before)
    assert config.due(settings, state, 'drive', before)
    assert config.selected(settings, settings, state, 'cnrt', before) == ['cnrt']
    plan = native_clock.next_work(settings, state, {}, before)
    cnrt = next(x for x in plan['candidates'] if x['source'] == 'cnrt')
    assert datetime.fromisoformat(cnrt['at_utc']) == start + timedelta(hours=hours)
    assert config.due(settings, state, 'cnrt', start + timedelta(hours=hours))
    oneoff.preserve_calendar(state, 'cnrt')
    assert not config.due(settings, state, 'cnrt', before)
    assert config.retry_delay(state['cnrt']['recurrence']) == timedelta(hours=hours)
    state['cnrt'].pop('recurrence')
    # Un éxito termina el período de recuperación.
    state['cnrt'].update(status='success', served_slot=config.current_slot(settings, 'cnrt', start))
    assert not config.due(settings, state, 'cnrt', start + timedelta(hours=hours))


def test_missing_line_reports_location_without_private_values():
    fixture = pipeline.SourcePipelineTests()
    fixture.setUp()
    try:
        sheets = fixture.sheets()
        sheets[0].cells.pop((3, 2))
        old = {p.name: p.read_bytes() for p in (fixture.root / 'controlados').glob('*.csv')}
        with pytest.raises(ValueError, match='LINEA_AUSENTE: pestaña 1, celda B3') as error:
            fixture.google(sheets)
        assert 'AA111AA' not in str(error.value)
        report = json.loads((fixture.root / 'reports/resumen.json').read_text(encoding='utf-8'))
        assert report['incidencias_resumen']['errores_sin_linea'] == 1
        assert old == {p.name: p.read_bytes() for p in (fixture.root / 'controlados').glob('*.csv')}
    finally:
        fixture.tearDown()
