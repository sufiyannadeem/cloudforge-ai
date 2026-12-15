#!/usr/bin/env python3
"""Offline Free Plan eligibility assessment. NEVER applies or authorizes execution.

Input evidence must later be authenticated by the existing independent approval
boundary. A JSON boolean supplied by a requester is not account verification.
Unknown account/features/quota/cost or a Paid-plan dependency yields NO-GO.
"""
import argparse,hashlib,json,re,time
from decimal import Decimal
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[1] / "scripts"))
from secure_paths import operator_path, read_operator_bytes


ELIGIBLE_EC2={'t3.micro','t3.small','t4g.micro','t4g.small','c7i-flex.large','m7i-flex.large'}
REQUIRED_CHECKS={'account_free_active','plan_duration','credits','credit_coverage','service_features','quotas','no_auto_upgrade','zero_external_cash','independent_witness','capacity','protected_reserve'}


def assess(plan,evidence,policy,now=None):
    now=int(time.time()) if now is None else now
    reasons=[]
    def need(value,reason):
        if value is not True:reasons.append(reason)
    need(policy.get('free_plan_required') is True,'Free Plan policy missing')
    need(policy.get('allow_plan_upgrade') is False,'Plan upgrade must be forbidden')
    need(type(policy.get('days')) is int and policy.get('days')==4,'Four-day minimum healthy operation scope required')
    planned_h=policy.get('planned_hours')
    if planned_h is not None:
        setup_h=policy.get('setup_hours',6);healthy_h=policy.get('healthy_hours',96);teardown_h=policy.get('teardown_hours',6)
        need(type(planned_h) is int and planned_h==108 and 0<=setup_h<=6 and healthy_h>=96 and teardown_h>=6 and setup_h+healthy_h+teardown_h<=108,'Planned 108h window must reserve <=6h setup, >=96h healthy and >=6h teardown')
    need(evidence.get('accountPlanType')=='FREE' and evidence.get('accountPlanStatus')=='ACTIVE','Account Free/ACTIVE state unverified')
    account=evidence.get('accountId')
    need(isinstance(account,str) and bool(re.fullmatch('[0-9]{12}',account)) and account==policy.get('account_id'),'Exact account identity unverified')
    observed=evidence.get('observed_at');expires=evidence.get('accountPlanExpirationEpoch')
    need(type(observed) is int and 0<=now-observed<=900,'Account evidence stale or missing')
    horizon_seconds=(planned_h*3600 if isinstance(planned_h,int) else 4*86400)+86400
    need(type(expires) is int and expires>=now+horizon_seconds,'Plan must cover deployment plus teardown margin')
    try:
        credit=Decimal(str(evidence['accountPlanRemainingCredits']['amount']));unit=evidence['accountPlanRemainingCredits']['unit']
        total=Decimal(str(evidence['combined_total_usd']))
        need(credit.is_finite() and total.is_finite() and unit=='USD' and Decimal(0)<=total<=Decimal('144.53') and credit-total>=Decimal('50'),'Insufficient verified credits/reserve')
    except (KeyError,ValueError,ArithmeticError,TypeError):reasons.append('Budget or credit evidence missing')
    need(evidence.get('all_costs_covered_by_eligible_credits') is True,'Every modeled cost needs credit coverage')
    need(evidence.get('external_cash_usd')=='0.00','Zero external cash not proven')
    need(evidence.get('automatic_upgrade_excluded') is True,'Automatic upgrade triggers unverified')
    need(evidence.get('independent_witness_verified') is True,'Independent no-cash witness hosting unverified')
    need(evidence.get('capacity_verified') is True,'Security-inclusive scheduling/performance unverified')
    quota=evidence.get('quotas',{})
    need(set(policy.get('required_quota_checks',[]))<=set(quota) and bool(quota) and all(type(x.get('required')) is int and type(x.get('available')) is int and 0<=x['required']<=x['available'] and x.get('verified') is True for x in quota.values()),'Quota/usage headroom unverified')
    def unknown(value):
        return value is True or isinstance(value,dict) and any(unknown(v) for v in value.values()) or isinstance(value,list) and any(unknown(v) for v in value)
    changes=plan.get('resource_changes')
    need(isinstance(changes,list) and bool(changes),'Complete saved-plan resource inventory required')
    for change in changes or []:
        kind=change.get('type');address=change.get('address','unknown')
        entry=policy.get('resource_types',{}).get(kind)
        if not entry:
            reasons.append('Unverified resource type: '+str(kind));continue
        capability=evidence.get('features',{}).get(kind,{})
        need(capability.get('eligible') is True and capability.get('credit_eligible') is True and capability.get('account_verified') is True,'Unverified service/feature/credit: '+str(kind))
        after=change.get('change',{}).get('after') or {}
        if kind in {'aws_instance','aws_launch_template','aws_eks_node_group'}:
            types=after.get('instance_types') or ([after['instance_type']] if after.get('instance_type') else [])
            need(bool(types) and all(t in ELIGIBLE_EC2 and t in evidence.get('free_tier_instance_types',[]) for t in types),'Unverified/ineligible EC2 shape: '+address)
        if kind=='aws_lb':need(after.get('internal') is True and after.get('load_balancer_type')=='application','Mandatory internal ALB unverified')
        if kind=='aws_db_instance':need(after.get('publicly_accessible') is False and after.get('storage_encrypted') is True,'Private encrypted RDS unverified')
        if kind=='aws_eks_cluster':
            network=after.get('vpc_config') or [{}]
            need(isinstance(network,list) and len(network)==1 and network[0].get('endpoint_private_access') is True and network[0].get('endpoint_public_access') is False,'Private EKS endpoint unverified')
        if kind in {'aws_organizations_organization','aws_controltower_landing_zone'} or entry.get('automatic_upgrade') is True:
            reasons.append('Automatic Paid-plan upgrade dependency: '+address)
        bound=evidence.get('resource_attestations',{}).get(address,{})
        scope=hashlib.sha256(json.dumps({'type':kind,'after':after},sort_keys=True,separators=(',',':')).encode()).hexdigest()
        need(bound.get('scope_sha256')==scope and bound.get('account_verified') is True,'Exact resource feature scope unverified: '+address)
        for field in entry.get('critical_fields',[]):
            unresolved=change.get('change',{}).get('after_unknown',{}).get(field)
            need(field in after and after[field] is not None and after[field]!='' and not unknown(unresolved),'Unresolved critical feature '+str(kind)+'.'+field)
    return {'evidence_sha256':hashlib.sha256(json.dumps(evidence,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),'policy_sha256':hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),'status':'NO-GO' if reasons else 'ELIGIBLE_FOR_INDEPENDENT_REVIEW','execution_allowed':False,'free_plan_required':True,'days':4,'reserve_usd':'50','allowance_usd':'144.53','reasons':sorted(set(reasons))}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plan-json',type=operator_path,required=True);p.add_argument('--evidence',type=operator_path,required=True);p.add_argument('--policy',type=operator_path,required=True);a=p.parse_args()
    result=assess(json.loads(read_operator_bytes(a.plan_json)),json.loads(read_operator_bytes(a.evidence)),json.loads(read_operator_bytes(a.policy)))
    print(json.dumps(result,indent=2));raise SystemExit(1 if result['status']=='NO-GO' else 0)
