"""One row per person: link each person's records by ID (in term order) and summarise their history.

For every other column it keeps the most recent filled value; number columns also get the average and
the change since the previous record; yes/no columns that change over time get a count of how many
records had the less common value (for example "Terms with Hold = Yes"). Nothing is uploaded.
"""
import re
import numpy as np
import pandas as pd
from . import analyze, predict
from .nextvalue import _key
from .text import texts


def rollup(frame, id_col, time_col=None, noun='records'):
    if id_col not in frame:
        raise ValueError(f'There is no column called {id_col}.')
    df = frame.copy()
    df['__key'] = _key(df[id_col]).to_numpy()
    df = df[df['__key'].ne('')]
    if not len(df):
        raise ValueError(f'No {id_col} values to link.')
    if time_col and time_col in df:
        t = texts(df[time_col]).str.strip()
        labels = [l for l in analyze.order(t[t.ne('')].unique())[0] if l not in ('(blank)', 'Other')]
        df['__t'] = t.map({l: i for i, l in enumerate(labels)}).astype(float)
    else:
        labels, df['__t'] = [], np.arange(len(df), dtype=float)
    df = df.sort_values(['__key', '__t'], kind='stable')
    g = df.groupby('__key', sort=False)
    out = pd.DataFrame(index=pd.Index(g.size().index, name=None))
    out[id_col] = g[id_col].agg(lambda s: next((v for v in reversed(texts(s).str.strip().tolist()) if v), ''))
    out[f'{noun.capitalize()} linked'] = g.size().astype(str)
    if time_col and time_col in df:
        first = g['__t'].min(); last = g['__t'].max()
        out[f'First {time_col.lower()}'] = first.map(lambda i: labels[int(i)] if not np.isnan(i) else '')
        out[f'Latest {time_col.lower()}'] = last.map(lambda i: labels[int(i)] if not np.isnan(i) else '')
    skip = {id_col, time_col, '__key', '__t'}
    cols = [c for c in frame.columns if c not in skip]
    spec = predict.history_spec(frame, id_col, time_col, [c for c in cols if not predict.IDLIKE.search(str(c))]) if time_col and time_col in frame else \
        {'lagged': [], 'numeric': [], 'flags': {}}
    for c in cols:
        v = texts(df[c]).str.strip().replace('', np.nan)
        out[c] = v.groupby(df['__key']).last().reindex(out.index).fillna('')
        if c in spec['numeric']:
            x = pd.Series(analyze.numbers(df[c]).to_numpy(float), index=df.index)
            out[f'Average {c}'] = x.groupby(df['__key']).mean().reindex(out.index).map(lambda a: '' if np.isnan(a) else f'{a:.3g}')
            filled = x.dropna()
            last2 = filled.groupby(df.loc[filled.index, '__key']).tail(2)
            keys = df.loc[last2.index, '__key']
            pair = last2.groupby(keys).agg(['first', 'last', 'count'])
            change = (pair['last'] - pair['first']).where(pair['count'] == 2)
            out[f'{c} change (latest vs previous)'] = change.reindex(out.index).map(lambda a: '' if pd.isna(a) else f'{a:+.3g}')
        elif c in spec['flags']:
            val = spec['flags'][c]
            out[f'Times {c}: {val}'] = texts(df[c]).str.strip().eq(val).groupby(df['__key']).sum().reindex(out.index).astype(int).astype(str)
    out = out.reset_index(drop=True)
    out.attrs['workbench_numeric_columns'] = [c for c in out.columns if c.startswith(('Average ', 'Times ')) or c.endswith(('linked', '(latest vs previous)'))]
    return out
