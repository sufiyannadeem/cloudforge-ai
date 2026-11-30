package terraform

import (
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestProductionFreePlanPreflightRequiresAuthenticExactFreshEvidence(t *testing.T) {
	t.Setenv("APP_ENV", "production")
	if validateFreePlanReceipt("plan", "eu-west-1") == nil {
		t.Fatal("missing evidence accepted")
	}
	key, e := rsa.GenerateKey(rand.Reader, 2048)
	if e != nil {
		t.Fatal(e)
	}
	der, e := x509.MarshalPKIXPublicKey(&key.PublicKey)
	if e != nil {
		t.Fatal(e)
	}
	pub := pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der})
	dir := t.TempDir()
	publicPath := filepath.Join(dir, "public.pem")
	receiptPath := filepath.Join(dir, "eligibility.json")
	os.WriteFile(publicPath, pub, 0600)
	sum := sha256.Sum256(pub)
	t.Setenv("CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_FILE", publicPath)
	t.Setenv("CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_SHA256", hex.EncodeToString(sum[:]))
	t.Setenv("CLOUDFORGE_FREE_PLAN_RECEIPT_FILE", receiptPath)
	t.Setenv("CLOUDFORGE_FREE_PLAN_ACCOUNT_ID", "123456789012")
	checks := map[string]bool{}
	for _, name := range []string{"account_free_active", "plan_duration", "credits", "credit_coverage", "service_features", "quotas", "no_auto_upgrade", "zero_external_cash", "independent_witness", "capacity", "protected_reserve"} {
		checks[name] = true
	}
	now := time.Now().Unix()
	receipt := map[string]any{"evidence_sha256": strings.Repeat("a", 64), "policy_sha256": strings.Repeat("b", 64), "status": "ELIGIBLE_FOR_INDEPENDENT_REVIEW", "scope": "eligibility-only", "plan_sha256": "fixture-plan", "account_id": "123456789012", "region": "eu-west-1", "plan_type": "FREE", "issued_at": now - 1, "expires_at": now + 100, "combined_total_usd": "120.00", "remaining_credits_usd": "194.68", "checks": checks}
	write := func() {
		raw, _ := json.Marshal(receipt)
		hash := sha256.Sum256(raw)
		sig, e := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, hash[:])
		if e != nil {
			t.Fatal(e)
		}
		os.WriteFile(receiptPath, raw, 0600)
		os.WriteFile(receiptPath+".sig", sig, 0600)
	}
	write()
	if e := validateFreePlanReceipt("fixture-plan", "eu-west-1"); e != nil {
		t.Fatal(e)
	} // Eligibility-only fixture; no execution performed.
	for field, value := range map[string]any{"plan_type": "PAID", "combined_total_usd": "145.00", "remaining_credits_usd": "150.00", "expires_at": now - 1, "region": "us-east-1"} {
		old := receipt[field]
		receipt[field] = value
		write()
		if validateFreePlanReceipt("fixture-plan", "eu-west-1") == nil {
			t.Fatal("accepted invalid", field)
		}
		receipt[field] = old
	}
	write()
	os.WriteFile(receiptPath+".sig", []byte("forged"), 0600)
	if validateFreePlanReceipt("fixture-plan", "eu-west-1") == nil {
		t.Fatal("forged signature accepted")
	}
}

// Synthetic evidence authenticates the local fake-Terraform test fixture only.
// It is not enrollment, independent approval or a real account assertion.
func writeSyntheticFreePlanFixture(t *testing.T, plan, region string) {
	t.Helper()
	key, e := rsa.GenerateKey(rand.Reader, 2048)
	if e != nil {
		t.Fatal(e)
	}
	der, e := x509.MarshalPKIXPublicKey(&key.PublicKey)
	if e != nil {
		t.Fatal(e)
	}
	pub := pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der})
	dir := t.TempDir()
	path := filepath.Join(dir, "fixture.json")
	public := filepath.Join(dir, "public.pem")
	checks := map[string]bool{}
	for _, name := range []string{"account_free_active", "plan_duration", "credits", "credit_coverage", "service_features", "quotas", "no_auto_upgrade", "zero_external_cash", "independent_witness", "capacity", "protected_reserve"} {
		checks[name] = true
	}
	now := time.Now().Unix()
	value := map[string]any{"evidence_sha256": strings.Repeat("a", 64), "policy_sha256": strings.Repeat("b", 64), "status": "ELIGIBLE_FOR_INDEPENDENT_REVIEW", "scope": "eligibility-only", "plan_sha256": plan, "account_id": "123456789012", "region": region, "plan_type": "FREE", "issued_at": now - 1, "expires_at": now + 100, "combined_total_usd": "120.00", "remaining_credits_usd": "194.68", "checks": checks}
	raw, e := json.Marshal(value)
	if e != nil {
		t.Fatal(e)
	}
	digest := sha256.Sum256(raw)
	signature, e := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, digest[:])
	if e != nil {
		t.Fatal(e)
	}
	for file, data := range map[string][]byte{path: raw, path + ".sig": signature, public: pub} {
		if e := os.WriteFile(file, data, 0600); e != nil {
			t.Fatal(e)
		}
	}
	sum := sha256.Sum256(pub)
	t.Setenv("CLOUDFORGE_FREE_PLAN_RECEIPT_FILE", path)
	t.Setenv("CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_FILE", public)
	t.Setenv("CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_SHA256", hex.EncodeToString(sum[:]))
	t.Setenv("CLOUDFORGE_FREE_PLAN_ACCOUNT_ID", "123456789012")
}

func TestFreePlanGateCannotBeDisabledWithDevelopmentMode(t *testing.T) {
	t.Setenv("APP_ENV", "development")
	t.Setenv("CLOUDFORGE_DEPLOYMENT_PROFILE", "")
	t.Setenv("CLOUDFORGE_FREE_PLAN_RECEIPT_FILE", "")
	runner, log := testRunner(t, "")
	resource := testResource()
	plan, e := runner.Plan(t.Context(), resource)
	if e != nil {
		t.Fatal(e)
	}
	resource.PlanPath = plan.PlanPath
	resource.PlanHash = plan.PlanHash
	if runner.Apply(t.Context(), resource) == nil {
		t.Fatal("unverified AWS apply accepted in development mode")
	}
	for _, call := range readLog(t, log) {
		if len(call) >= 6 && call[:6] == "apply " {
			t.Fatal("denied plan reached apply")
		}
	}
}
