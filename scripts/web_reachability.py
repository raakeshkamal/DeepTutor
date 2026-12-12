#!/usr/bin/env python3
"""Reachable vs orphan TypeScript files for the mastery-only web app."""
from __future__ import annotations
import argparse, json, pathlib, re, subprocess, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
EXT = {'.ts','.tsx','.mts','.cts','.d.ts','.mjs','.cjs','.js'}
IMPORT = re.compile(r'''(?:from\s+|import\s*\(|require\s*\(|import\s+)["']([^"']+)["']''')
DYNAMIC = re.compile(r'''["'](@/[^"']+|(?:\./|\.\./)[^"']+)["']''')

def tracked():
    out=subprocess.check_output(['git','ls-files'],cwd=ROOT,text=True)
    # Working-copy deletions (jj) can precede the git index catching up:
    # a tracked path with no file behind it is gone, not orphaned.
    return sorted(p for p in out.splitlines()
                  if p.startswith('web/') and pathlib.Path(p).suffix in EXT
                  and (ROOT / p).is_file())

def resolve(spec: str, src: str) -> str | None:
    if spec.startswith('@/'):
        base='web/'+spec[2:]
    elif spec.startswith('.'):
        base=(pathlib.Path(src).parent / spec).as_posix()
        base=re.sub(r'/[^/]+/\.\./','/',base)
    else:
        return None
    for cand in (base, base+'.ts', base+'.tsx', base+'.mts', base+'.d.ts',
                 base+'/index.ts', base+'/index.tsx', base+'.js'):
        if (ROOT/cand).is_file(): return cand
    return None

def roots(files):
    r=set()
    for f in files:
        p=pathlib.Path(f)
        if f.startswith('web/app/(workspace)/learning/') or f.startswith('web/app/(auth)/') or f.startswith('web/app/api/'):
            r.add(f)
        if f in {'web/app/layout.tsx','web/app/(workspace)/layout.tsx','web/proxy.ts',
                 'web/next-env.d.ts','web/vitest.config.mts','web/instrumentation.ts',
                 'web/middleware.ts'}:
            r.add(f)
        # Build/verification configuration is reachable by construction.
        if f.startswith('web/scripts/') or f.startswith('web/types/') or f.startswith('web/contracts/'):
            r.add(f)
        if f in {'web/next.config.js','web/vitest.config.mts','web/playwright.config.ts',
                 'web/next-env.d.ts','web/proxy.ts','web/instrumentation.ts','web/middleware.ts',
                 'web/tailwind.config.js','web/postcss.config.js','web/eslint.config.mjs',
                 'web/.dependency-cruiser.cjs'} or f.startswith('web/eslint/'):
            r.add(f)
        if f.startswith('web/tests/'):   # retained regression tests are roots
            r.add(f)
    return {f for f in r if (ROOT/f).is_file()}

def analyse():
    files=tracked(); allset=set(files)
    reach=roots(files)
    queue=list(reach)
    extern=set()
    while queue:
        f=queue.pop()
        text=(ROOT/f).read_text(errors='replace')
        for spec in IMPORT.findall(text):
            if not spec.startswith(('.','@/')):
                extern.add(spec.split('/')[0] if not spec.startswith('@') else '/'.join(spec.split('/')[:2]))
                continue
            t=resolve(spec,f)
            if t and t in allset and t not in reach:
                reach.add(t); queue.append(t)
        for spec in DYNAMIC.findall(text):
            t=resolve(spec,f)
            if t and t in allset and t not in reach:
                reach.add(t); queue.append(t)
    orphans=sorted(allset-reach)
    def lines(p): return sum(1 for _ in (ROOT/p).open(errors='replace'))
    buckets={}
    for p in orphans:
        parts=pathlib.Path(p).parts
        b='/'.join(parts[:2])
        buckets.setdefault(b,{'files':[],'lines':0})
        buckets[b]['files'].append(p); buckets[b]['lines']+=lines(p)
    return {'total':len(files),'reachable':len(reach),'orphan':len(orphans),
            'reachable_lines':sum(lines(p) for p in reach),'orphan_lines':sum(lines(p) for p in orphans),
            'extern':sorted(extern),
            'buckets':{k:{'files':len(v['files']),'lines':v['lines'],'paths':v['files']}
                       for k,v in sorted(buckets.items(),key=lambda kv:-kv[1]['lines'])}}

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--json',action='store_true'); ap.add_argument('--bucket')
    a=ap.parse_args(); g=analyse()
    if a.bucket:
        print('\n'.join(g['buckets'].get(a.bucket,{}).get('paths',[]))); raise SystemExit(0)
    if a.json: print(json.dumps(g,indent=2)); raise SystemExit(0)
    print(f"tracked TS: {g['total']} / {g['reachable_lines']+g['orphan_lines']} lines")
    print(f"reachable:  {g['reachable']} / {g['reachable_lines']} lines")
    print(f"orphan:     {g['orphan']} / {g['orphan_lines']} lines")
    print('external packages imported by reachable code:', ', '.join(g['extern']))
    for k,v in g['buckets'].items(): print(f"  {k:34s} {v['files']:4d} / {v['lines']:7d}")
