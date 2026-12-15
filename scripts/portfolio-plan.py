#!/usr/bin/env python3
"""Offline portfolio arithmetic, never an account/price attestation or deployment authority."""
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
import argparse
import json

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[1] / "scripts"))
from secure_paths import operator_path, read_operator_bytes

ROOT=Path(__file__).resolve().parents[1]
D=Decimal

def money(value):return str(value.quantize(D('.01'),rounding=ROUND_CEILING))

def _is_external_cash_row(name):
    lower = name.lower()
    return 'witness' in lower or 'external issuer' in lower


def evaluate(config):
    credits=D(config['total_credits_usd']);allowance=D(config['allowance_usd']);reserve=D(config['reserve_usd'])
    if credits!=D('194.53') or allowance!=credits-reserve or reserve!=D('50'):raise ValueError('Review a new budget instead of widening this envelope')
    rates=config['rates'];rows=[]
    for row in rates:
        rate=D(row['usd']);quantity=D(row['quantity'])
        if not rate.is_finite() or not quantity.is_finite() or rate<0 or quantity<0:raise ValueError('Invalid rates')
        if row['basis']=='hour':hourly=rate*quantity
        elif row['basis']=='month':hourly=rate*quantity/D(730)
        elif row['basis']=='day':hourly=rate*quantity/D(24)
        else:raise ValueError('Unknown price basis')
        rows.append(dict(name=row['name'],hourly=hourly,external_cash=_is_external_cash_row(row['name'])))
    hourly=sum((r['hourly'] for r in rows),D(0));cap=allowance
    aws_hourly=sum((r['hourly'] for r in rows if not r['external_cash']),D(0))
    external_hourly=sum((r['hourly'] for r in rows if r['external_cash']),D(0))
    contingency=D('10');cleanup=D('6')
    scenarios=[]
    for label,hours in [('daily',24),('4-day',96),('108h-planned',108),('5-day',120),('7-day',168),('10-day',240),('730-hour-month',730)]:
        usage=hourly*hours;envelope=usage+contingency+cleanup
        aws_envelope=aws_hourly*hours+contingency+cleanup
        external_usage=external_hourly*hours
        # RDS T4g is Unlimited. Zero surplus is an assumption, not a configuration.
        stress=envelope+D('.075')*2*hours
        aws_stress=aws_envelope+D('.075')*2*hours
        scenarios.append(dict(period=label,hours=hours,usage=money(usage),contingency='10.00',cleanup='6.00',
            expected_envelope=money(envelope),rds_surplus_stress_envelope=money(stress),
            tax_18_percent_sensitivity=money(envelope*D('1.18')),
            combined_stress_tax_envelope=money(stress*D('1.18')),
            aws_credit_expected_envelope=money(aws_envelope),
            aws_credit_stress_envelope=money(aws_stress),
            aws_credit_stress_tax_18pct=money(aws_stress*D('1.18')),
            external_non_credit_cash_exposure=money(external_usage),
            aws_credit_preserves_reserve=aws_stress*D('1.18')<=cap,
            combined_preserves_reserve=stress*D('1.18')<=cap,
            expected_preserves_reserve=envelope<=cap,stress_preserves_reserve=stress<=cap,
            remaining_credits_expected=str(credits-D(money(envelope))),
            remaining_credits_aws_stress_tax=str(credits-D(money(aws_stress*D('1.18')))),
            remaining_deployment_allowance_expected=str(cap-D(money(envelope))),
            remaining_credits_combined=str(credits-D(money(stress*D('1.18'))))))
    itemized=[dict(name=r['name'],daily=money(r['hourly']*24),four_day=money(r['hourly']*96),planned_108h=money(r['hourly']*108),five_day=money(r['hourly']*120),seven_day=money(r['hourly']*168),
        ten_day=money(r['hourly']*240),monthly_730h=money(r['hourly']*730),external_cash=r['external_cash']) for r in rows]
    return dict(status='NO-GO',reason='Planning arithmetic only: eligibility, prices, tax, network, capacity and required release evidence unverified; arithmetic alone cannot authorize deployment',
        total_credits_usd=str(credits),allowance_usd=str(allowance),reserve_usd=str(reserve),spend_envelope_usd=str(cap),
        initial_planning_days=4,planned_lifetime_hours=108,min_healthy_hours=96,setup_reserve_hours=6,teardown_reserve_hours=6,
        aws_hourly_usd=str(aws_hourly.quantize(D('.00001'))),external_hourly_usd=str(external_hourly.quantize(D('.00001'))),
        billing_cap_enforced=False,itemized=itemized,scenarios=scenarios)


