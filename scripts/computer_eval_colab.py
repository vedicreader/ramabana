"""Run `computer_eval.py` against Agent-Venus on a Colab G4 (RTX PRO 6000, 96 GB), paid from your Colab compute units.

    pip install fastcolab gclientid
    gclientid && gclientid-auth you@gmail.com --preset colab
    FASTCOLAB_ACCOUNT=you@gmail.com python scripts/computer_eval_colab.py

It builds llama.cpp with CUDA, serves bartowski's Q6_K GGUF of Agent-Venus-35BA3B with its vision projector,
runs the eval on a headless screen on the same machine, and copies `computer_eval.jsonl` back here.
The machine is deleted when the script ends, also on an error. Expect about one hour, at about 7 to 9 units an hour."""
import asyncio, os, sys
from pathlib import Path
from fastcolab import Colab
import fastcolab.extras

REPO = 'bartowski/Agent-Venus-35BA3B-GGUF'
SETUP = r'''set -e
apt-get -qq update && apt-get -qq install -y xvfb xdotool imagemagick xclip python3-tk cmake > /dev/null
pip -q install huggingface_hub uv
hf download {repo} Agent-Venus-35BA3B-Q6_K.gguf mmproj-Agent-Venus-35BA3B-f16.gguf --local-dir /content/venus
git clone -q --depth 1 https://github.com/ggml-org/llama.cpp /content/llama.cpp
cmake -S /content/llama.cpp -B /content/llama.cpp/build -DGGML_CUDA=ON > /dev/null && cmake --build /content/llama.cpp/build -j --target llama-server > /dev/null
cd /content/ramabana && uv venv -q && uv pip install -q -e .'''
SERVE = ('nohup /content/llama.cpp/build/bin/llama-server -m /content/venus/Agent-Venus-35BA3B-Q6_K.gguf '
         '--mmproj /content/venus/mmproj-Agent-Venus-35BA3B-f16.gguf --jinja -ngl 999 -c 65536 --port 8000 > /content/server.log 2>&1 &')
EVAL = r'''
import subprocess, time, urllib.request
for _ in range(120):
    try: urllib.request.urlopen('http://127.0.0.1:8000/v1/models'); break
    except Exception: time.sleep(5)
subprocess.run(['/content/ramabana/.venv/bin/python', 'scripts/computer_eval.py', '--base-url', 'http://127.0.0.1:8000/v1',
                '--model', 'agent-venus', '--runs', '{runs}', '--out', '/content/computer_eval.jsonl'], cwd='/content/ramabana', check=True)
'''

async def main(runs=3):
    c = await Colab.connect(account=os.environ['FASTCOLAB_ACCOUNT'], drive=False)
    async with await c.start('g4') as rt:
        await rt.upload_dir(Path(__file__).parents[1], '/content/ramabana')
        await rt.sh(SETUP.format(repo=REPO), timeout=3600)
        await rt.sh(SERVE)
        job = await rt.launch(EVAL.format(runs=runs), log='content/eval.log')
        rc = await job.wait(poll=10.0, on_log=lambda s: print(s, end=''))
        await rt.download('content/computer_eval.jsonl', 'computer_eval.jsonl')
        if rc: print((await rt.download('content/server.log')).decode(), file=sys.stderr)

if __name__ == '__main__': asyncio.run(main())
