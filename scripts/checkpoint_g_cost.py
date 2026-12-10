"""Owned fixture resource identity and retained process-cost validation."""
import math
import os
from pathlib import Path
import pwd

POLICY = 'owned-pg-redis-processes-v1'


def owned_postmaster(db, sample):
    directory = Path(db.execute('SHOW data_directory').fetchone()[0])
    assert directory.parent.parent == Path('/tmp') and directory.parent.name.startswith('ma-soi-')
    assert directory.name == 'data' and directory.resolve() == directory
    assert directory.stat().st_uid == pwd.getpwnam('nobody').pw_uid
    identity = (directory/'postmaster.pid').read_text().splitlines()
    pid = int(identity[0])
    assert Path(identity[1]) == directory and int(identity[3]) == 55432
    backend = db.execute('SELECT pg_backend_pid()').fetchone()[0]
    root, child = sample(pid), sample(backend)
    assert root is not None and child is not None and child['parent_pid'] == pid
    return {'pid':pid,'start_time_ticks':root['start_time_ticks'],'data_directory':str(directory)}


def owned_redis(item, name, image, sample):
    assert item['Name'] == '/'+name and item['Image'] == image
    assert item['Config']['Labels'].get('ma-soi-test') == 'checkpoint-g-load'
    assert item['State']['Running'] is True
    pid = item['State']['Pid']
    assert type(pid) is int and pid>1
    point = sample(pid)
    assert point is not None
    return {'pid':pid,'start_time_ticks':point['start_time_ticks'],'container_name':name,'image_id':image}


def postgres_family(pid, root, sample):
    """Only direct children of the verified dedicated PostgreSQL postmaster."""
    children = [int(x) for x in Path(f'/proc/{pid}/task/{pid}/children').read_text().split()]
    assert len(children) <= 1024 and len(children) == len(set(children))
    result = {str(pid):root}
    for child in children:
        point = sample(child)
        # A process can exit while /proc is being sampled. Preserve missingness,
        # never invent zero CPU/RSS/FD or include a reused unrelated child PID.
        result[str(child)] = point if point is not None and point['parent_pid']==pid else None
    return result


def point_valid(point):
    assert point is not None
    assert type(point['start_time_ticks']) is int and point['start_time_ticks']>0
    assert math.isfinite(point['cpu_seconds']) and point['cpu_seconds']>=0
    for key in ('rss_bytes','open_fds','parent_pid'):
        assert type(point[key]) is int and point[key]>=0


def spans(points, *, born_inside_window=False):
    """Only proven newborn processes may include CPU before first observation."""
    first, last = points[0], points[-1]
    values = [p for _,p in points]
    assert all(b['cpu_seconds']>=a['cpu_seconds'] for a,b in zip(values,values[1:]))
    return {'samples':len(points),'observed_seconds':round(last[0]-first[0],3),
            'observed_cpu_delta_seconds':(values[-1]['cpu_seconds'] if born_inside_window else
                round(values[-1]['cpu_seconds']-values[0]['cpu_seconds'],6) if len(points)>1 else None),
            'cpu_accounting':'lifetime_inside_sampler_window' if born_inside_window else 'observed_endpoint_span',
            'peak_rss_bytes':max(p['rss_bytes'] for p in values),'peak_fds':max(p['open_fds'] for p in values)}


def validate_and_summarize(data, fixed):
    services = data['services']
    policy = services.get('resource_sampling_policy')
    if not policy and not fixed.get('resource_sampling_policy'):
        return None  # Historical reports keep their original, narrower scope.
    assert policy == fixed.get('resource_sampling_policy',POLICY) == POLICY
    resource = data['resource_samples']
    assert resource['cost_policy'] == POLICY and not resource['cost_errors']
    samples = resource['samples']
    assert len(samples)>=2
    boot_origin = resource['sampler_started_boottime']
    assert math.isfinite(boot_origin) and boot_origin>0
    identities = services['owned_resource_identities']
    groups = {'redis':{},'postgres':{}}
    family = {}
    vanished = 0
    for row in samples:
        assert math.isfinite(row['seconds'])
        for name in ('redis','postgres'):
            identity = identities[name]
            assert services['resource_process_map'][name] == identity['pid']
            point = row['processes'][name]
            point_valid(point)
            assert point['start_time_ticks'] == identity['start_time_ticks']
            groups[name].setdefault(row['phase'],[]).append((row['seconds'],point))
        pgpid = identities['postgres']['pid']
        pg = row['postgres_processes']
        assert pg[str(pgpid)] == row['processes']['postgres']
        for pid, point in pg.items():
            assert str(int(pid)) == pid
            if point is None:
                vanished += 1
                continue
            point_valid(point)
            assert int(pid)==pgpid or point['parent_pid']==pgpid
            key = (pid,point['start_time_ticks'])
            family.setdefault(key,[]).append((row['seconds'],point))
    rows = [{'pid':int(pid),'start_time_ticks':start,
             **spans(points,born_inside_window=start/os.sysconf('SC_CLK_TCK')>=boot_origin)}
            for (pid,start),points in sorted(family.items())]
    known = [r['observed_cpu_delta_seconds'] for r in rows if r['observed_cpu_delta_seconds'] is not None]
    return {'policy':POLICY,'sample_count':len(samples),
        'redis_by_phase':{phase:spans(points) for phase,points in groups['redis'].items()},
        'postmaster_by_phase':{phase:spans(points) for phase,points in groups['postgres'].items()},
        'postgres_family':rows,'postgres_known_observed_CPU_delta_lower_bound_seconds':round(sum(known),6),
        'postgres_single_sample_processes':sum(r['observed_cpu_delta_seconds'] is None for r in rows),
        'postgres_vanished_during_sampling':vanished,
        'postgres_peak_sampled_family_rss_sum_bytes':max(sum((p or {}).get('rss_bytes',0) for p in r['postgres_processes'].values()) for r in samples),
        'postgres_peak_sampled_family_fd_sum':max(sum((p or {}).get('open_fds',0) for p in r['postgres_processes'].values()) for r in samples),
        'limits':['Process counters are sampled; CPU after last observation and unsampled short-lived processes are not inferred.',
                  'CPU before first sample counted only for /proc start ticks proven inside sampler CLOCK_BOOTTIME window.',
                  'PostgreSQL CPU sum is an observed lower bound; preexisting single-sample processes have unknown delta, not zero.',
                  'PostgreSQL family includes background and monitor work in the dedicated fixture; RSS sums double-count shared pages.',
                  'FD/RSS peaks are sampled snapshots, not unique physical RAM or exact continuous peaks.']}
