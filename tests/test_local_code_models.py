"A code model on a server of your own runs as a local one, and completion fills in the middle where the model can."
from types import SimpleNamespace

from ramabana.agent import Completer
from ramabana.core import DFLT_TURN, ModelSpec, is_local, profile_for, register_model, resolve, unregister_model
from ramabana.models import claude_aliases
from ramabana.runtime import Backend


def server(url): return ModelSpec('mine', 'remote', 'mine', 131_072, opts={'base_url': url})


def test_a_server_on_this_machine_is_local_and_one_elsewhere_is_hosted():
    for url in ('http://127.0.0.1:8080/v1', 'http://localhost:1234/v1', 'http://[::1]:9379/v1'): assert server(url).local, url
    for url in ('http://192.168.1.9:8080/v1', 'https://api.example.com/v1'): assert not server(url).local, url
    assert not ModelSpec('gpt', 'remote', 'openai/gpt-5.4').local


def test_a_config_toml_server_on_this_machine_gets_the_local_route_and_the_small_profile():
    register_model('inkling', 'inkling', 'remote', 131_072, 'test', base_url='http://127.0.0.1:8080/v1')
    try: assert is_local('inkling') and profile_for(resolve('inkling')) == 'small'
    finally: unregister_model('inkling')
    assert not is_local('openai/gpt-5.4')


def test_the_tier_aliases_and_the_default_turn_are_the_newest_claude():
    assert claude_aliases() | {'turn': DFLT_TURN} == {'opus': 'claude-opus-5-6', 'sonnet': 'claude-sonnet-5-6', 'fable': 'claude-fable-5-2',
                                                     'haiku': 'claude-haiku-5-5', 'turn': 'claude-opus-5-6'}


def test_muse_glimmer_is_a_built_in_mlx_model():
    s = resolve('glimmer-30b')
    assert (s.runtime, s.model_id, s.ctx) == ('mlx', 'lmstudio-community/Muse-Glimmer-1.5-30B-MLX-4bit', 131_072)


class FimChat:
    def __init__(self, fim=True): self.fims, self.ok = [], fim
    def fim(self, prefix, suffix, max_tokens):
        self.fims.append((prefix, suffix))
        if not self.ok: raise NotImplementedError('no fill-in-the-middle tokens')
        return 'a, b'


class Engine(Backend):
    def __init__(self, chat): super().__init__(ModelSpec('coder', 'llama', 'coder', 32_768)); self._chat, self.asked = chat, []
    def _start(self): return self._chat
    def oneshot(self, prompt, sp='', max_tokens=None, **kw): self.asked.append(prompt); return 'x, y'


def completer(chat):
    b = Engine(chat)
    agent = SimpleNamespace(_be_or_none=lambda job: b, host=SimpleNamespace(list_vars=lambda: ''), memory_context=lambda *a, **k: '')
    return Completer(agent), b


def test_completion_fills_in_the_middle_where_the_model_can_and_asks_the_chat_where_it_cannot():
    c, b = completer(FimChat())
    assert c.complete('def f(', 6) == 'a, b' and b._chat.fims == [('def f(', '')] and not b.asked
    c, b = completer(FimChat(fim=False))
    assert c.complete('def f(', 6) == 'x, y' and c.complete('def g(', 6) == 'x, y'
    assert len(b._chat.fims) == 1 and b.fim_off == 'no fill-in-the-middle tokens', 'a model without it is asked once'
    c, b = completer(object())
    assert c.complete('def f(', 6) == 'x, y', 'a chat with no `fim` goes straight to the prompt'
