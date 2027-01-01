"""Local-first routing and the family profile.

A small model on this machine takes each turn. A turn it cannot answer moves up its route, one model at a time,
unless the chat keeps to local models. The family profile gives that small model only web and memory tools.
No model loads and nothing reaches the network: each model is a scripted backend.
"""
import pytest
from urai.loop import ToolLoopMixin

import ramabana.agent as agent_mod
from ramabana.agent import ESCALATE, Agent, stuck
from ramabana.core import FAMILY_TOOLS, ModelSpec, next_up, register_model, route_of, unregister_model
from ramabana.testing import SPEC, FakeBackend, FullHost, MemHost
from ramabana.tools import family_tool

GPU = 'http://hc-gpu:8080/v1'
EMAIL = 'ada@example.com'


class Garbled(FakeBackend):
    "A local model whose every tool call arrives unreadable: urai asks it once to send the call again, then gives up."
    def _send(self, msg, **kw):
        self.sent.append(msg)
        loop = type('Loop', (ToolLoopMixin,), {'hist': []})()
        bad = lambda: {'role': 'assistant', 'content': '', 'lost': 'arguments were not valid JSON',
                       'tool_calls': [{'id': '1', 'function': {'name': 'web_search', 'arguments': '{"query'}, 'unread': True}]}
        assert loop._fix_step(bad()), 'the first bad call is sent back to the model'
        loop._fix_step(bad())   # the second raises urai's ToolCallError


@pytest.fixture
def models():
    "Three models: `lo` and `mid` on local OpenAI-compatible servers, `hi` a hosted Gemini."
    register_model('lo', 'qwen3.5-9b', 'remote', base_url=GPU)
    register_model('mid', 'qwen4-35b-a3b', 'remote', base_url='http://100.101.2.3:8080/v1')
    register_model('hi', 'gemini/gemini-3.5-flash', 'remote')
    yield
    for n in ('lo', 'mid', 'hi'): unregister_model(n)


def routed(monkeypatch, scripts, **kw):
    "An agent on the route `lo` -> `mid` -> `hi` whose models play `scripts`: `{name: backend class or replies}`. Returns the agent and its backends by name."
    made = {}
    def mk(spec, **bkw):
        s = scripts[spec.name]
        made[spec.name] = s(spec, **bkw) if isinstance(s, type) else FakeBackend(spec, replies=s, **bkw)
        return made[spec.name]
    monkeypatch.setattr(agent_mod, 'make_backend', mk)
    a = Agent(MemHost({'/proj/a.py': ''}), extensions=False, global_skills=False, profile='family',
              route={'local': 'lo', 'up': ['mid', 'hi']}, **kw)
    a._beat = None
    return a, made


def test_the_family_profile_offers_only_web_memory_and_marked_app_tools():
    a = Agent(FullHost(), extensions=False, global_skills=False, profile='family')
    a.routing.spec = lambda job='turn', fallback=True: ModelSpec('lo', 'remote', 'qwen', 32_768, opts={'base_url': GPU})
    names = {t.__name__ for t in a.tools}
    assert {'web_search', 'read_url', 'memory_search', 'remember'} <= names <= set(FAMILY_TOOLS), names
    assert not names & {'run_shell', 'run_python', 'create_file', 'replace_text', 'git_commit', 'delegate_async'}
    @family_tool
    def remind(text: str): "Remind the family of `text`."
    def shout(text: str): "Not for families."
    a.add_tool(remind); a.add_tool(shout)
    names = {t.__name__ for t in a.tools}
    assert 'remind' in names and 'shout' not in names
    assert 'family' in a.system_prompt() and 'coding agent' not in a.system_prompt()
    small = Agent(FullHost(), extensions=False, global_skills=False, profile='small')
    small.routing.spec = a.routing.spec
    assert 'web_search' not in {t.__name__ for t in small.tools}, 'the small profile is unchanged'


