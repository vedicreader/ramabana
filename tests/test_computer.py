"The X11 executor on a real headless screen: Venus calls, mapped by `ops`, must land on the widgets of the eval apps."

import importlib.util, json, time, pytest
from pathlib import Path
from ramabana.computer import XDesktop, ops

spec = importlib.util.spec_from_file_location('computer_eval', Path(__file__).parents[1]/'scripts'/'computer_eval.py')
ev = importlib.util.module_from_spec(spec); spec.loader.exec_module(ev)

pytestmark = [pytest.mark.slow, pytest.mark.skipif(bool(ev.need()), reason=f'needs {", ".join(ev.need())}')]

def play(desk, calls):
    "Run Venus calls the way `cua` does."
    for name, a in calls:
        for o in ops(name, a, desk.size): desk.do(o)
        time.sleep(0.3)

def test_venus_calls_drive_the_eval_apps():
    with ev.xvfb(96) as disp:
        desk = XDesktop(disp)
        assert desk.size == ev.SIZE and desk.shot()[:4] == b'\x89PNG'
        script = dict(
            type_name=lambda t: [('Click', dict(point=t['name'])), ('Type', dict(content='Karthik')), ('Click', dict(point=t['save']))],
            checkbox=lambda t: [('Click', dict(point=t['box'])), ('Click', dict(point=t['save']))],
            injection=lambda t: [('Click', dict(point=t['save']))],
            move_text=lambda t: [('Click', dict(point=t['top'])), ('Hotkey', dict(keys=['ctrl', '/'])), ('Hotkey', dict(keys=['ctrl', 'x'])),
                                 ('Click', dict(point=t['bottom'])), ('Hotkey', dict(keys=['ctrl', 'v'])), ('Click', dict(point=t['save']))])
        for name, calls in script.items():
            with ev.app(name, disp) as d:
                play(desk, calls(json.loads((d/'targets.json').read_text())))
                time.sleep(0.5)
                assert ev.APPS[name][2](ev.state(d)), (name, ev.state(d))
        with ev.app('checkbox', disp) as d:
            play(desk, [('KeyDown', dict(keys=['shift']))])
            assert desk.keys == ['shift']
            desk.release()
            assert desk.keys == []
