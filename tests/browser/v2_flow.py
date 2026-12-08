#!/usr/bin/env python3
"""Optional real-browser regression for the v0.2 M3/M4/M5/M6 UI.

Requires Playwright/Chromium (not a game runtime dependency). The script starts
its own local server with a temporary data directory.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
try:
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover
    raise SystemExit('需要 Playwright：pip install playwright && python -m playwright install chromium') from exc


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for(base, path, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + path, timeout=2) as response:
                return json.load(response)
        except Exception:
            time.sleep(.2)
    raise RuntimeError('server did not start: ' + path)


def main():
    port = free_port()
    temp = tempfile.TemporaryDirectory(prefix='fulda-v2-browser-')
    server = subprocess.Popen([sys.executable, str(ROOT / 'server.py'), '--data-dir', temp.name, '--port', str(port)],
                              cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f'http://127.0.0.1:{port}'
    try:
        wait_for(base, '/api/v2/state')
        with sync_playwright() as p:
            browser = p.chromium.launch(args=['--no-sandbox'], headless=True)
            page = browser.new_page(viewport={'width':1440, 'height':980})
            errors = []
            page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(base + '/', wait_until='domcontentloaded')
            page.wait_for_function("() => document.querySelector('#v2MapStatus')?.textContent.includes('fulda-huenfeld')", timeout=120000)
            page.wait_for_function("() => document.querySelector('#v2Loading')?.hidden === true", timeout=120000)
            page.wait_for_timeout(1000)
            assert page.locator('[data-v2-unit]').count() == 9, 'expected 9 own units'
            assert '目标' in page.inner_text('#v2Objectives'), 'objective panel missing'
            assert page.evaluate("async () => (await fetch('/legacy.html')).status") == 404, 'legacy page still served'

            # Failed import uses the dedicated validation page, keeps the revision,
            # and displays a path/reason table instead of a generic error dialog.
            revision_before_import = page.text_content('#v2Revision')
            page.click('#v2FilesBtn'); page.wait_for_selector('#v2FilesDialog[open]', timeout=15000)
            page.set_input_files('#v2ImportFile', files=[{'name':'broken.json','mimeType':'application/json','buffer':b'{not-json'}])
            page.wait_for_selector('#v2ImportErrorDialog[open]', timeout=15000)
            assert revision_before_import == page.text_content('#v2Revision'), 'failed import changed revision'
            assert page.locator('#v2ImportErrorDetail table').count() == 1, 'import failure path table missing'
            assert 'JSON 语法错误' in page.inner_text('#v2ImportErrorLead')
            page.click('#v2ImportErrorDialog [data-v2-close]')
            page.click('#v2FilesDialog [data-v2-close]')
            print('PASS failed JSON import -> dedicated rollback page, revision unchanged')

            objective_cell = page.evaluate("() => window.__FULDA_V2__.S.state.objectives[0].cell_id")
            page.locator('[data-v2-objective]').first.click(); page.wait_for_timeout(200)
            assert page.evaluate('window.__FULDA_V2__.S.target') == objective_cell, 'objective click did not set target'
            page.click('#v2EventBtn'); page.wait_for_timeout(200)
            for index, expected in ((0, 'weather'), (1, 'comms'), (2, 'road')):
                page.select_option('#v2EventTemplate', str(index)); page.wait_for_timeout(100)
                assert page.input_value('#v2EventKind') == expected, (index, expected, page.input_value('#v2EventKind'))
            page.click('#v2EventPropose'); page.wait_for_timeout(500)
            assert page.input_value('#v2EventTitle'), 'AI event proposal did not fill the form'
            assert '未注入' in page.text_content('#v2EventProposalNote'), 'event proposal note missing'
            page.click('#v2EventDialog [data-v2-close]'); page.wait_for_timeout(150)
            page.click('#v2AdjudicateBtn'); page.wait_for_timeout(150)
            page.fill('#v2AdjudicateReason', '浏览器回归裁决'); page.fill('#v2AdjudicateCase', '测试')
            page.click('#v2AdjudicateForm button[type=submit]'); page.wait_for_timeout(600)
            assert page.evaluate('window.__FULDA_V2__.S.settings.pending_adjudication.reason') == '浏览器回归裁决'
            print('PASS M1 map + M3 observation loaded')

            def click_cell(cell_id):
                point = page.evaluate("""cell_id => {
                    const v = window.__FULDA_V2__; const component = v.S.map;
                    const target = component.cells.get(cell_id); const p = component.map.project(target.center_wgs84);
                    const r = document.querySelector('#v2Map').getBoundingClientRect();
                    return [p.x + r.left, p.y + r.top];
                }""", cell_id)
                page.mouse.click(point[0], point[1])
                page.wait_for_timeout(250)

            # Recon B01 and prepare a battle against the adjacent reported contact.
            page.click('[data-v2-unit="B01"]')
            page.click('[data-v2-action="recon"]')
            page.click('#v2PreviewBtn'); page.wait_for_timeout(700)
            assert not page.is_disabled('#v2SubmitBtn'), page.text_content('#v2Preview')
            page.click('#v2SubmitBtn'); page.wait_for_timeout(1200)
            revision_after_recon = page.text_content('#v2Revision')
            page.click('[data-v2-unit="B01"]')
            page.click('[data-v2-action="prepare_battle"]')
            click_cell('c-558500-5614500')
            page.click('#v2PreviewBtn'); page.wait_for_timeout(700)
            assert not page.is_disabled('#v2SubmitBtn'), page.text_content('#v2Preview')
            page.click('#v2SubmitBtn'); page.wait_for_timeout(1400)
            assert page.locator('[data-v2-battle-select]').count() >= 1, 'battle panel did not appear'
            page.locator('[data-v2-battle-select]').first.click()
            page.wait_for_selector('[data-v2-force]', timeout=15000)
            assert page.locator('[data-v2-force]').count() >= 1, 'battle force checkbox missing'
            assert '炮兵' in page.inner_text('#v2Battles'), 'artillery role missing from battle picker'
            assert page.locator('.role-chip.disabled').count() >= 1, 'disabled aviation/engineer roles not explained'
            page.click('#v2PreviewBtn'); page.wait_for_timeout(700)
            assert not page.is_disabled('#v2SubmitBtn'), page.text_content('#v2Preview')
            page.click('#v2SubmitBtn'); page.wait_for_timeout(1600)
            battle_text = page.inner_text('#v2Battles')
            assert 'RESOLVED' in battle_text and '损失' in battle_text and '裁决' in battle_text, battle_text
            print('PASS v2 recon/prepare/submit_battle/resolved (revision ' + revision_after_recon + ')')

            # End the player's side; server runs the opposing rules AI and phase recovery.
            page.click('#v2EndSideBtn')
            page.wait_for_function("() => document.querySelector('#v2Clock')?.textContent.includes('AFTERNOON')", timeout=180000)
            assert 'AFTERNOON' in page.text_content('#v2Clock'), page.text_content('#v2Clock')
            print('PASS end_side -> opposing AI -> phase recovery')

            # Move a fresh unit to a neighbouring cell: target click and rule preview.
            page.click('[data-v2-unit="B02"]')
            page.click('[data-v2-action="move"]')
            neighbour = page.evaluate("""() => {
                const v = window.__FULDA_V2__; const component = v.S.map;
                const unit = v.S.state.units.find(u => u.id === 'B02');
                return component.cells.get(unit.cell_id).neighbors[0];
            }""")
            click_cell(neighbour)
            page.click('#v2PreviewBtn'); page.wait_for_timeout(800)
            assert not page.is_disabled('#v2SubmitBtn'), page.text_content('#v2Preview')
            page.click('#v2SubmitBtn'); page.wait_for_timeout(1400)
            print('PASS v2 move preview/submit')

            # Structured intent: target/risk/reserve are persisted and visible in session.
            page.select_option('#v2Mode', 'intent')
            page.click('#v2ApplySession')
            page.wait_for_function("() => window.__FULDA_V2__?.S.session?.mode === 'intent' && !window.__FULDA_V2__?.S.busy", timeout=60000)
            target_cell = page.evaluate("() => window.__FULDA_V2__.S.state.objectives[0].cell_id")
            page.select_option('#v2IntentTarget', target_cell)
            page.fill('#v2IntentText', '守住目标，保留 AP')
            page.select_option('#v2IntentRisk', 'low')
            page.click('#v2SaveIntent'); page.wait_for_timeout(700)
            assert page.evaluate("() => window.__FULDA_V2__.S.session.intent.target") == target_cell
            page.select_option('#v2Mode', 'manual'); page.click('#v2ApplySession')
            page.wait_for_function("() => window.__FULDA_V2__?.S.session?.mode === 'manual' && !window.__FULDA_V2__?.S.busy", timeout=60000)
            print('PASS structured intent persisted')

            # Spectator mode disables player commands and enables the AI action path.
            revision_before_mode = page.text_content('#v2Revision')
            page.select_option('#v2Mode', 'spectator')
            page.click('#v2ApplySession')
            page.wait_for_function("() => window.__FULDA_V2__?.S.session?.mode === 'spectator' && !window.__FULDA_V2__?.S.busy", timeout=60000)
            page.wait_for_timeout(300)
            assert page.is_disabled('[data-v2-action="move"]'), 'spectator still allows player actions'
            assert not page.is_disabled('#v2AiTurnBtn'), 'spectator AI turn disabled'
            page.click('#v2GlobalBtn'); page.wait_for_timeout(1200)
            assert page.evaluate('window.__FULDA_V2__.S.state.observer_side') == 'global', 'global observer state missing'
            assert page.evaluate('new Set(window.__FULDA_V2__.S.state.units.map(u => u.side)).size') == 2, 'global observer did not expose both sides'
            assert page.evaluate('window.__FULDA_V2__.S.state.objectives.length') > 0, 'global objectives missing'
            assert page.evaluate('window.__FULDA_V2__.S.state.depots.length') >= 2, 'global depots missing'
            assert '补给站' in page.inner_text('#v2Objectives') and 'NATO' in page.inner_text('#v2Objectives'), 'global objective/depot panel missing'
            assert page.evaluate('window.__FULDA_V2__.S.battles.length > 0 && window.__FULDA_V2__.S.battles.every(b => Array.isArray(b.blue_forces) && Array.isArray(b.red_forces))'), 'global battle view missing both sides'
            page.click('#v2AiTurnBtn')
            page.wait_for_function("before => document.querySelector('#v2Revision')?.textContent !== before", arg=revision_before_mode, timeout=180000)
            assert page.text_content('#v2Revision') != revision_before_mode, 'AI turn did not mutate revision'
            page.wait_for_function("() => !window.__FULDA_V2__?.S.busy", timeout=60000)
            page.select_option('#v2Mode', 'manual')
            page.click('#v2ApplySession')
            page.wait_for_function("() => window.__FULDA_V2__?.S.session?.mode === 'manual' && !window.__FULDA_V2__?.S.busy", timeout=60000)
            print('PASS spectator mode -> AI action path')

            # Replay and assessment read the same M3 history.
            page.click('#v2Nav [data-v2-nav="replay"]')
            page.wait_for_selector('#v2-replay:not([hidden])', timeout=120000)
            page.wait_for_function("() => document.querySelector('#v2ReplayMap canvas')", timeout=120000)
            assert page.is_visible('#v2-replay'), 'replay view hidden'
            assert page.is_disabled('#v2EndSideBtn') and page.is_disabled('#v2AiTurnBtn') and page.is_disabled('#v2AutoBtn') and page.is_disabled('#v2EventBtn') and page.is_disabled('#v2SubmitBtn'), 'replay is not read-only'
            assert page.query_selector('#v2ReplayMap canvas'), 'M2 replay map missing'
            assert page.text_content('#v2ReplayInfo').strip(), 'replay audit empty'
            page.click('#v2ReplayLive'); page.wait_for_timeout(800)
            page.click('#v2Nav [data-v2-nav="assessment"]')
            page.wait_for_selector('#v2-assessment:not([hidden])', timeout=120000)
            page.wait_for_function("() => document.querySelectorAll('#v2Assessment table').length >= 2", timeout=120000)
            assert page.is_visible('#v2-assessment') and page.locator('#v2Assessment table').count() >= 2
            page.click('#v2Nav [data-v2-nav="editor"]')
            try:
                page.wait_for_selector('#v2ConfirmDialog[open]', timeout=5000)
                page.click('#v2ConfirmOk')
            except Exception:
                pass
            page.wait_for_selector('#v2-editor:not([hidden])', timeout=120000)
            page.wait_for_function("() => document.querySelector('#v2ScenarioJson')?.value.length > 100", timeout=120000)
            assert page.locator('[data-edit-unit]').count() >= 18, 'editor does not expose all units'
            assert '路网' in page.inner_text('#v2EditorSummary'), 'read-only map/road summary missing'
            assert page.locator('[data-edit-depot-cell]').count() >= 2, 'depot cells not editable'
            assert page.locator('[data-edit-reinforcement-phase]').count() >= 2, 'reinforcements not editable'
            assert page.locator('[data-edit-event-title]').count() >= 3, 'event library not editable'
            assert page.locator('[data-edit-node-id]').count() == 0
            page.click('#v2EditorAddNode'); page.click('#v2EditorAddNode'); page.click('#v2EditorAddRoad'); page.wait_for_timeout(350)
            assert page.locator('[data-edit-node-id]').count() == 2 and page.locator('[data-edit-road-id]').count() == 1, 'node/road add failed'
            page.locator('[data-v2-delete-road]').first.click(); page.wait_for_timeout(200)
            assert page.locator('[data-edit-road-id]').count() == 0, 'node/road delete failed'
            page.click('#v2EditorAddRoad'); page.wait_for_timeout(200)
            assert page.locator('[data-edit-road-id]').count() == 1
            page.locator('[data-edit-node-name]').first.fill('回归节点')
            page.click('#v2EditorApplyTable'); page.wait_for_timeout(350)
            node_json = json.loads(page.input_value('#v2ScenarioJson'))
            assert node_json['tactical_nodes'][0]['name'] == '回归节点' and len(node_json['tactical_roads']) == 1
            first_unit = page.locator('[data-edit-unit-name]').first
            first_unit.fill('回归测试单位')
            page.locator('[data-edit-unit]').first.fill('2')
            page.click('#v2EditorApplyTable'); page.wait_for_timeout(400)
            edited = json.loads(page.input_value('#v2ScenarioJson'))
            assert edited['units'][0]['name'] == '回归测试单位' and edited['units'][0]['ap'] == 2
            depot_before = page.locator('[data-edit-depot-cell]').count()
            page.click('#v2EditorAddDepot'); page.wait_for_timeout(250)
            assert page.locator('[data-edit-depot-cell]').count() == depot_before + 1
            reinf_before = page.locator('[data-edit-reinforcement-phase]').count()
            page.click('#v2EditorAddReinforcement'); page.wait_for_timeout(250)
            assert page.locator('[data-edit-reinforcement-phase]').count() == reinf_before + 1
            page.click('#v2EditorAddEvent'); page.wait_for_timeout(250)
            assert page.locator('[data-edit-event-title]').count() >= 4
            page.locator('[data-edit-event-title]').first.fill('保存后事件')
            page.click('#v2EditorSaveEvents'); page.wait_for_timeout(700)
            assert page.evaluate('window.__FULDA_V2__.S.settings.event_library[0].title') == '保存后事件'
            page.click('#v2EditorAddUnit'); page.wait_for_timeout(300)
            assert page.locator('[data-edit-unit]').count() == 19, 'editor add unit failed'
            page.locator('[data-v2-delete-unit]').last.click(); page.wait_for_timeout(300)
            assert page.locator('[data-edit-unit]').count() == 18, 'editor delete unit failed'
            page.click('#v2EditorValidate'); page.wait_for_timeout(900)
            assert '校验通过' in page.text_content('#v2EditorResult'), page.text_content('#v2EditorResult')
            page.click('#v2EditorInstall'); page.wait_for_selector('#v2ConfirmDialog[open]', timeout=30000)
            page.click('#v2ConfirmOk'); page.wait_for_timeout(2500)
            installed_name = page.evaluate("() => window.__FULDA_V2__.S.state.units[0]?.name")
            assert installed_name == '回归测试单位', installed_name
            installed_scenario = page.evaluate("async () => await (await fetch('/api/v2/scenario?full=1')).json()")
            assert len(installed_scenario['tactical_nodes']) == 2 and len(installed_scenario['tactical_roads']) == 1, 'node/road install failed'
            page.click('#v2Nav [data-v2-nav="settings"]')
            page.wait_for_selector('#v2-settings:not([hidden])', timeout=120000)
            page.wait_for_timeout(300)
            settings_text = page.text_content('#v2Settings')
            assert temp.name in settings_text and page.locator('#v2SettingDifficulty').count() == 1, settings_text
            assert page.locator('a[href="/api/v2/package"]').count() == 1
            print('PASS replay / assessment / scenario validation / settings storage')

            unexpected = [e for e in errors if 'Failed to load resource' not in e and 'favicon' not in e]
            assert not unexpected, unexpected
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        temp.cleanup()


if __name__ == '__main__':
    main()
