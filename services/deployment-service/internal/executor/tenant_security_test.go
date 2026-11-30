package executor

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/sufiyannadeem/cloudforge-ai-deployment-service/internal/model"
)

// Optional fixture export contains only synthetic manifests, never cluster access.
func TestTenantSecurityAllStrategies(t *testing.T) {
	project := uuid.MustParse("11111111-1111-4111-8111-111111111111")
	d := model.Deployment{ID: uuid.MustParse("22222222-2222-4222-8222-222222222222"), ProjectID: project, Namespace: "cf-" + project.String(), Image: "example.invalid/app@sha256:" + strings.Repeat("a", 64), GitCommitSHA: strings.Repeat("b", 40), Environment: "staging"}
	for _, strategy := range []string{"rolling", "canary", "blue-green"} {
		d.Strategy = model.DeploymentStrategy{Type: strategy}
		k := &KubernetesExecutor{analysisTemplate: "cloudforge-release-health"}
		manifest := generateKubernetesManifest(d, "tenant-fixture", 120)
		if strategy != "rolling" {
			manifest = k.argoManifest(d)
		}
		for _, required := range []string{"serviceAccountName: cloudforge-tenant", "automountServiceAccountToken: false", "runAsUser: 10001", "runAsGroup: 10001", "runAsNonRoot: true", "seccompProfile: {type: RuntimeDefault}", "allowPrivilegeEscalation: false", "readOnlyRootFilesystem: true", "capabilities: {drop: [ALL]}", "emptyDir: {medium: Memory, sizeLimit: 64Mi}", "mountPath: /tmp", "ephemeral-storage: 128Mi"} {
			if !strings.Contains(manifest, required) {
				t.Fatalf("%s missing %s", strategy, required)
			}
		}
		if strings.Contains(manifest, "%!s(MISSING)") {
			t.Fatal("invalid manifest formatting")
		}
		if directory := os.Getenv("CLOUDFORGE_TENANT_RENDER_DIR"); directory != "" {
			if err := os.WriteFile(filepath.Join(directory, strategy+".yaml"), []byte(manifest), 0600); err != nil {
				t.Fatal(err)
			}
		}
	}
}
