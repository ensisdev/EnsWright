"""Exact acceptance catalog. A passing fixture never certifies arbitrary plugins."""

def historical_profiles():
    return {"schema":"enswright.profiles/v1", "profiles":[
        {"id":"paper-1.21.4","java":21,"mock":"verified-0.6-runtime-tests","paper":"verified-0.6-fixture-menu","protocol_bots":"verified-0.6-fixture-menu","automatic_hooks":"verified-0.6-listener-task-packet-world","fabric":"historical-verified-0.2","client_bridge":"1.21.4"},
        {"id":"paper-1.21.11","java":21,"mock":"unsupported-bundled-runtime","paper":"verified-0.6-fixture-menu","protocol_bots":"verified-0.6-fixture-menu","automatic_hooks":"verified-0.6-listener-task-packet-world","fabric":"unsupported-bundled-bridge","requires":"Target plugin acceptance remains separate; the supplied mock and graphical client runtimes still target 1.21.4"},
        {"id":"folia-1.21.11","java":21,"mock":"unsupported","paper_bridge":"unsupported","process_control":"verified-0.6-agent-only","protocol_bots":"verified-0.6-connect-console","automatic_hooks":"verified-0.6-region-packet","requires":"Use profiler process.* for agent-only launches; Bukkit RPC needs region/entity/global ownership routing; no folia-supported marker is added"},
        {"id":"canvas","process_control":"available-unverified","automatic_hooks":"signature-dependent-unverified","requires":"Supply and accept the exact Canvas build; Paper/Folia acceptance is not Canvas acceptance"}],
        "sources":["https://docs.papermc.io/paper/getting-started/","https://docs.papermc.io/paper/dev/folia-support/"],
        "limits":["0.6 acceptance records are under verification/v0.6; historical graphical acceptance remains labeled 0.2", "Catalog reports tested flows and exact fixture scope, not automatic universal compatibility"]}


def runtime_acceptance():
    import json
    from pathlib import Path
    path=Path(__file__).parent/'assets/runtime_acceptance.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'cases':[]}


def bridge_verified(family,version,build=None):
    if family=='paper' and version in ('1.21.4','1.21.11') and (build is None or str(build)=={'1.21.4':'232','1.21.11':'132'}[version]):return True
    import json
    from pathlib import Path
    extra=Path(__file__).parent/'assets/runtime_acceptance08.json'
    cases=runtime_acceptance()['cases']+(json.loads(extra.read_text()).get('cases',[]) if extra.exists() else [])
    return any(c.get('family')==family and c.get('version')==version and c.get('passed') and c.get('mode')=='bridge' and (build is None or str(c.get('build'))==str(build)) for c in cases)


def _curated_profiles():
    from .runtimes import catalog,java_policy
    result=historical_profiles();rows={r['id']:r for r in result['profiles']}
    selected=['1.20.4','1.20.6','1.21.1','1.21.4','1.21.8','1.21.11','26.1.2','26.2']
    for family in ('paper','purpur','folia','vanilla','fabric'):
        for version in selected:
            ident=family+'-'+version
            if ident in rows:continue
            rows[ident]={'id':ident,'family':family,'version':version,'java_recommended':java_policy(family,version),
                         'process_control':'available-unverified','availability':'query-runtime.versions',
                         'paper_bridge':'candidate-unverified' if family in ('paper','purpur') and version.startswith('1.21') else 'unsupported-bundled-bridge',
                         'mock':'unsupported-bundled-runtime','fabric_client_bridge':'1.21.4-only; not implied by server version'}
    for family,version in [('velocity','3.4.0-SNAPSHOT'),('velocity','4.1.2-SNAPSHOT'),('waterfall','1.21')]:
        rows[family+'-'+version]={'id':family+'-'+version,'family':family,'version':version,'java_recommended':java_policy(family,version),'process_control':'available-unverified','paper_bridge':'unsupported-proxy','availability':'query-runtime.versions'}
    for family in ('canvas','spigot','craftbukkit','forge','neoforge','quilt','custom'):
        rows.setdefault(family,{'id':family,'family':family,'process_control':'external-launch-only-unverified','availability':'caller-supplied-artifacts','paper_bridge':'unsupported-native-adapter'})
    for name in ('spigot','craftbukkit'):
        rows[name].update(process_control='buildtools-or-local-jar-unverified',availability='query-runtime.versions')
    for case in runtime_acceptance()['cases']:
        ident=case['family']+'-'+case['version'];row=rows.setdefault(ident,{'id':ident})
        row['acceptance_0_7']=case
        if case['passed']:
            row['process_control']='verified-0.7-exact-build';row['automatic_hooks']='see-exact-category-coverage'
            if case.get('mode')=='bridge':row['paper_bridge']='verified-0.7-fixture-menu';row['protocol_bots']='verified-0.7-fixture-menu'
            elif case.get('bot_connected'):row['protocol_bots']='verified-0.7-connect-command'
        else:row['last_attempt']='failed-0.7; inspect acceptance error'
    result.update(profiles=list(rows.values()),runtime_families=catalog()['families'],selected_version_profiles=selected)
    result['limits']+=['Selected version profiles are launch candidates, not evidence that every provider publishes each tuple','Availability comes from runtime.versions; only recorded flows are verified','Fabric server preparation does not extend the graphical client bridge']
    return result


def profiles(family=None,game_version=None,limit=100,offset=0):
    import json
    from pathlib import Path
    from .runtimes import canonical_family,java_policy,catalog
    if not isinstance(limit,int) or not 1<=limit<=1000 or not isinstance(offset,int) or offset<0:raise ValueError('Invalid profile page')
    result=_curated_profiles();rows={row['id']:row for row in result['profiles']}
    path=Path(__file__).parent/'assets/version_coverage.json';coverage=json.loads(path.read_text()) if path.exists() else {'rows':[]}
    for cell in coverage['rows']:
        ident=cell['family']+'-'+cell['game_version'];row=rows.setdefault(ident,{'id':ident,'family':cell['family'],'version':cell['game_version']})
        row.update(game_version=cell['game_version'],availability=cell['availability'],java_recommended=cell['java_policy'],bridge_candidate=cell['bridge'],protocol_availability=cell.get('protocol_bot'),acceptance_state='coverage-only-unverified')
        if cell.get('provider_error'):row['provider_error']=cell['provider_error']
    index=Path(__file__).parent/'assets/runtime_acceptance08.json'
    if index.exists():
        for case in json.loads(index.read_text()).get('cases',[]):
            ident=case['family']+'-'+case['version'];row=rows.setdefault(ident,{'id':ident,'family':case['family'],'version':case['version']})
            row['acceptance_0_8']=case;row['acceptance_state']='verified-exact-flow' if case['passed'] else 'failed-exact-flow'
    selected=list(rows.values())
    if family:
        canonical=canonical_family(family);selected=[r for r in selected if r.get('family',r['id'].split('-')[0])==canonical]
    if game_version:selected=[r for r in selected if r.get('game_version',r.get('version'))==game_version]
    total=len(selected);result.update(profiles=selected[offset:offset+limit],total_profiles=total,offset=offset,limit=limit,next_offset=offset+limit if offset+limit<total else None,
        runtime_families=catalog()['families'],coverage_range={k:coverage.get(k) for k in ('min_version','max_version','release_count')})
    result['limits']+=['Profiles are paged; use family/game_version filters or runtime.coverage for the full matrix','Proxy targets are game protocols, separate from proxy build versions','A not-published cell does not claim an executable exists']
    return result
