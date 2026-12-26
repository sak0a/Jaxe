"""Build the 17 optimized DXIL variants covered by Jaxe's ray guard test in isolation."""
import argparse
from pathlib import Path
import runpy
import subprocess as sp
import sys
import tempfile

arg = argparse.ArgumentParser(description=__doc__)
arg.add_argument('--dxc', default='dxc')
dxc = arg.parse_args().dxc
test = 'tools/test_ray_query_guards.py'
spec = runpy.run_path(test)
src = Path('shaders/replace')
binning = spec['BINNING'].split('.')[0]
variants = [(k, '', '') for k in (*spec['PROGRAMS'], binning)]
variants.extend((k, 'gather-verify', 'JAXE_VERIFY_GATHER') for k in ('3592426e3e9142d8', 'b58eb3ca6ee46427'))
variants.extend([('f22a76fcb967ee59', 'radeon-lighting', 'precise='),
                 (binning, 'ray-binning-guard/fixture', 'JAXE_RAY_BINNING_GUARD=1')])
with tempfile.TemporaryDirectory() as root:
    for key, folder, flag in variants:
        dest = Path(root) / folder
        dest.mkdir(exist_ok=True, parents=True)
        args = [dxc, '-nologo','-T','cs_6_6','-E','main','-HV','2021','-O3','-Qstrip_reflect']
        if flag:
            args += ['-D', flag]
        print('Compiling', key, folder, flush=True)
        sp.run(args + ['-I', src, src / (key+'.compute.hlsl'), '-Fo', dest / (key+'.compute.dxil')], check=True)
    sp.run([sys.executable,'-B',test,root,'--dxc',dxc],check=True)
