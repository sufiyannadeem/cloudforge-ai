package executor

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"

	"github.com/google/uuid"
)

// Reconcile verifies the enrolled Service and applied workload using bounded reads.
func (k *KubernetesExecutor) Reconcile(ctx context.Context, id uuid.UUID) error {
	deployment, err := k.deploymentGetter.GetByID(ctx, id)
	if err != nil {
		return err
	}
	if strings.TrimSpace(deployment.Namespace) == "" {
		deployment.Namespace = k.defaultNamespace
	}
	if err := validateDeploymentForExecution(deployment); err != nil {
		return err
	}
	if err := k.EnsureClusterConfig(ctx); err != nil {
		return err
	}
	if err := k.validateTenantService(ctx, deployment, false); err != nil {
		return err
	}
	name := sanitizeWorkloadName(deployment)
	output, err := k.readScoped(
		ctx, deployment.Namespace,
		"get", "deployment/"+name, "-o", "json",
	)
	if err != nil {
		return fmt.Errorf("read Kubernetes deployment: %w", err)
	}

	type deploymentObject struct {
		Kind     string
		Metadata struct {
			Name, Namespace   string
			DeletionTimestamp *string
			Annotations       map[string]string
			Labels            map[string]string
			Generation        int64
		}
		Spec struct {
			Replicas int
			Selector json.RawMessage
			Type     string
			Ports    []struct{ Port, TargetPort int }
			Template struct {
				Metadata struct {
					Labels map[string]string
				}
				Spec struct {
					Containers []struct{ Name, Image string }
				}
			}
		}
		Status struct {
			ObservedGeneration                           int64
			Replicas, UpdatedReplicas, AvailableReplicas int
		}
	}
	var object deploymentObject
	if err := json.Unmarshal(output, &object); err != nil {
		return fmt.Errorf("decode Kubernetes state: %w", err)
	}

	var rolloutReady bool
	for _, object := range []deploymentObject{object} {
		if object.Metadata.Name != name || object.Metadata.Namespace != deployment.Namespace || object.Metadata.DeletionTimestamp != nil ||
			object.Metadata.Annotations["cloudforge.ai/deployment-id"] != id.String() ||
			object.Metadata.Labels["cloudforge.ai/project-id"] != deployment.ProjectID.String() ||
			object.Metadata.Labels["cloudforge.ai/environment"] != deployment.Environment ||
			object.Spec.Template.Metadata.Labels["cloudforge.ai/project-id"] != deployment.ProjectID.String() ||
			object.Spec.Template.Metadata.Labels["cloudforge.ai/environment"] != deployment.Environment ||
			object.Spec.Template.Metadata.Labels["app.kubernetes.io/name"] != name {
			continue
		}

		switch object.Kind {
		case "Deployment":
			replicas := object.Spec.Replicas
			if replicas <= 0 || object.Metadata.Generation <= 0 || object.Status.ObservedGeneration < object.Metadata.Generation ||
				object.Status.Replicas != replicas || object.Status.UpdatedReplicas != replicas ||
				object.Status.AvailableReplicas < replicas {
				continue
			}
			for _, container := range object.Spec.Template.Spec.Containers {
				if container.Name == "app" && container.Image == deployment.Image {
					rolloutReady = true
				}
			}
		}
	}
	if !rolloutReady {
		return errors.New("matching Kubernetes deployment rollout and service were not confirmed")
	}
	return nil
}
