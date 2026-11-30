package executor

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/sufiyannadeem/cloudforge-ai-deployment-service/internal/model"
)

func (k *KubernetesExecutor) validateTenantService(
	ctx context.Context,
	d model.Deployment,
	preview bool,
) error {
	workload := sanitizeWorkloadName(d)
	name := workload
	if preview {
		name += "-preview"
	}

	raw, err := k.readScoped(
		ctx, d.Namespace, "get", "service", name, "-o", "json",
	)
	if err != nil {
		return errors.New("required tenant Service unavailable")
	}

	var service struct {
		Kind     string
		Metadata struct {
			Name, Namespace   string
			Labels            map[string]string
			DeletionTimestamp *string
		}
		Spec struct {
			Type, ExternalName, LoadBalancerIP string
			LoadBalancerClass                  *string
			ExternalIPs                        []string
			Selector                           map[string]string
			Ports                              []struct {
				Port, TargetPort, NodePort int
				Protocol                   string
			}
		}
	}

	if json.Unmarshal(raw, &service) != nil ||
		service.Kind != "Service" ||
		service.Metadata.Name != name ||
		service.Metadata.Namespace != d.Namespace ||
		service.Metadata.DeletionTimestamp != nil ||
		service.Metadata.Labels["cloudforge.ai/project-id"] != d.ProjectID.String() ||
		service.Metadata.Labels["app.kubernetes.io/name"] != workload ||
		service.Metadata.Labels["cloudforge.ai/environment"] != d.Environment ||
		d.Environment == "" ||
		service.Spec.Type != "ClusterIP" ||
		service.Spec.ExternalName != "" ||
		service.Spec.LoadBalancerIP != "" ||
		service.Spec.LoadBalancerClass != nil ||
		len(service.Spec.ExternalIPs) != 0 ||
		service.Spec.Selector["cloudforge.ai/project-id"] != d.ProjectID.String() ||
		service.Spec.Selector["app.kubernetes.io/name"] != workload ||
		len(service.Spec.Ports) != 1 {
		return errors.New("tenant Service identity or networking contract mismatch")
	}

	port := service.Spec.Ports[0]
	if port.Port != 8080 || port.TargetPort != 8080 ||
		port.Protocol != "TCP" || port.NodePort != 0 {
		return errors.New("tenant Service port contract mismatch")
	}

	hash, hasHash := service.Spec.Selector["rollouts-pod-template-hash"]
	if preview || d.Strategy.Type == "blue-green" {
		if len(service.Spec.Selector) != 3 ||
			!hasHash || !dns1123LabelRegex.MatchString(hash) {
			return errors.New("tenant Service rollout selector mismatch")
		}
		if !preview && hash == "cloudforge-unassigned" {
			return errors.New("active Service has no established revision")
		}
	} else if len(service.Spec.Selector) != 2 || hasHash {
		return errors.New("tenant Service selector mismatch")
	}

	return nil
}