def evaluate_timing_and_cost_guardrail(config,*,setup_hours=6,healthy_hours=96,teardown_hours=6,elapsed_setup_hours=0,actual_spent_credits_usd='0'):
    """Fail-closed timing (<=6h setup, >=96h healthy, >=6h teardown, <=108h total) and credit reserve check."""
    plan=evaluate(config)
    s_h,h_h,t_h,el_h=D(str(setup_hours)),D(str(healthy_hours)),D(str(teardown_hours)),D(str(elapsed_setup_hours))
    spent=D(str(actual_spent_credits_usd))
    total_h=s_h+h_h+t_h
    reasons=[]
    if s_h<0 or s_h>D('6'):reasons.append('Setup window exceeds 6h cap')
    if el_h<0 or el_h>D('6'):reasons.append('Actual setup exceeded 6h cutoff; abort and teardown immediately')
    if h_h<D('96'):reasons.append('Healthy operation window below 96h minimum')
    if t_h<D('6'):reasons.append('Teardown reserve below 6h minimum')
    if total_h>D('108'):reasons.append('Total infrastructure lifetime exceeds 108h cap')
    if spent<0:reasons.append('Spent credits cannot be negative')
    aws_h=D(plan['aws_hourly_usd']);ext_h=D(plan['external_hourly_usd'])
    rem_h=max(D('0'),total_h-el_h)
    proj_aws_stress_tax=(spent+aws_h*rem_h+D('10')+D('6')+D('0.15')*rem_h)*D('1.18')
    proj_ext_tax=(ext_h*total_h)*D('1.18')
    cap=D('144.529533');reserve=D('50.00');credits=D('194.529533')
    if proj_aws_stress_tax>cap:reasons.append('Projected AWS credit consumption + RDS stress + 18% tax breaches $144.529533 cap ($50 reserve)')
    if proj_aws_stress_tax+proj_ext_tax>cap:reasons.append('Projected combined AWS + external cash + stress + 18% tax breaches $144.529533 cap ($50 reserve)')
    return dict(verdict='PASS_GUARDRAIL_NOT_DEPLOYMENT_AUTH' if not reasons else 'ABORT_NO_GO',
        planned_hours=str(total_h),setup_hours=str(s_h),healthy_hours=str(h_h),teardown_hours=str(t_h),elapsed_setup_hours=str(el_h),
        projected_aws_stress_tax_usd=money(proj_aws_stress_tax),projected_external_cash_tax_usd=money(proj_ext_tax),
        projected_combined_stress_tax_usd=money(proj_aws_stress_tax+proj_ext_tax),
        projected_aws_remaining_credits_usd=str((credits-D(money(proj_aws_stress_tax))).quantize(D('.01'))),
        preserves_50_reserve=not reasons,reasons=reasons)