def test_a_local_openai_compatible_server_counts_as_local(tmp_path, monkeypatch):
    from ramabana.guard import OutgoingRefused, outgoing
    at = lambda url, name='m': ModelSpec(name, 'remote', 'qwen', 32_768, opts={'base_url': url})
    for url in (GPU, 'http://localhost:11434/v1', 'http://127.0.0.1:8080/v1', 'http://100.101.2.3:8080/v1',
                'http://192.168.1.20:8080/v1', 'http://hc-gpu.tail1234.ts.net/v1', 'http://[fd7a:115c:a1e0::5]:8080/v1'):
        assert at(url).local, url
    for url in ('https://api.openai.com/v1', 'https://r.openai.azure.com', 'https://8.8.8.8/v1'):
        assert not at(url).local, url
    assert not ModelSpec('m', 'remote', 'openai/gpt-5.4').local
    assert EMAIL in outgoing(f'mail {EMAIL}', at(GPU), mode='refuse'), 'the hosted-model policy does not apply'
    with pytest.raises(OutgoingRefused): outgoing(f'mail {EMAIL}', at('https://api.example.com/v1'), mode='refuse')
    cfg = tmp_path/'config.toml'
    cfg.write_text('[model."lan"]\nlocal = false\n[model."vpn"]\nlocal = true\n')
    monkeypatch.setenv('RAMABANA_CONFIG', str(cfg))
    assert not at(GPU, 'lan').local and at('https://gpu.example.com/v1', 'vpn').local, 'config.toml decides both ways'


def test_next_up_climbs_one_step_and_keeps_a_local_chat_local(models):
    r = route_of({'local': 'lo', 'up': ['mid', 'hi']})
    assert next_up(r, 'lo') == ('mid', '') and next_up(r, 'mid') == ('hi', '') and next_up(r, 'hi') == ('', '')
    assert next_up(r, 'other') == ('', '') and next_up(route_of(), 'lo') == ('', '')
    home = route_of({'local': 'lo', 'up': ['hi', 'mid']}, locality='local')
    assert next_up(home, 'lo') == ('mid', ''), 'a hosted step is skipped'
    up, why = next_up(route_of(r, locality='local'), 'mid')
    assert up == '' and 'hi' in why, 'the last local step says why it stays'
    with pytest.raises(ValueError): route_of(locality='cloud')


def test_stuck_names_each_failure_ramabana_can_see():
    be = FakeBackend(SPEC)
    assert stuck(be, 'Paris is the capital.') == ''
    assert stuck(be, '') and stuck(be, '(no reply)') and stuck(be, f'{SPEC.name} returned nothing')
    assert 'bigger' in stuck(be, f' {ESCALATE}\n') and 'step' in stuck(be, 'I looked at', spent=True)
    be.turn_error = 'ToolCallError: lost'
    assert 'failed' in stuck(be, 'anything')


def test_two_bad_tool_calls_move_the_turn_up_and_the_next_turn_starts_local(models, monkeypatch):
    a, made = routed(monkeypatch, {'lo': Garbled, 'mid': ['Paris.'], 'hi': []})
    out = a.ask('What is the capital of France?')
    assert out.endswith('Paris.') and 'moved up to mid' in out, out
    assert 'hi' not in made, 'one step at a time'
    assert made['mid'].hist_ == [{'role': 'user', 'content': 'What is the capital of France?'}, {'role': 'assistant', 'content': 'Paris.'}], 'the failed try is not carried up'
    made['lo'].__class__ = FakeBackend; made['lo'].replies = ['About 68 million.']
    assert a.ask('And its population?') == 'About 68 million.'
    assert a.spec_or_none().name == 'lo' and 'Paris.' in str(made['lo'].hist_), 'the next turn starts local with the whole conversation'


def test_an_empty_reply_and_an_escalate_reply_climb_in_a_stream(models, monkeypatch):
    a, made = routed(monkeypatch, {'lo': [''], 'mid': [ESCALATE], 'hi': ['Use the 7:40 train.']})
    assert ESCALATE in a.system_prompt(), 'a model with a step above it may ask to move up'
    out = ''.join(a.stream('How do I get to the city by 8?'))
    assert ESCALATE not in out and out.rstrip().endswith('Use the 7:40 train.'), out
    assert 'moved up to mid' in out and 'moved up to hi' in out


def test_a_local_only_chat_never_moves_to_a_hosted_model(models, monkeypatch):
    a, made = routed(monkeypatch, {'lo': Garbled, 'mid': [''], 'hi': ['never']}, locality='local')
    out = a.ask('What is the capital of France?')
    assert 'hi' not in made and 'keeps to local models' in out and 'never' not in out, out
    assert a.spec_or_none().name == 'mid' and ESCALATE not in a.system_prompt(), 'the last local step is not told it can move up'
