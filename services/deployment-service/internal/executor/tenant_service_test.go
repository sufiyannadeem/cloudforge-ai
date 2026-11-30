package executor

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/sufiyannadeem/cloudforge-ai-deployment-service/internal/model"
)

func TestTenantServicePreflightRejectsUnsafeNetworking(t *testing.T) {
	for _, scenario := range []string{
		"missing", "foreign-project", "foreign-namespace", "foreign-environment",
		"external-ip", "load-balancer", "wrong-port",
		"wrong-protocol", "extra-selector", "deleting",
	} {
		t.Run(scenario, func(t *testing.T) {
			d := model.Deployment{
				ID:           uuid.New(),
				ProjectID:    uuid.New(),
				Environment:  "staging",
				Image:        "nginx:stable",
				GitCommitSHA: "abcdef123456",
			}
			d.Namespace = "cf-" + d.ProjectID.String()

			getter := &mockDeploymentGetter{
				getByIDFunc: func(context.Context, uuid.UUID) (model.Deployment, error) {
					return d, nil
				},
			}

			claims, mutations := 0, 0

			runner := func(_ context.Context, stdin []byte, _ string, args ...string) ([]byte, error) {
				if len(stdin) != 0 || args[0] != "get" {
					mutations++
					return nil, errors.New("unexpected mutation")
				}

				if scenario == "missing" {
					return nil, errors.New("Service not found")
				}

				raw, err := nativeServiceFixture(d)
				if err != nil {
					return nil, err
				}

				var svc map[string]any
				if err := json.Unmarshal(raw, &svc); err != nil {
					return nil, err
				}

				meta := svc["metadata"].(map[string]any)
				spec := svc["spec"].(map[string]any)
				selector := spec["selector"].(map[string]any)
				port := spec["ports"].([]any)[0].(map[string]any)

				switch scenario {
				case "foreign-project":
					selector["cloudforge.ai/project-id"] = uuid.NewString()
				case "foreign-environment":
					meta["labels"].(map[string]any)["cloudforge.ai/environment"] = "foreign"
				case "foreign-namespace":
					meta["namespace"] = "foreign"
				case "external-ip":
					spec["externalIPs"] = []string{"192.0.2.1"}
				case "load-balancer":
					spec["type"] = "LoadBalancer"
				case "wrong-port":
					port["port"] = 80
				case "wrong-protocol":
					port["protocol"] = "UDP"
				case "extra-selector":
					selector["unexpected"] = "true"
				case "deleting":
					meta["deletionTimestamp"] = "2026-01-01T00:00:00Z"
				}

				return json.Marshal(svc)
			}

			k := NewKubernetesExecutorWithRunner(
				getter, "kubectl", time.Minute, runner,
			)

			if err := k.validateTenantService(context.Background(), d, false); err == nil {
				t.Fatal("Service validator accepted unsafe fixture")
			}

			_, err := k.ExecuteWithClaim(
				context.Background(), d.ID,
				func() error {
					claims++
					return nil
				},
			)

			if err == nil || claims != 0 || mutations != 0 {
				t.Fatalf("unsafe execution: err=%v claims=%d mutations=%d",
					err, claims, mutations)
			}
		})
	}
}
