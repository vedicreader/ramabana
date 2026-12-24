"Before a turn on a local model, a cheap model picks the files to read, and they arrive with the prompt."
import pytest

from ramabana.testing import MemHost, fake_agent

FILES = {'/proj/parser.py': 'def parse(s): return s.split(",")\n', '/proj/cli.py': 'import parser\n', '/proj/README.md': '# demo\n'}
ASK = 'the parser splits on commas but quoted fields with commas inside break it, so please fix parse to honour quotes'


@pytest.fixture
def scouted(monkeypatch):
    monkeypatch.delenv('RAMABANA_SCOUT', raising=False)
    a, be = fake_agent(MemHost(FILES), replies=['fixed'])
    asked = []
    be._oneshot = lambda prompt, sp, max_tokens: asked.append(prompt) or '`parser.py`\nnot-a-file.py\ncli.py'
    return a, be, asked


def test_the_picked_files_reach_the_turn_and_a_name_off_the_list_does_not(scouted):
    a, be, asked = scouted
    a.ask(ASK)
    sent = str(be.sent[0])
    assert '<file path="parser.py">\ndef parse(s)' in sent and '<file path="cli.py">' in sent and 'not-a-file' not in sent
    assert 'parser.py' in asked[0] and 'README.md' in asked[0], 'the scout sees the code index hits and the open folders'


def test_a_short_ask_or_a_scout_set_off_reads_nothing(scouted, monkeypatch):
    a, be, asked = scouted
    assert a.scout('fix parse') == '' and not asked
    monkeypatch.setenv('RAMABANA_SCOUT', 'off')
    assert a.scout(ASK) == '' and not asked


def test_the_scout_keeps_to_a_tenth_of_the_window(scouted):
    a, be, _ = scouted
    big = {'/proj/parser.py': 'x = 1\n' * 5000}
    a.host.files.update(big)
    assert len(a.scout(ASK)) < 1000, 'a 1k-token window gets about 400 characters of files'
