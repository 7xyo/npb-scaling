import csv
import statistics as stats
import subprocess
from pathlib import Path
from release.smoke import _verify_cg

root = Path('measurements').resolve()
root.mkdir()
for cls, mode in [('A', 'strong'), ('W', 'weak')]:
    samples = {}
    layouts = set()
    for block, version in enumerate(['baseline', 'tuned', 'tuned', 'baseline']):
        dest = root / f'{cls}-{block}-{version}'
        dest.mkdir()
        exe = Path(version, 'npb-scaling-windows-x86_64.exe').resolve()
        subprocess.run([exe, 'cg', cls, '--mode', mode, '--cores', '1,2', '--research', '--repetitions', '5'], cwd=dest, check=True)
        raw, = dest.rglob('raw.csv')
        with raw.open(newline='') as stream:
            rows = list(csv.DictReader(stream))
        for rep in range(1, 6):
            pair = sorted((r for r in rows if int(r['Repetition']) == rep), key=lambda r: r['Threads'])
            if [r['Threads'] for r in pair] != ['1', '2']:
                raise ValueError(pair)
            _verify_cg(raw.parent, pair, mode)
            layouts.add(tuple((r['Size'], r['Matrix_nonzeros'], r['Worker_CPUs']) for r in pair))
            for r in pair:
                if r['Verification'] not in ('SUCCESSFUL', 'REFERENCE_MATCH'):
                    raise ValueError(r)
                samples.setdefault((version, r['Threads']), []).append(float(r['Time_sec']) * 1000)
    if len(layouts) != 1:
        raise ValueError(layouts)
    for key, times in samples.items():
        print('RESULT', cls, mode, *key, len(times), stats.mean(times), stats.median(times), 100 * stats.stdev(times) / stats.mean(times))
