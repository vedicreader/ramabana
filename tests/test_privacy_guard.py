"""Personal data stays home: web queries are checked, and numbered masks come back at home.

No network. The web backend is a stand-in fossick that keeps what it was asked. The hosted model is a `FakeBackend` whose turn calls the agent's own tools.
"""
import inspect, json

import pytest
from shalya.host import LocalHost
from shalya.tools import web_tools

from ramabana.guard import OutgoingRefused, guard_web, mask_at_home, query
from ramabana.testing import fake_agent

EMAIL = 'sam@example.com'
REDACT = lambda: ('redact', False)
new_shalya = pytest.mark.skipif('web_guard' not in inspect.signature(LocalHost).parameters, reason='this shalya has no web_guard')


class _Fossick:
    "A web backend that answers every search and page, and keeps each query and URL it was asked."
    def __init__(self): self.asked = []
    def search(self, q, n=20): self.asked.append(q); return [dict(title='A page', href='https://good.org/a')]
    def fetch(self, url, **kw): self.asked.append(url); raise RuntimeError('no page here')


def test_query_reads_a_url_as_a_server_would():
    assert query('https://en.wikipedia.org/wiki/Ada_Lovelace') == 'https://en.wikipedia.org/wiki/Ada_Lovelace'
    for bad in (f'who is {EMAIL}', 'https://good.org/u/sam%40example.com', 'https://good.org/?to=sam%2540example.com', 'https://x.org/?q=call+0412+345+678'):
        with pytest.raises(OutgoingRefused, match='personal data'): query(bad)


@new_shalya
def test_a_web_query_or_url_with_personal_data_never_reaches_the_web(tmp_path):
    host, web = LocalHost([str(tmp_path)], index=False), _Fossick()
    host._fossick = lambda: web
    guard_web(host, policy=REDACT)
    tools = {t.__name__: t for t in web_tools(host)}
    said = [tools['web_search'](f'email {EMAIL}'), tools['read_url']('https://good.org/u/sam%40example.com')]
    assert all(s.startswith('ERROR: ') and 'personal data' in s and EMAIL not in s for s in said), said
    assert web.asked == []
    assert 'A page' in tools['web_search']('weather melbourne') and web.asked == ['weather melbourne']


@new_shalya
def test_the_pii_policy_switches_the_web_guard(tmp_path):
    mode = ['off']
    host, web = LocalHost([str(tmp_path)], index=False), _Fossick()
    host._fossick = lambda: web
    guard_web(host, policy=lambda: (mode[0], False))
    host.web_search(f'email {EMAIL}')
    mode[0] = 'refuse'
    with pytest.raises(Exception, match='personal data'): host.web_search(f'email {EMAIL}')
    assert web.asked == [f'email {EMAIL}']
    assert guard_web(LocalHost([str(tmp_path)], index=False)).web_guard is None, 'a host with no vault has no --pii policy'


def _hosted(tmp_path, reply, stream=None):
    "An agent on a hosted model whose turn reads a file through the shell, writes a note, then answers `reply`."
    (tmp_path/'people.txt').write_text(f'Sam: {EMAIL}\n')
    host, web = LocalHost([str(tmp_path)], index=False, model_local=lambda: (False, 'openai/gpt-5.6')), _Fossick()
    host._fossick = lambda: web
    a, be = fake_agent(host=host, cfg=tmp_path/'cfg')
    mask_at_home(a, policy=REDACT)
    tools, seen = {t.__name__: t for t in a.tools} | {t.__name__: a._record(t) for t in web_tools(host)}, []   # web tools through the agent's own wrapper
    def turn(msg, **kw):
        seen.append(tools['run_shell']('cat people.txt'))
        tools['create_file'](str(tmp_path/'note.md'), 'To: [EMAIL_1]\n')
        seen.append(tools['web_search']('[EMAIL_1] profile'))
        return reply
    be._send = turn
    if stream: be._stream = lambda msg, **kw: (turn(msg), *stream)[1:]
    return a, seen, web


def test_a_hosted_turn_sends_labels_and_the_user_sees_the_real_values(tmp_path):
    a, seen, _ = _hosted(tmp_path, 'Saved a note for [EMAIL_1].')
    reply = a.ask('save a note for Sam')
    assert '[EMAIL_1]' in seen[0] and EMAIL not in seen[0], seen
    assert (tmp_path/'note.md').read_text() == f'To: {EMAIL}\n', 'a local write gets the real value'
    assert reply.startswith(f'Saved a note for {EMAIL}.') and a.history[-1]['reply'] == reply
    log = a.history_path.read_text()
    assert EMAIL in json.loads(log.splitlines()[-1])['reply']
    kept = '\n'.join(p.read_text(errors='ignore') for p in (tmp_path/'cfg').rglob('*') if p.is_file())
    assert not any(f in kept for f in a.masks.seen), 'the map is never written'


def test_a_streamed_reply_puts_back_a_label_cut_in_two(tmp_path):
    a, _, _ = _hosted(tmp_path, '', stream=['Saved a note for [EMA', 'IL_1], and [see ', 'this](x).'])
    out = ''.join(a.stream('save a note for Sam'))
    assert out.startswith(f'Saved a note for {EMAIL}, and [see this](x).'), out
    assert a.history[-1]['reply'] == out


def test_a_web_tool_keeps_the_label(tmp_path):
    a, _, web = _hosted(tmp_path, 'done')
    a.ask('look Sam up')
    assert all(EMAIL not in q for q in web.asked) and any('[EMAIL_1]' in q for q in web.asked), web.asked


def test_outgoing_numbers_its_labels_with_the_session_masks():
    from ramabana.core import ModelSpec
    from ramabana.guard import Masks, outgoing
    m, hosted = Masks(), ModelSpec('hosted', 'remote', 'openai/gpt-5.6')
    sent = outgoing(f'mail {EMAIL} and jo@example.org, then {EMAIL}', hosted, mode='redact', masks=m)
    assert sent == 'mail [EMAIL_1] and [EMAIL_2], then [EMAIL_1]' and m.unmask(sent).count(EMAIL) == 2