def capacity():
    import yaml
    docs=list(yaml.safe_load_all((ROOT/'deploy/kubernetes/cloudforge-secrets-example.yml').read_text()))
    apps=[]
    for doc in docs:
        if not doc or doc['kind']!='Deployment':continue
        c=doc['spec']['template']['spec']['containers'][0];r=c['resources']['requests'];name=doc['metadata']['name']
        apps.append(dict(name=name,cpu_m=int(r['cpu'].rstrip('m'))+(50 if name=='frontend' else 0),memory_mi=512 if name in {'aiops-service','infrastructure-service'} else int(r['memory'].rstrip('Mi'))+(64 if name=='frontend' else 0),pods=1))
    # Explicit budgets, not observed chart sidecars. Every enabled sidecar must be read back.
    system=json.loads((ROOT/'deploy/preview/baseline-scheduling.json').read_text())['system']
    system=[dict(name=x['name'],cpu_m=x['cpu_m'],memory_mi=x['memory_mi'],pods=1) for x in system if x['name']!='load-balancer-controller']
    system += [dict(name='argo-rollouts-controller',cpu_m=100,memory_mi=256,pods=1),
               dict(name='authenticated-egress-proxy',cpu_m=100,memory_mi=128,pods=1)]
    monitoring=json.loads((ROOT/'deploy/preview/baseline-scheduling.json').read_text())['monitoring']
    monitoring=[dict(name=x['name'],cpu_m=x['cpu_m'],memory_mi=x['memory_mi'],pods=1) for x in monitoring]
    system += json.loads((ROOT/'deploy/portfolio/argocd-components.json').read_text())['components']
    # Supplemental security runtime is separate from the preserved frontend relay.
    for app in apps:
        app['cpu_m'] += 50; app['memory_mi'] += 64
    system += [dict(name='authenticated-approval-service',cpu_m=100,memory_mi=128,pods=1),
               dict(name='independent-witness-reserve',cpu_m=50,memory_mi=64,pods=1),
               dict(name='certificate-renewal-reserve',cpu_m=50,memory_mi=64,pods=1)]
    tenant=dict(name='tenant-admitted-peak',cpu_m=400,memory_mi=512,pods=4)
    drift=dict(name='real-drift-job',cpu_m=200,memory_mi=512,pods=1)
    migration=dict(name='ordered-migration',cpu_m=200,memory_mi=512,pods=1)
    phases={'steady-with-tenant-and-drift':system+monitoring+apps+[tenant,drift],
        'UNSAFE-all-app-surge':system+monitoring+apps+[tenant,drift]+apps,
        'rolling-canary-bluegreen':system+monitoring+apps+[tenant,drift]+[max(apps,key=lambda x:x['cpu_m'])],
        'migration-with-old-release':system+monitoring+apps+[tenant,drift,migration]}
    node=dict(cpu_m=3920,memory_mi=16384-1210-255-100,pods=58,pod_ips=56)
    result={}
    for name,groups in phases.items():
        totals={key:sum(g[key] for g in groups) for key in ['cpu_m','memory_mi','pods']}
        result[name]=dict(demand=totals,request_fit=all(totals[k]<=node[k] for k in totals) and totals['pods']<=node['pod_ips'],cpu_allocation_percent=str(round(totals['cpu_m']/node['cpu_m']*100,2)))
    # No Terraform sizing switch is made. A separately reviewed larger-node
    # proposal is costed at an explicitly provisional delta, not a fresh quote.
    proposed_node=dict(cpu_m=7820,memory_mi=30768,pods=58,pod_ips=56)
    proposed_phases={name:dict(demand=value['demand'],request_fit=all(value['demand'][k]<=proposed_node[k] for k in ['cpu_m','memory_mi','pods']) and value['demand']['pods']<=proposed_node['pod_ips']) for name,value in result.items()}
    return dict(proposed_node=proposed_node,proposed_phases=proposed_phases,proposed_sizing='m6a.2xlarge REVIEW ONLY; Terraform retains m6a.xlarge',status='MODEL_ONLY_NO_LIVE_SCHEDULING_OR_LOAD_PROOF',node=node,applications=apps,system=system,monitoring=monitoring,phases=result,
        onnx_observed_rss_mib=317.69922,rag_request_mi=512,rag_limit_mi=1024,
        limitations=['single node, no HA or drain headroom','limits/actual utilization may contend despite request fit',
          'chart sidecars, proxy image/TLS/ACL and allocatable unverified','one tenant namespace at portfolio quota; no aggregate cross-namespace cap',
          'migration and simultaneous all-app surge must not overlap','RDS connection/memory limits and IAM overhead require readback'])

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--inputs',type=operator_path,default=ROOT/'deploy/portfolio/cost-inputs.json');a=parser.parse_args()
    print(json.dumps(dict(cost=evaluate(json.loads(read_operator_bytes(a.inputs))),capacity=capacity(),capacity_basis='Preserved Batch11.7C source baseline; m6a is not approved for Free Plan. See free-plan-comparison.json for current 2–4 eligible-shape candidates.'),indent=2))
