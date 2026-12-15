#!/usr/bin/env python3
"""Offline Free Plan candidate comparison, not account or scheduling proof."""
import copy,json,runpy
from pathlib import Path
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]
PLAN=runpy.run_path(str(ROOT/'scripts/portfolio-plan.py'))

def evaluate(config):
    base=PLAN['capacity']();results=[]
    # Replicate all four existing node DaemonSets; retain the baseline's second
    # CoreDNS and CSI-controller replicas instead of silently budgeting only one.
    daemon=dict(cpu_m=290,memory_mi=704,pods=4)
    controller=dict(cpu_m=470,memory_mi=1216,pods=3)
    for shape,rate,memory in [('m7i-flex.large','0.10673',8192),('c7i-flex.large','0.09097',4096)]:
        for count in [2,3,4]:
            phases={}
            alloc=dict(cpu_m=1930*count,memory_mi=(memory-255-11*29-100)*count,pods=29*count,pod_ips=27*count)
            for name,item in base['phases'].items():
                demand={k:item['demand'][k]+daemon[k]*(count-1)+controller[k] for k in ['cpu_m','memory_mi','pods']}
                # Witness lives OUTSIDE controller administration, not in these workers.
                for k,amount in [('cpu_m',50),('memory_mi',64),('pods',1)]:demand[k]-=amount
                phases[name]={'demand':demand,'aggregate_fit':all(demand[k]<=alloc[k] for k in ['cpu_m','memory_mi','pods']) and demand['pods']<=alloc['pod_ips'],'guaranteed_baseline_cpu_fit':demand['cpu_m']<=800*count}
            pricing=copy.deepcopy(config)
            for row in pricing['rates']:
                if row['name'].startswith(('REVIEW ONLY three m7i-flex.large', 'REVIEW ONLY four m7i-flex.large')):row.update(name=f'REVIEW ONLY {count} {shape} workers',quantity=str(count),usd=rate)
                if row['name'] in {'Two extra worker gp3 root volumes 20 GiB each', 'Three extra worker gp3 root volumes 20 GiB each'}:row['quantity']=str((count-1)*20)
            eval_out=PLAN['evaluate'](pricing)['scenarios']
            cost=next(s for s in eval_out if s['period']=='4-day')
            cost_108=next(s for s in eval_out if s['period']=='108h-planned')
            results.append({'shape':shape,'workers':count,'documented_ec2_candidate':True,'account_eligibility_verified':False,'price_hourly_usd':rate,'vcpu_workers':2*count,'vcpu_controller_account_with_tenant':2*count+2,'vcpu_controller_account_with_tenant_and_operator':2*count+4,'vcpu_independent_witness_account':2,'allocatable_model':alloc,'daemon_per_node':daemon,'additional_controller_safety_reserve':controller,'minimal_node_update':{'strategy':'MINIMAL','max_unavailable':1,'no_extra_update_nodes_assumed':True,'interruptions_and_drain_acceptance_required':True},'secondary_ip_max_pods_per_node':29,'phases':phases,'four_day_cost':cost,'planned_108h_cost':cost_108,'status':'NO-GO_PENDING_ACCOUNT_FEATURE_QUOTA_BINPACK_AND_FLEX_STRESS_ACCEPTANCE'})
    return {'days':4,'planned_lifetime_hours':108,'min_healthy_hours':96,'setup_reserve_hours':6,'teardown_reserve_hours':6,'selected_for_review_only':'4 x m7i-flex.large + 1 tenant t3.micro + 1 operator t3.micro (12/16 vCPU); CONDITIONAL ONLY - NOT activated','witness_outside_cluster':True,'limitations':['Aggregate fit is necessary, not proof of per-node/AZ/volume bin packing','40% flex baseline is not a full-CPU sustained-performance guarantee; reconciled 1,849.90m sensitivity with full 300m reserve exceeds 1,760m baseline and relies on burst','29 maxPods and 27 pod-IP slots assume secondary-IP mode; actual nodeadm/CNI/ENI/subnet headroom required','No account quotas, eligible AMI, plan expiry, invoice/credit coverage or zero-cash external hosting verified'],'candidates':results}

if __name__=='__main__':print(json.dumps(evaluate(json.loads((ROOT/'deploy/portfolio/cost-inputs.json').read_bytes())),indent=2))
