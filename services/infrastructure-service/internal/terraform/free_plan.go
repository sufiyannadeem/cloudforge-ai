package terraform

import (
	"bytes"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"io"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// An eligibility receipt is not a release/deployment approval. Existing saved-plan,
// scope, independent approval and execution controls still apply separately.
func validateFreePlanReceipt(planHash, region string) error {
	deny := errors.New("Free Plan eligibility is unverified; Terraform apply denied")
	rawPath, keyPath := os.Getenv("CLOUDFORGE_FREE_PLAN_RECEIPT_FILE"), os.Getenv("CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_FILE")
	if rawPath == "" || keyPath == "" {
		return deny
	}
	raw, e := os.ReadFile(rawPath)
	if e != nil || len(raw) > 65536 {
		return deny
	}
	keyRaw, e := os.ReadFile(keyPath)
	if e != nil || len(keyRaw) > 16384 {
		return deny
	}
	sum := sha256.Sum256(keyRaw)
	if hex.EncodeToString(sum[:]) != os.Getenv("CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_SHA256") {
		return deny
	}
	block, _ := pem.Decode(keyRaw)
	if block == nil {
		return deny
	}
	parsed, e := x509.ParsePKIXPublicKey(block.Bytes)
	if e != nil {
		return deny
	}
	key, ok := parsed.(*rsa.PublicKey)
	if !ok || key.N.BitLen() < 2048 {
		return deny
	}
	signature, e := os.ReadFile(rawPath + ".sig")
	if e != nil {
		return deny
	}
	hash := sha256.Sum256(raw)
	if rsa.VerifyPKCS1v15(key, crypto.SHA256, hash[:], signature) != nil {
		return deny
	}
	var receipt struct {
		EvidenceSHA string          `json:"evidence_sha256"`
		PolicySHA   string          `json:"policy_sha256"`
		Status      string          `json:"status"`
		Scope       string          `json:"scope"`
		Plan        string          `json:"plan_sha256"`
		Account     string          `json:"account_id"`
		Region      string          `json:"region"`
		PlanType    string          `json:"plan_type"`
		Issued      int64           `json:"issued_at"`
		Expires     int64           `json:"expires_at"`
		Total       string          `json:"combined_total_usd"`
		Credits     string          `json:"remaining_credits_usd"`
		Checks      map[string]bool `json:"checks"`
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&receipt) != nil || decoder.Decode(&struct{}{}) != io.EOF {
		return deny
	}
	if !regexp.MustCompile(`^[0-9a-f]{64}$`).MatchString(receipt.EvidenceSHA) || !regexp.MustCompile(`^[0-9a-f]{64}$`).MatchString(receipt.PolicySHA) {
		return deny
	}
	now := time.Now().Unix()
	if receipt.Status != "ELIGIBLE_FOR_INDEPENDENT_REVIEW" || receipt.Scope != "eligibility-only" || receipt.Plan != planHash || receipt.Region != region || receipt.PlanType != "FREE" || !regexp.MustCompile(`^[0-9]{12}$`).MatchString(receipt.Account) || receipt.Account != os.Getenv("CLOUDFORGE_FREE_PLAN_ACCOUNT_ID") || receipt.Issued > now || receipt.Expires <= now || receipt.Expires-receipt.Issued > 900 {
		return deny
	}
	money := func(value string) (int64, error) {
		if !regexp.MustCompile(`^[0-9]{1,6}\.[0-9]{2}$`).MatchString(value) {
			return 0, deny
		}
		return strconv.ParseInt(strings.ReplaceAll(value, ".", ""), 10, 64)
	}
	total, e := money(receipt.Total)
	if e != nil || total > 14468 {
		return deny
	}
	credits, e := money(receipt.Credits)
	if e != nil || credits-total < 5000 {
		return deny
	}
	required := []string{"account_free_active", "plan_duration", "credits", "credit_coverage", "service_features", "quotas", "no_auto_upgrade", "zero_external_cash", "independent_witness", "capacity", "protected_reserve"}
	if len(receipt.Checks) != len(required) {
		return deny
	}
	for _, name := range required {
		if !receipt.Checks[name] {
			return deny
		}
	}
	return nil
}
