"""Synthetic confinement probes; never assert a private execution receipt as CI proof."""
import runpy
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
L=runpy.run_path(str(ROOT/'scripts/ci/batch119-isolated-launcher.py'))
GOOD=runpy.run_path(str(ROOT/'tests/ci/test_batch119_launcher_mock.py'))['GOOD']

def test_synthetic_probe_is_accepted():
    L['verify_probe'](GOOD)

@pytest.mark.parametrize('old,new',[
 ('Seccomp:\t2','Seccomp:\t0'), ('NoNewPrivs:\t1','NoNewPrivs:\t0'),
 ('Uid:\t1000','Uid:\t0'), ('docker-default','unconfined'),
 ('/ ro,','/ rw,'), ('/inputs ro,','/inputs rw,'),
 ('rw,nosuid,nodev - tmpfs','rw - tmpfs'), ('lo\n','lo\neth0\n')])
def test_unconfined_probe_denied(old,new):
    with pytest.raises(RuntimeError): L['verify_probe'](GOOD.replace(old,new))
