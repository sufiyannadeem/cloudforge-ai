"""Mandatory controller-free edge architecture, static/adversarial checks only."""
from pathlib import Path
import copy
import runpy
import pytest
ROOT=Path(__file__).resolve().parents[1]
portfolio=runpy.run_path(str(ROOT/'tests/test_portfolio_profile.py'))
render=portfolio['base']['renderer'].render

def test_platform_only_https_nodeport_and_uncredentialed_transport():
    docs=render(portfolio['portfolio_config']())
    assert not any(d['kind'] in {'Ingress','TargetGroupBinding'} for d in docs)
    edge=next(d for d in docs if d['kind']=='Service' and d['metadata']['name']=='frontend')
    assert edge['spec']['type']=='NodePort' and edge['spec']['externalTrafficPolicy']=='Local'
    assert edge['spec']['ports']==[dict(name='https',port=30443,targetPort=30443,nodePort=30443,protocol='TCP')]
    assert all(d['spec']['type']=='ClusterIP' for d in docs if d['kind']=='Service' and d is not edge)
    pod=next(d['spec']['template']['spec'] for d in docs if d['kind']=='Deployment' and d['metadata']['name']=='frontend')
    app,tls=pod['containers'];assert app['image']==tls['image'] and '@sha256:' in tls['image']
    assert next(e['value'] for e in app['env'] if e['name']=='HOSTNAME')=='127.0.0.1'
    assert 'envFrom' not in tls and not pod['automountServiceAccountToken']
    assert tls['env'] == [{'name':'CLOUDFORGE_FRONTEND_POD_IP','valueFrom':{'fieldRef':{'fieldPath':'status.podIP'}}}]
    assert tls['securityContext']['readOnlyRootFilesystem'] and tls['securityContext']['capabilities']['drop']==['ALL']
    assert all(v['name']!='frontend-tls' for v in app['volumeMounts'])
    for c in pod['containers']:
        assert c['readinessProbe']['httpGet']==dict(scheme='HTTPS',port=30443,path='/login')
    policy=next(d for d in docs if d['kind']=='NetworkPolicy' and d['metadata']['name']=='frontend-ingress')
    assert policy['spec']['ingress']==[{'from':[{'ipBlock':{'cidr':'10.40.10.0/24'}}],'ports':[{'port':30443,'protocol':'TCP'}]}]

@pytest.mark.parametrize('bad',['missing-transport','origin','wildcard','missing-secret','wrong-fields','no-alb'])
def test_edge_binding_cannot_silently_fall_back(bad):
    c=portfolio['portfolio_config']()
    if bad=='missing-transport':del c['frontend_transport']
    if bad=='origin':c['public_origin']='https://attacker.invalid'
    if bad=='wildcard':c['alb_subnet_cidrs']=['0.0.0.0/0']
    if bad=='missing-secret':c['frontend_transport']['tls_secret']=None
    if bad=='wrong-fields':c['frontend_transport']['port']=3000
    if bad=='no-alb':del c['alb_subnet_cidrs']
    with pytest.raises((ValueError,TypeError)):render(c)

def test_mandatory_terraform_path_and_no_instance_id_snapshot():
    folder=ROOT/'infrastructure/terraform/environments/dev';text=(folder/'api_gateway.tf').read_text();domain=(folder/'public_domain.tf').read_text()
    for resource in ['aws_lb','aws_apigatewayv2_api','aws_apigatewayv2_vpc_link','aws_autoscaling_attachment']:
        assert 'resource "'+resource+'"' in text
    assert 'autoscaling_group_name = one(aws_eks_node_group.default.resources[0].autoscaling_groups).name' in text
    assert 'aws_lb_target_group_attachment' not in text and 'aws_service_discovery' not in text
    assert 'target_type = "instance"' in text and '#trivy:ignore' not in text
    assert 'cloudforge.nadeemsufiyan.in' in domain and 'aws_route53_record' not in domain
    assert 'disable_execute_api_endpoint = true' in text
    assert not any(v in text+domain for v in ['godaddy_api_key','cloud_map','targetType: ip'])
