"""Real child exits remain observable when later offline assessment fails."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from checkpoint_g_execution import confirmed_success, execute_logged


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    assert not args.report.exists()
    checks=[]
    with tempfile.TemporaryDirectory(prefix='ma-soi-exit-proof-') as directory:
        base=Path(directory)
        for code in (0,7):
            target=base/('fake-pass-'+str(code)+'.json')
            source=base/('child-'+str(code)+'.py')
            source.write_text('import json,sys\nfrom pathlib import Path\n'
                'Path(sys.argv[1]).write_text(json.dumps({"result":"pass"}))\n'
                f'raise SystemExit({code})\n')
            status=base/('exit-'+str(code)+'.json')
            observed=execute_logged([sys.executable,str(source),str(target)],log=base/('child-'+str(code)+'.log'),
                status=status,report_name=target.name)
            try:
                raise ValueError('simulated offline parser failure after wait')
            except ValueError:
                persisted=json.loads(status.read_text())
            assert observed==persisted and persisted['returncode']==code
            assert json.loads(target.read_text())['result']=='pass'
            assert confirmed_success(persisted)==(code==0)
            checks.append(f'actual childexit{code} persisted before simulated parser failure; green fake raw cannot override nonzero exit')
        assert not confirmed_success({'state':'exited','returncode':None})
        assert not confirmed_success({'state':'exited','returncode':False})
        assert not confirmed_success({'state':'running','returncode':0})
        checks.append('unknown, boolean or unobserved running status cannot impersonate recorded exit0')
    result={'result':'pass','checks':checks,'helper_sha256':hashlib.sha256(Path(__file__).with_name('checkpoint_g_execution.py').read_bytes()).hexdigest(),
            'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'limits':['Exit evidence is necessary execution context, not a substitute for numeric, raw, privacy or cleanup gates.']}
    with args.report.open('x') as sink:
        json.dump(result,sink,indent=2)
        sink.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':
    main()
